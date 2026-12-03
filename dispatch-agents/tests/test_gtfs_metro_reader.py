"""Tests for GtfsMetroReader."""

import zipfile
from pathlib import Path

import pytest

from bixi_dispatch_agents.adapters.gtfs_metro_reader import GtfsMetroReader

FILES = {
    "routes.txt": "route_id,route_type\n1,1\n24,3\n",
    "trips.txt": "route_id,service_id,trip_id\n1,s,m1\n24,s,b1\n",
    "stop_times.txt": "trip_id,stop_id,stop_sequence\nm1,p1,1\nm1,p2,2\nm1,p3,3\nb1,bus,1\n",
    "stops.txt": (
        "stop_id,stop_name,stop_lat,stop_lon,location_type,parent_station\n"
        "STATION1,Station Berri-UQAM,45.515,-73.561,1,\n"
        "p1,Berri-UQAM quai 1,45.5151,-73.5611,0,STATION1\n"
        "p2,Berri-UQAM quai 2,45.5152,-73.5612,0,STATION1\n"
        "p3,Station Mont-Royal,45.524,-73.582,0,\n"
        "bus,Arret,45.5,-73.6,0,\n"
    ),
}


def _feed(path: Path, files: dict[str, str]) -> Path:
    """Write a GTFS zip.

    Args:
        path: Directory to write in.
        files: File names and contents.

    Returns:
        The zip's path.
    """
    feed = path / "gtfs.zip"
    with zipfile.ZipFile(feed, "w") as archive:
        for name, content in files.items():
            archive.writestr(name, content)
    return feed


def test_subway_platforms_become_their_parent_station_once(tmp_path: Path) -> None:
    """Two platforms give one station, a stop with no parent stays, and buses are left out."""
    stations = GtfsMetroReader().read(_feed(tmp_path, FILES))

    assert [(s.station_id, s.name, s.latitude) for s in stations] == [
        ("STATION1", "Station Berri-UQAM", 45.515),
        ("p3", "Station Mont-Royal", 45.524),
    ]


def test_a_feed_without_a_subway_is_refused(tmp_path: Path) -> None:
    """A wrong file fails loudly rather than running the baseline with no metro."""
    files = FILES | {"routes.txt": "route_id,route_type\n24,3\n"}

    with pytest.raises(ValueError):
        GtfsMetroReader().read(_feed(tmp_path, files))
