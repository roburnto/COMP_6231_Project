"""The reduce step for one group of stations."""

from collections.abc import Sequence

from bixi_pipeline.domain.reduce_counts import ReduceCounts
from bixi_pipeline.ports.aggregate_writer import AggregateWriter
from bixi_pipeline.ports.station_writer import StationWriter
from bixi_pipeline.services.arrondissement_counts import merge_arrondissements, most_frequent
from bixi_pipeline.services.demand_calculator import DemandCalculator
from bixi_pipeline.services.hourly_counts import merge_counts
from bixi_pipeline.services.pair_flows import merge_flows
from bixi_pipeline.services.station_aggregates import StationAggregates


def reduce_partition(
    partials: Sequence[StationAggregates],
    calculator: DemandCalculator,
    aggregate_writer: AggregateWriter,
    station_writer: StationWriter,
) -> ReduceCounts:
    """Merge partial aggregates and store the final values.

    Every value written is a complete total, so running the reduce again
    overwrites rows with the same values instead of adding to them.

    Args:
        partials: This group's aggregates from every map task.
        calculator: Averages each station's counts and flows.
        aggregate_writer: Stores counts, demand and flows.
        station_writer: Stores each station's arrondissement.

    Returns:
        What was written.
    """
    hourly_rows = demand_rows = flow_rows = 0
    for station_id, counts in merge_counts(p.hourly for p in partials).items():
        aggregate_writer.write_hourly_counts(station_id, counts)
        rows = calculator.averages(counts)
        aggregate_writer.write_demand(station_id, rows)
        hourly_rows += len(counts)
        demand_rows += len(rows)

    for origin_id, destinations in merge_flows(p.flows for p in partials).items():
        flows = calculator.flow_averages(destinations)
        aggregate_writer.write_flows(origin_id, flows)
        flow_rows += len(flows)

    tallies = merge_arrondissements(p.arrondissements for p in partials)
    arrondissements = {station_id: most_frequent(names) for station_id, names in tallies.items()}
    station_writer.write_arrondissements(arrondissements)

    return ReduceCounts(
        hourly_rows=hourly_rows,
        demand_rows=demand_rows,
        flow_rows=flow_rows,
        arrondissement_stations=len(arrondissements),
    )
