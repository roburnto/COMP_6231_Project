"""Ray tasks that run on the workers."""

import ray

from bixi_pipeline.adapters.cassandra_aggregate_writer import CassandraAggregateWriter
from bixi_pipeline.adapters.cassandra_session import open_session
from bixi_pipeline.adapters.cassandra_trip_writer import CassandraTripWriter
from bixi_pipeline.adapters.csv_chunk_reader import read_chunk_lines
from bixi_pipeline.domain.cassandra_config import CassandraConfig
from bixi_pipeline.domain.chunk_result import ChunkResult
from bixi_pipeline.domain.csv_chunk import CsvChunk
from bixi_pipeline.services.chunk_processing import process_chunk
from bixi_pipeline.services.demand_calculator import DemandCalculator
from bixi_pipeline.services.hourly_counts import HourlyCounts
from bixi_pipeline.services.partition_reduction import reduce_partition
from bixi_pipeline.services.station_matcher import StationMatcher

_RETRIES = 5


@ray.remote(max_retries=_RETRIES, retry_exceptions=True, scheduling_strategy="SPREAD")
def map_chunk(
    chunk: CsvChunk,
    matcher: StationMatcher,
    config: CassandraConfig,
    partitions: int,
) -> tuple[ChunkResult | HourlyCounts, ...]:
    """Clean one chunk on a worker.

    Args:
        chunk: The chunk to process.
        matcher: Matches trip endpoints to stations.
        config: How to connect to Cassandra.
        partitions: Number of reducers.

    Returns:
        The chunk's counters, followed by one group of counts per reducer.
    """
    lines = read_chunk_lines(chunk)
    if not chunk.write_trips:
        result, groups = process_chunk(chunk, lines, matcher, None, partitions)
        return (result, *groups)
    with open_session(config) as session:
        writer = CassandraTripWriter(session, config.concurrency)
        result, groups = process_chunk(chunk, lines, matcher, writer, partitions)
    return (result, *groups)


@ray.remote(max_retries=_RETRIES, retry_exceptions=True, scheduling_strategy="SPREAD")
def reduce_group(
    calculator: DemandCalculator,
    config: CassandraConfig,
    *partials: HourlyCounts,
) -> tuple[int, int]:
    """Merge one group of stations on a worker and store the results.

    Args:
        calculator: Averages each station's counts.
        config: How to connect to Cassandra.
        *partials: This group's counts from every map task.

    Returns:
        The number of hourly rows and demand rows written.
    """
    with open_session(config) as session:
        writer = CassandraAggregateWriter(session, config.concurrency)
        return reduce_partition(partials, calculator, writer)
