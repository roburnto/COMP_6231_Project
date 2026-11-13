"""Tests for validating input before changing Cassandra."""

from pathlib import Path
from unittest.mock import Mock, patch

import pytest

from bixi_pipeline.jobs.load_run import run_load
from bixi_pipeline.settings import PipelineSettings


@pytest.mark.parametrize("bad_header", [False, True])
def test_bad_input_fails_before_writing_stations(tmp_path: Path, bad_header: bool) -> None:
    """Missing CSVs or unexpected columns cannot partially update the station reference."""
    if bad_header:
        (tmp_path / "trips2026.csv").write_text("unexpected,columns\n", encoding="utf-8")
    settings = PipelineSettings.from_env(
        {
            "CASSANDRA_CONTACT_POINTS": "cassandra-1",
            "CASSANDRA_LOCAL_DC": "dc1",
            "CASSANDRA_KEYSPACE": "bixi",
            "TRIP_DATA_DIR": str(tmp_path),
            "GBFS_DATA_DIR": str(tmp_path),
        }
    )
    source = Mock()
    with patch("bixi_pipeline.jobs.load_run.open_session") as connect:
        with pytest.raises(ValueError if bad_header else FileNotFoundError):
            run_load(settings, source)

    source.load.assert_not_called()
    connect.assert_not_called()
