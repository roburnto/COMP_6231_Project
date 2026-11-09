"""Tests for TripRowProcessor."""

from datetime import date

from bixi_pipeline.domain.station import Station
from bixi_pipeline.services.station_matcher import StationMatcher
from bixi_pipeline.services.trip_row_processor import TripRowProcessor

# 2026-07-01 12:30:00 UTC, which is 08:30 in Montreal.
START_MS = 1_782_909_000_000
TEN_MINUTES_MS = 600_000
HOUR_START = 1_782_907_200


def _matcher() -> StationMatcher:
    """Build a matcher with two stations far from the coordinates in the test rows."""
    return StationMatcher(
        [Station("1", "Alpha", 10.0, 10.0, 10), Station("2", "Beta", 20.0, 20.0, 10)]
    )


def _line(start: str = "Alpha", end: str = "Beta", end_ms: object = None) -> str:
    """Build a CSV line, defaulting to a ten-minute trip."""
    finish = START_MS + TEN_MINUTES_MS if end_ms is None else end_ms
    return f"{start},A,45.0,-73.0,{end},B,46.0,-74.0,{START_MS},{finish}"


def _process(*lines: str, build_events: bool = False) -> TripRowProcessor:
    """Run lines through a new processor."""
    processor = TripRowProcessor(_matcher(), build_events)
    for line in lines:
        processor.process(line)
    return processor


def test_every_row_has_exactly_one_outcome() -> None:
    """Each kind of row is tallied once, and the totals agree."""
    counts = _process(
        _line(),
        _line(end="Nowhere"),
        _line(start="Nowhere"),
        _line(start="Nowhere", end="Nowhere"),
        "too,few,fields",
        _line().replace(str(START_MS), "not-a-time", 1),
    ).counts

    assert (counts.both_matched, counts.start_only, counts.end_only) == (1, 1, 1)
    assert (counts.neither_matched, counts.malformed) == (1, 2)
    assert counts.rows == counts.accounted == 6


def test_a_trip_counts_a_departure_and_an_arrival() -> None:
    """The start station gains a departure and the end station an arrival."""
    hourly = _process(_line()).hourly

    assert hourly["1"][HOUR_START] == [1, 0]
    assert hourly["2"][HOUR_START] == [0, 1]


def test_an_implausibly_short_trip_is_excluded_from_counts() -> None:
    """A trip under 60 seconds does not count toward demand."""
    processor = _process(_line(end_ms=START_MS + 59_000))

    assert processor.hourly == {}
    assert processor.counts.excluded_from_counts == 1


def test_an_implausibly_long_trip_is_excluded_from_counts() -> None:
    """A trip over 24 hours does not count toward demand."""
    assert _process(_line(end_ms=START_MS + 86_400_001)).hourly == {}


def test_a_trip_with_no_end_time_still_counts_as_a_departure() -> None:
    """A missing end time keeps the departure but has no arrival."""
    processor = _process(_line(end="", end_ms=""))

    assert processor.hourly == {"1": {HOUR_START: [1, 0]}}


def test_a_complete_trip_builds_two_events_with_one_id() -> None:
    """A trip's departure and arrival share a trip ID."""
    departure, arrival = _process(_line(), build_events=True).drain_events()

    assert (departure.direction, arrival.direction) == ("departure", "arrival")
    assert departure.trip_id == arrival.trip_id
    assert (departure.other_station_id, arrival.other_station_id) == ("2", "1")
    assert departure.duration_sec == 600


def test_trip_ids_are_deterministic() -> None:
    """The same line always produces the same ID, so reruns overwrite."""
    first = _process(_line(), build_events=True).drain_events()[0]
    second = _process(_line(), build_events=True).drain_events()[0]

    assert first.trip_id == second.trip_id


def test_a_trip_with_no_end_builds_only_a_departure() -> None:
    """A trip with no end has one event, with unknown duration."""
    events = _process(_line(end="", end_ms=""), build_events=True).drain_events()

    assert len(events) == 1
    assert events[0].other_station_id is None
    assert events[0].duration_sec is None


def test_the_day_is_the_local_montreal_date() -> None:
    """An evening trip keeps its Montreal date, even when UTC is the next day."""
    # 2026-07-02 01:00:00 UTC is still 21:00 on 1 July in Montreal.
    start_ms = 1_782_954_000_000
    line = f"Alpha,A,45.0,-73.0,Beta,B,46.0,-74.0,{start_ms},{start_ms + TEN_MINUTES_MS}"

    assert _process(line, build_events=True).drain_events()[0].day == date(2026, 7, 1)
