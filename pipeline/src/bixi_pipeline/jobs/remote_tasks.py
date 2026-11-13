"""Ray tasks that run on the workers."""

import ray

from bixi_pipeline.adapters.cassandra_aggregate_writer import CassandraAggregateWriter
from bixi_pipeline.adapters.cassandra_session import open_session
from bixi_pipeline.adapters.cassandra_station_writer import CassandraStationWriter
from bixi_pipeline.adapters.cassandra_trip_writer import CassandraTripWriter
from bixi_pipeline.adapters.csv_chunk_reader import read_chunk_lines
from bixi_pipeline.domain.cassandra_config import CassandraConfig
from bixi_pipeline.domain.chunk_result import ChunkResult
from bixi_pipeline.domain.csv_chunk import CsvChunk
from bixi_pipeline.domain.reduce_counts import ReduceCounts
from bixi_pipeline.services.chunk_processing import process_chunk
from bixi_pipeline.services.demand_calculator import DemandCalculator
from bixi_pipeline.services.partition_reduction import reduce_partition
from bixi_pipeline.services.station_aggregates import StationAggregates
from bixi_pipeline.services.station_matcher import StationMatcher

_RETRIES = 5


@ray.remote(max_retries=_RETRIES, retry_exceptions=True, scheduling_strategy="SPREAD")
def map_chunk(
    chunk: CsvChunk,
    matcher: StationMatcher,
    calculator: DemandCalculator,
    config: CassandraConfig,
    partitions: int,
) -> tuple[ChunkResult | StationAggregates, ...]:
    """Clean one chunk on a worker.

    Args:
        chunk: The chunk to process.
        matcher: Matches trip endpoints to stations.
        calculator: Gives the local weekday and hour of each flow.
        config: How to connect to Cassandra.
        partitions: Number of reducers.

    Returns:
        The chunk's counters, followed by one group of aggregates per reducer.
    """
    lines = read_chunk_lines(chunk)
    if not chunk.write_trips:
        result, groups = process_chunk(chunk, lines, matcher, calculator, None, partitions)
        return (result, *groups)
    with open_session(config) as session:
        writer = CassandraTripWriter(session, config.concurrency)
        result, groups = process_chunk(chunk, lines, matcher, calculator, writer, partitions)
    return (result, *groups)


@ray.remote(max_retries=_RETRIES, retry_exceptions=True, scheduling_strategy="SPREAD")
def reduce_group(
    calculator: DemandCalculator,
    config: CassandraConfig,
    *partials: StationAggregates,
) -> ReduceCounts:
    """Merge one group of stations on a worker and store the results.

    Args:
        calculator: Averages each station's counts and flows.
        config: How to connect to Cassandra.
        *partials: This group's aggregates from every map task.

    Returns:
        What the group wrote.
    """
    with open_session(config) as session:
        aggregate_writer = CassandraAggregateWriter(session, config.concurrency)
        station_writer = CassandraStationWriter(session, config.concurrency)
        return reduce_partition(partials, calculator, aggregate_writer, station_writer)
