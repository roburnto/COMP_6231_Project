"""Tests for rejecting run settings that could silently omit data."""

import pytest

from bixi_pipeline.settings import PipelineSettings

ENV = {
    "CASSANDRA_CONTACT_POINTS": "cassandra-1,cassandra-2",
    "CASSANDRA_LOCAL_DC": "dc1",
    "CASSANDRA_KEYSPACE": "bixi",
    "TRIP_DATA_DIR": "/data/raw/trip_history",
    "GBFS_DATA_DIR": "/data/raw/gbfs",
}


@pytest.mark.parametrize("limit", ["0", "-1"])
def test_nonpositive_sample_limit_is_rejected(limit: str) -> None:
    """A sample limit cannot silently process zero chunks or omit the last one."""
    with pytest.raises(ValueError, match="PIPELINE_MAX_CHUNKS_PER_FILE must be positive"):
        PipelineSettings.from_env({**ENV, "PIPELINE_MAX_CHUNKS_PER_FILE": limit})


@pytest.mark.parametrize("end", ["2025-01-01", "2024-12-31"])
def test_empty_or_reversed_demand_window_is_rejected(end: str) -> None:
    """An invalid averaging window fails instead of leaving old demand rows untouched."""
    with pytest.raises(ValueError, match="PIPELINE_DEMAND_END must be after"):
        PipelineSettings.from_env({**ENV, "PIPELINE_DEMAND_END": end})


def test_default_run_writes_only_2026_trips_and_holds_out_august() -> None:
    """The defaults preserve the Task 1 load and Task 3 evaluation split."""
    settings = PipelineSettings.from_env(ENV)

    assert settings.trip_write_years == frozenset({2026})
    assert settings.max_chunks_per_file is None
    assert settings.demand_start.isoformat() == "2025-01-01"
    assert settings.demand_end.isoformat() == "2026-08-01"
    assert settings.deployment == "one-device"
    assert settings.results_dir is None


def test_unknown_deployment_is_rejected() -> None:
    """A mistyped deployment must not label a report wrongly."""
    with pytest.raises(ValueError):
        PipelineSettings.from_env({**ENV, "BIXI_DEPLOYMENT": "cloud"})
