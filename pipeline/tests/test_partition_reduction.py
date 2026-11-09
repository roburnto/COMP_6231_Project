"""Tests for the reduce step."""

from datetime import UTC, datetime
from unittest.mock import Mock

from bixi_pipeline.services.demand_calculator import DemandCalculator
from bixi_pipeline.services.partition_reduction import reduce_partition

HOUR = int(datetime(2026, 7, 6, 12, tzinfo=UTC).timestamp())
PARTIALS = [{"1": {HOUR: [1, 0]}}, {"1": {HOUR: [2, 1]}}]


def _calculator() -> DemandCalculator:
    """Build a calculator covering one hour."""
    return DemandCalculator(HOUR, HOUR + 3_600, "America/Montreal")


def test_final_merged_values_are_written() -> None:
    """The writer receives totals, never increments."""
    writer = Mock()

    hourly_rows, demand_rows = reduce_partition(PARTIALS, _calculator(), writer)

    writer.write_hourly_counts.assert_called_once_with("1", {HOUR: [3, 1]})
    assert (hourly_rows, demand_rows) == (1, 1)


def test_a_rerun_writes_identical_values() -> None:
    """Running the same reduce twice is safe, because it writes the same rows."""
    first, second = Mock(), Mock()

    reduce_partition(PARTIALS, _calculator(), first)
    reduce_partition(PARTIALS, _calculator(), second)

    assert first.write_hourly_counts.call_args == second.write_hourly_counts.call_args
    assert first.write_demand.call_args == second.write_demand.call_args
