"""The reduce step for one group of stations."""

from collections.abc import Iterable

from bixi_pipeline.ports.aggregate_writer import AggregateWriter
from bixi_pipeline.services.demand_calculator import DemandCalculator
from bixi_pipeline.services.hourly_counts import HourlyCounts, merge_counts


def reduce_partition(
    partials: Iterable[HourlyCounts],
    calculator: DemandCalculator,
    writer: AggregateWriter,
) -> tuple[int, int]:
    """Merge partial counts and store the final values.

    Args:
        partials: This group's hourly counts from every map task.
        calculator: Averages each station's counts.
        writer: Stores the results.

    Returns:
        The number of hourly rows and demand rows written.
    """
    hourly_rows = demand_rows = 0
    for station_id, counts in merge_counts(partials).items():
        writer.write_hourly_counts(station_id, counts)
        rows = calculator.averages(counts)
        writer.write_demand(station_id, rows)
        hourly_rows += len(counts)
        demand_rows += len(rows)
    return hourly_rows, demand_rows
