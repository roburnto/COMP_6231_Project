"""Tests for the map step."""

from datetime import UTC, datetime
from unittest.mock import Mock

from bixi_pipeline.domain.csv_chunk import CsvChunk
from bixi_pipeline.domain.station import Station
from bixi_pipeline.services.chunk_processing import process_chunk
from bixi_pipeline.services.demand_calculator import DemandCalculator
from bixi_pipeline.services.hourly_counts import partition_of
from bixi_pipeline.services.station_matcher import StationMatcher

CHUNK = CsvChunk("f.csv", 0, 10, 2026, True)
LINE = "Alpha,A,45.0,-73.0,Beta,B,46.0,-74.0,1782909000000,1782909600000"
HOUR = int(datetime(2026, 7, 1, 12, tzinfo=UTC).timestamp())


def _matcher() -> StationMatcher:
    """Build a matcher with two stations."""
    return StationMatcher(
        [Station("1", "Alpha", 45.0, -73.0, 10), Station("2", "Beta", 46.0, -74.0, 10)]
    )


def _calculator() -> DemandCalculator:
    """Build a calculator covering the trip's start hour."""
    return DemandCalculator(HOUR, HOUR + 3_600, "America/Montreal")


def test_trip_rows_are_written_and_counted() -> None:
    """Each trip writes two events, and the tally records them."""
    writer = Mock()

    result, _ = process_chunk(CHUNK, [LINE, LINE], _matcher(), _calculator(), writer, 4)

    assert sum(len(call.args[0]) for call in writer.write.call_args_list) == 4
    assert result.counts.trip_rows == 4
    assert result.year == 2026


def test_no_writer_means_no_trip_rows() -> None:
    """A chunk that writes no trips still produces counts."""
    result, groups = process_chunk(CHUNK, [LINE], _matcher(), _calculator(), None, 4)

    assert result.counts.trip_rows == 0
    assert sum(len(group.hourly) for group in groups) == 2


def test_counts_are_split_into_one_group_per_reducer() -> None:
    """The number of groups equals the number of reducers."""
    _, groups = process_chunk(CHUNK, [LINE], _matcher(), _calculator(), None, 8)

    assert len(groups) == 8


def test_flows_and_arrondissements_go_to_their_station_reducer() -> None:
    """A flow is routed by its origin, and each tally by its own station."""
    _, groups = process_chunk(CHUNK, [LINE], _matcher(), _calculator(), None, 8)

    assert list(groups[partition_of("1", 8)].flows) == ["1"]
    assert sum(len(group.flows) for group in groups) == 1
    assert groups[partition_of("1", 8)].arrondissements["1"] == {"A": 1}
    assert groups[partition_of("2", 8)].arrondissements["2"] == {"B": 1}
