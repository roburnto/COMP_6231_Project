"""Tests for hourly count operations."""

from bixi_pipeline.services.hourly_counts import merge_counts, partition_of, split_by_partition


def test_merging_adds_counts_from_every_task() -> None:
    """Counts for the same station and hour are summed."""
    merged = merge_counts([{"1": {100: [1, 2]}}, {"1": {100: [3, 4], 200: [1, 0]}}])

    assert merged == {"1": {100: [4, 6], 200: [1, 0]}}


def test_partition_choice_is_stable() -> None:
    """A station always goes to the same reducer, with a known value."""
    assert partition_of("1", 8) == partition_of("1", 8) == 7


def test_splitting_keeps_each_station_in_its_partition() -> None:
    """Every station lands in exactly the group it hashes to."""
    counts = {str(i): {100: [1, 0]} for i in range(100)}

    groups = split_by_partition(counts, 8)

    assert sum(len(group) for group in groups) == 100
    for index, group in enumerate(groups):
        assert all(partition_of(station, 8) == index for station in group)
