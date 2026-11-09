"""Tests for the map step."""

from unittest.mock import Mock

from bixi_pipeline.domain.csv_chunk import CsvChunk
from bixi_pipeline.domain.station import Station
from bixi_pipeline.services.chunk_processing import process_chunk
from bixi_pipeline.services.station_matcher import StationMatcher

CHUNK = CsvChunk("f.csv", 0, 10, 2026, True)
LINE = "Alpha,A,45.0,-73.0,Beta,B,46.0,-74.0,1782909000000,1782909600000"


def _matcher() -> StationMatcher:
    """Build a matcher with two stations."""
    return StationMatcher(
        [Station("1", "Alpha", 45.0, -73.0, 10), Station("2", "Beta", 46.0, -74.0, 10)]
    )


def test_trip_rows_are_written_and_counted() -> None:
    """Each trip writes two events, and the tally records them."""
    writer = Mock()

    result, _ = process_chunk(CHUNK, [LINE, LINE], _matcher(), writer, 4)

    assert sum(len(call.args[0]) for call in writer.write.call_args_list) == 4
    assert result.counts.trip_rows == 4
    assert result.year == 2026


def test_no_writer_means_no_trip_rows() -> None:
    """A chunk that writes no trips still produces counts."""
    result, groups = process_chunk(CHUNK, [LINE], _matcher(), None, 4)

    assert result.counts.trip_rows == 0
    assert sum(len(group) for group in groups) == 2


def test_counts_are_split_into_one_group_per_reducer() -> None:
    """The number of groups equals the number of reducers."""
    _, groups = process_chunk(CHUNK, [LINE], _matcher(), None, 8)

    assert len(groups) == 8
