"""The map step for one chunk."""

from collections.abc import Iterable

from bixi_pipeline.domain.chunk_result import ChunkResult
from bixi_pipeline.domain.csv_chunk import CsvChunk
from bixi_pipeline.ports.trip_event_writer import TripEventWriter
from bixi_pipeline.services.demand_calculator import DemandCalculator
from bixi_pipeline.services.hourly_counts import partition_of, split_by_partition
from bixi_pipeline.services.station_aggregates import StationAggregates
from bixi_pipeline.services.station_matcher import StationMatcher
from bixi_pipeline.services.trip_row_processor import TripRowProcessor

_WRITE_BATCH_EVENTS = 5_000


def process_chunk(
    chunk: CsvChunk,
    lines: Iterable[str],
    matcher: StationMatcher,
    calculator: DemandCalculator,
    writer: TripEventWriter | None,
    partitions: int,
) -> tuple[ChunkResult, list[StationAggregates]]:
    """Clean a chunk's lines and write its trip rows.

    Args:
        chunk: The chunk being processed.
        lines: The chunk's CSV lines.
        matcher: Matches trip endpoints to stations.
        calculator: Gives the local weekday and hour of each flow.
        writer: Stores trip events, or None when the chunk writes none.
        partitions: Number of reducers.

    Returns:
        The chunk's counters, and its station aggregates split per reducer.
    """
    processor = TripRowProcessor(matcher, calculator, build_events=writer is not None)
    for line in lines:
        processor.process(line)
        if writer is not None and processor.pending_events >= _WRITE_BATCH_EVENTS:
            _flush(processor, writer)
    if writer is not None:
        _flush(processor, writer)
    return ChunkResult(chunk.year, processor.counts), _split(processor, partitions)


def _split(processor: TripRowProcessor, partitions: int) -> list[StationAggregates]:
    """Route each station's aggregates to the reducer that owns it.

    Flows go with their origin station, so one reducer sees all of an origin's trips.

    Args:
        processor: The processor holding the aggregates.
        partitions: Number of reducers.

    Returns:
        One group of aggregates per reducer.
    """
    groups = [
        StationAggregates(hourly=hourly)
        for hourly in split_by_partition(processor.hourly, partitions)
    ]
    for origin_id, destinations in processor.flows.items():
        groups[partition_of(origin_id, partitions)].flows[origin_id] = destinations
    for station_id, names in processor.arrondissements.items():
        groups[partition_of(station_id, partitions)].arrondissements[station_id] = names
    return groups


def _flush(processor: TripRowProcessor, writer: TripEventWriter) -> None:
    """Write the processor's pending events.

    Args:
        processor: The processor holding the events.
        writer: Stores the events.
    """
    events = processor.drain_events()
    if events:
        writer.write(events)
        processor.counts.trip_rows += len(events)
