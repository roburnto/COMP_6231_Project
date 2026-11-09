"""Tests for GbfsStationSource."""

import gzip
import json
from pathlib import Path

import pytest

from bixi_pipeline.adapters.gbfs_station_source import GbfsStationSource


def _record(name: str) -> bytes:
    """Build one compressed snapshot line holding one station."""
    station = {"station_id": "1", "name": name, "lat": 45.0, "lon": -73.0, "capacity": 20}
    line = json.dumps({"payload": {"data": {"stations": [station]}}}) + "\n"
    return gzip.compress(line.encode("utf-8"))


def _snapshot_file(root: Path, hour: str) -> Path:
    """Create the parent directories of an hourly snapshot file."""
    path = root / "station_information" / "date=2026-11-09" / f"hour={hour}.jsonl.gz"
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def test_reads_the_last_snapshot_of_the_newest_file(tmp_path: Path) -> None:
    """The most recent snapshot wins."""
    _snapshot_file(tmp_path, "16").write_bytes(_record("Old"))
    _snapshot_file(tmp_path, "17").write_bytes(_record("Middle") + _record("Newest"))

    stations = GbfsStationSource(tmp_path).load()

    assert [station.name for station in stations] == ["Newest"]


def test_an_unreadable_newest_file_falls_back_to_an_older_one(tmp_path: Path) -> None:
    """A torn file does not stop the run."""
    _snapshot_file(tmp_path, "16").write_bytes(_record("Old"))
    _snapshot_file(tmp_path, "17").write_bytes(_record("Torn")[:9])

    assert GbfsStationSource(tmp_path).load()[0].name == "Old"


def test_no_snapshots_is_an_error(tmp_path: Path) -> None:
    """Running with no recorded stations fails clearly."""
    with pytest.raises(FileNotFoundError):
        GbfsStationSource(tmp_path).load()
