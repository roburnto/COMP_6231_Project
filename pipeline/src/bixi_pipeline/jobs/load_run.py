"""Coordinating a full pipeline run from the driver."""

import logging
import time
from datetime import datetime
from datetime import time as clock_time
from zoneinfo import ZoneInfo

import ray

import bixi_pipeline
from bixi_pipeline.adapters.cassandra_progress_reporter import CassandraProgressReporter
from bixi_pipeline.adapters.cassandra_session import open_session
from bixi_pipeline.adapters.cassandra_station_writer import CassandraStationWriter
from bixi_pipeline.adapters.csv_chunk_reader import read_header
from bixi_pipeline.domain.csv_chunk import CsvChunk
from bixi_pipeline.domain.load_report import LoadReport
from bixi_pipeline.jobs.remote_tasks import map_chunk, reduce_group
from bixi_pipeline.ports.progress_reporter import ProgressReporter
from bixi_pipeline.ports.station_source import StationSource
from bixi_pipeline.services.chunk_planner import plan_chunks, year_from_filename
from bixi_pipeline.services.demand_calculator import DemandCalculator
from bixi_pipeline.services.reconciliation import reconcile
from bixi_pipeline.services.station_matcher import StationMatcher
from bixi_pipeline.services.trip_row_processor import EXPECTED_HEADER
from bixi_pipeline.settings import PipelineSettings

logger = logging.getLogger(__name__)

_TIMEZONE = "America/Montreal"


def _plan_all(settings: PipelineSettings) -> list[CsvChunk]:
    """Plan the chunks of every trip CSV, checking each file's columns.

    Args:
        settings: The run's settings.

    Returns:
        Every chunk to process.

    Raises:
        FileNotFoundError: If there are no CSVs.
        ValueError: If a file's columns are not the expected ones.
    """
    paths = sorted(settings.trip_data_dir.glob("*.csv"))
    if not paths:
        raise FileNotFoundError(f"no CSV files in {settings.trip_data_dir}")
    chunks: list[CsvChunk] = []
    for path in paths:
        if read_header(str(path)) != ",".join(EXPECTED_HEADER):
            raise ValueError(f"unexpected columns in {path.name}")
        year = year_from_filename(path.name)
        chunks += plan_chunks(
            str(path),
            path.stat().st_size,
            settings.chunk_bytes,
            year,
            year in settings.trip_write_years,
            settings.max_chunks_per_file,
        )
    return chunks


def _demand_calculator(settings: PipelineSettings) -> DemandCalculator:
    """Build the calculator for the configured window.

    Args:
        settings: The run's settings.

    Returns:
        The calculator.
    """
    zone = ZoneInfo(_TIMEZONE)
    start = datetime.combine(settings.demand_start, clock_time.min, zone)
    end = datetime.combine(settings.demand_end, clock_time.min, zone)
    return DemandCalculator(int(start.timestamp()), int(end.timestamp()), _TIMEZONE)


def run_load(settings: PipelineSettings, source: StationSource) -> LoadReport:
    """Run the whole pipeline across the Ray cluster.

    Args:
        settings: The run's settings.
        source: Provides the current stations.

    Returns:
        The run's report.

    Raises:
        ReconciliationError: If any input row is not accounted for.
    """
    chunks = _plan_all(settings)
    calculator = _demand_calculator(settings)
    stations = source.load()
    with open_session(settings.cassandra) as session:
        CassandraStationWriter(session, settings.cassandra.concurrency).write(stations)
    logger.info("Stored %d stations", len(stations))

    logger.info("Processing %d chunks", len(chunks))

    # Sending the package with the job means workers never need an image rebuild for code changes.
    ray.init(runtime_env={"py_modules": [bixi_pipeline]})
    started = time.monotonic()
    matcher = ray.put(StationMatcher(stations))
    calculator = ray.put(calculator)
    mapped = [
        map_chunk.options(num_returns=settings.partitions + 1).remote(
            chunk, matcher, calculator, settings.cassandra, settings.partitions
        )
        for chunk in chunks
    ]
    # A sample only sees part of the data, so it must not overwrite complete aggregates.
    groups = 0 if settings.max_chunks_per_file is not None else settings.partitions
    reduced = [
        reduce_group.remote(calculator, settings.cassandra, *[refs[i + 1] for refs in mapped])
        for i in range(groups)
    ]

    results = []
    pending = [refs[0] for refs in mapped]
    with open_session(settings.cassandra) as session:
        progress: ProgressReporter = CassandraProgressReporter(session)
        progress.report(0, len(chunks))
        while pending:
            ready, pending = ray.wait(pending)
            result = ray.get(ready[0])
            results.append(result)
            progress.report(len(results), len(chunks))
            logger.info(
                "Completed %d/%d chunks: %d input rows and %d trip events from %d",
                len(results),
                len(chunks),
                result.counts.rows,
                result.counts.trip_rows,
                result.year,
            )
    by_year = reconcile(results)
    written = ray.get(reduced)
    return LoadReport(
        by_year=by_year,
        hourly_rows=sum(counts.hourly_rows for counts in written),
        demand_rows=sum(counts.demand_rows for counts in written),
        flow_rows=sum(counts.flow_rows for counts in written),
        arrondissement_stations=sum(counts.arrondissement_stations for counts in written),
        elapsed_seconds=time.monotonic() - started,
    )
