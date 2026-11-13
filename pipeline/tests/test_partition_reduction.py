"""Tests for the reduce step."""

from datetime import UTC, datetime
from unittest.mock import Mock

from bixi_pipeline.domain.flow_row import FlowRow
from bixi_pipeline.domain.reduce_counts import ReduceCounts
from bixi_pipeline.services.demand_calculator import DemandCalculator
from bixi_pipeline.services.partition_reduction import reduce_partition
from bixi_pipeline.services.station_aggregates import StationAggregates

# 2026-07-06 is a Monday, and 12:00 UTC is 08:00 in Montreal.
HOUR = int(datetime(2026, 7, 6, 12, tzinfo=UTC).timestamp())
MONDAY_8AM_SLOT = 8
WEEK_SECONDS = 7 * 24 * 3_600


def _partials() -> list[StationAggregates]:
    """Build two map tasks' aggregates for the same stations."""
    return [
        StationAggregates(
            hourly={"1": {HOUR: [1, 0]}},
            flows={"1": {"2": {MONDAY_8AM_SLOT: 1}}},
            arrondissements={"1": {"Ville-Marie": 2}},
        ),
        StationAggregates(
            hourly={"1": {HOUR: [2, 1]}},
            flows={"1": {"2": {MONDAY_8AM_SLOT: 2}}},
            arrondissements={"1": {"Le Plateau-Mont-Royal": 1, "Ville-Marie": 1}},
        ),
    ]


def _calculator(weeks: int = 1) -> DemandCalculator:
    """Build a calculator covering the Monday 08:00 hour in each of some weeks."""
    end = HOUR + (weeks - 1) * WEEK_SECONDS + 3_600
    return DemandCalculator(HOUR, end, "America/Montreal")


def test_final_merged_values_are_written() -> None:
    """The writers receive totals, never increments."""
    aggregates, stations = Mock(), Mock()

    written = reduce_partition(_partials(), _calculator(), aggregates, stations)

    aggregates.write_hourly_counts.assert_called_once_with("1", {HOUR: [3, 1]})
    aggregates.write_flows.assert_called_once_with("1", [FlowRow(0, 8, "2", 3.0)])
    stations.write_arrondissements.assert_called_once_with({"1": "Ville-Marie"})
    assert written == ReduceCounts(
        hourly_rows=1, demand_rows=1, flow_rows=1, arrondissement_stations=1
    )


def test_flows_use_the_demand_denominator() -> None:
    """Over two weeks, flows and departures are both averaged over the same hours."""
    aggregates = Mock()

    reduce_partition(_partials(), _calculator(weeks=2), aggregates, Mock())

    demand = aggregates.write_demand.call_args.args[1]
    (monday_8am,) = [r for r in demand if (r.weekday, r.hour) == (0, 8)]
    (flow,) = aggregates.write_flows.call_args.args[1]
    assert flow.avg_trips == monday_8am.avg_departures == 1.5


def test_a_rerun_writes_identical_values() -> None:
    """Running the same reduce twice is safe, because it writes the same rows."""
    first, second = Mock(), Mock()
    first_stations, second_stations = Mock(), Mock()

    reduce_partition(_partials(), _calculator(), first, first_stations)
    reduce_partition(_partials(), _calculator(), second, second_stations)

    assert first.write_hourly_counts.call_args == second.write_hourly_counts.call_args
    assert first.write_demand.call_args == second.write_demand.call_args
    assert first.write_flows.call_args == second.write_flows.call_args
    assert (
        first_stations.write_arrondissements.call_args
        == second_stations.write_arrondissements.call_args
    )


def test_an_empty_group_writes_nothing() -> None:
    """A reducer with no stations stores no rows."""
    aggregates, stations = Mock(), Mock()

    written = reduce_partition([StationAggregates()], _calculator(), aggregates, stations)

    aggregates.write_flows.assert_not_called()
    stations.write_arrondissements.assert_called_once_with({})
    assert written == ReduceCounts(0, 0, 0, 0)
