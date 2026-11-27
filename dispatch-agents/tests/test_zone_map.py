"""Tests for ZoneMap."""

from bixi_common.domain.station import Station

from bixi_dispatch_agents.domain.zone_map import ZONES, ZoneMap


def test_matches_names_regardless_of_dashes_and_accents() -> None:
    """Spellings from the trip data map to their zones."""
    stations = [
        Station("1", "A", "Villeray—Saint-Michel—Parc-Extension", 45.54, -73.62),
        Station("2", "B", "LÎle-Bizard - Sainte-Geneviève", 45.49, -73.88),
        Station("3", "C", "VILLE-MARIE", 45.50, -73.57),
    ]

    zones = ZoneMap().assign(stations)

    assert [s.station_id for s in zones["rosemont-villeray"]] == ["1"]
    assert [s.station_id for s in zones["west"]] == ["2"]
    assert [s.station_id for s in zones["downtown"]] == ["3"]
    assert set(zones) == set(ZONES)


def test_unknown_arrondissement_joins_the_nearest_zone() -> None:
    """A station without a known arrondissement takes its nearest neighbour's zone."""
    stations = [
        Station("1", "A", "Ville-Marie", 45.500, -73.570),
        Station("2", "B", "Longueuil", 45.530, -73.510),
        Station("3", "C", None, 45.529, -73.511),
        Station("4", "D", None, None, None),
    ]

    zones = ZoneMap().assign(stations)

    assert [s.station_id for s in zones["south-shore"]] == ["2", "3"]
    assert all(s.station_id != "4" for members in zones.values() for s in members)
