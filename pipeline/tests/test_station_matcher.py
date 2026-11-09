"""Tests for StationMatcher."""

from bixi_pipeline.domain.station import Station
from bixi_pipeline.services.station_matcher import StationMatcher

STATIONS = [
    Station("1", "Métro Jean-Talon (Berri / Jean-Talon)", 45.5390, -73.6140, 20),
    Station("2", "Roy / Saint-Laurent", 45.5156, -73.5757, 30),
]


def test_exact_name_matches() -> None:
    """An identical name matches even with distant coordinates."""
    assert StationMatcher(STATIONS).match("Roy / Saint-Laurent", "0", "0") == "2"


def test_normalized_name_ignores_accents_case_and_punctuation() -> None:
    """Differences in accents, case and punctuation still match."""
    name = "metro jean talon berri jean talon"

    assert StationMatcher(STATIONS).match(name, "0", "0") == "1"


def test_nearest_station_within_100_metres_matches() -> None:
    """An unknown name beside a station matches by location."""
    assert StationMatcher(STATIONS).match("Old name", "45.5157", "-73.5757") == "2"


def test_a_distant_unknown_endpoint_does_not_match() -> None:
    """An unknown name more than 100 metres away has no match."""
    assert StationMatcher(STATIONS).match("Old name", "45.5200", "-73.5757") is None


def test_a_blank_name_does_not_match() -> None:
    """A trip with no end station is not matched by its coordinates."""
    assert StationMatcher(STATIONS).match("", "45.5156", "-73.5757") is None


def test_unusable_coordinates_do_not_match() -> None:
    """Coordinates that are not numbers mean no match."""
    assert StationMatcher(STATIONS).match("Old name", "n/a", "n/a") is None
