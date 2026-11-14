"""Tests for station pair flow operations."""

from bixi_pipeline.services.pair_flows import PairFlows, add_flow, merge_flows


def test_adding_counts_each_trip() -> None:
    """Trips with the same origin, destination and slot are summed."""
    flows: PairFlows = {}

    add_flow(flows, "1", "2", 8)
    add_flow(flows, "1", "2", 8)
    add_flow(flows, "1", "3", 9)

    assert flows == {"1": {"2": {8: 2}, "3": {9: 1}}}


def test_merging_adds_flows_from_every_task() -> None:
    """Partial flows for the same pair and slot are summed."""
    merged = merge_flows([{"1": {"2": {8: 1}}}, {"1": {"2": {8: 2, 9: 1}}, "4": {"1": {0: 1}}}])

    assert merged == {"1": {"2": {8: 3, 9: 1}}, "4": {"1": {0: 1}}}
