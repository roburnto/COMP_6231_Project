"""Tests for run settings and the report format."""

import json
from datetime import UTC, date, datetime
from pathlib import Path

import pytest

from bixi_forecasting.adapters.json_report_writer import JsonReportWriter
from bixi_forecasting.domain.accuracy import Accuracy
from bixi_forecasting.domain.target_result import TargetResult
from bixi_forecasting.domain.training_report import TrainingReport
from bixi_forecasting.services.montreal_time import local_midnight
from bixi_forecasting.settings import ForecastSettings

ENV = {
    "CASSANDRA_CONTACT_POINTS": "cassandra-1,cassandra-2",
    "CASSANDRA_LOCAL_DC": "dc1",
    "CASSANDRA_KEYSPACE": "bixi",
}


def test_defaults_train_to_july_2026_and_test_on_august() -> None:
    """The default split matches the Task 3 evaluation."""
    settings = ForecastSettings.from_env(ENV)

    assert settings.split.train_start == local_midnight(date(2025, 1, 1))
    assert settings.split.test_start == local_midnight(date(2026, 8, 1))
    assert settings.split.test_end == local_midnight(date(2026, 9, 1))
    assert settings.cassandra.contact_points == ("cassandra-1", "cassandra-2")
    assert settings.window_start is None
    assert settings.window_hours == 24
    assert settings.ranges == ()
    assert settings.write_batch_rows == 2_000
    assert settings.write_concurrency == 16
    assert settings.write_retries == 5
    assert settings.deployment == "one-device"


def test_unknown_deployment_is_rejected() -> None:
    """The report can only say one device or laptops."""
    with pytest.raises(ValueError, match="BIXI_DEPLOYMENT"):
        ForecastSettings.from_env({**ENV, "BIXI_DEPLOYMENT": "cloud"})


def test_reversed_split_is_rejected() -> None:
    """A test period before training would leak the future into training."""
    with pytest.raises(ValueError, match="increasing order"):
        ForecastSettings.from_env({**ENV, "FORECAST_TEST_START": "2024-12-01"})


@pytest.mark.parametrize("name", ["FORECAST_TRAIN_WORKERS", "FORECAST_CHECKPOINT_EVERY"])
def test_nonpositive_counts_are_rejected(name: str) -> None:
    """Zero workers or a zero checkpoint interval cannot run."""
    with pytest.raises(ValueError, match=name):
        ForecastSettings.from_env({**ENV, name: "0"})


def test_report_is_written_as_one_json_file(tmp_path: Path) -> None:
    """The report states the cluster mode, rows read and written, and both targets."""
    settings = ForecastSettings.from_env({**ENV, "BIXI_DEPLOYMENT": "laptops"})
    accuracy = Accuracy(0.5, 1.0)
    result = TargetResult("departures", accuracy, accuracy, accuracy, 10.0, 1, 200)
    started = datetime(2026, 11, 13, 15, 0, 5, tzinfo=UTC)
    report = TrainingReport(
        started_at=started,
        deployment=settings.deployment,
        ray_nodes=4,
        train_workers=4,
        cpus_per_worker=1,
        stations=2,
        count_rows=10,
        demand_rows=336,
        train_rows=100,
        test_rows=20,
        split=settings.split,
        targets=[result],
        read_seconds=1.0,
        forecast_start=int(started.timestamp()) - 5,
        forecast_hours=24,
        forecast_rows=48,
        elapsed_seconds=30.0,
    )
    path = JsonReportWriter(tmp_path / "task-3").write("training", report.to_dict(), started)
    written = json.loads(path.read_text(encoding="utf-8"))

    assert path.name == "training-20261113T150005Z.json"
    assert written["deployment"] == "laptops"
    assert written["rows_read"] == {"station_hourly_counts": 10, "station_hourly_demand": 336}
    assert written["forecast"]["rows_written"] == 48
    assert written["split"]["test_start"] == "2026-08-01T04:00:00+00:00"
    assert written["targets"]["departures"]["winner"] == "lightgbm"


def test_forecast_ranges_are_read_as_local_starts_and_ends() -> None:
    """Each comma-separated range is a start and an end joined by a slash."""
    settings = ForecastSettings.from_env(
        {
            **ENV,
            "FORECAST_RANGES": "2026-08-18T06:00/2026-08-18T10:00,"
            " 2026-07-02T19:00/2026-07-02T23:59",
        }
    )

    assert settings.ranges == (
        (datetime(2026, 8, 18, 6), datetime(2026, 8, 18, 10)),
        (datetime(2026, 7, 2, 19), datetime(2026, 7, 2, 23, 59)),
    )


@pytest.mark.parametrize(
    "value",
    [
        "2026-08-18T06:00",
        "2026-08-18T10:00/2026-08-18T06:00",
        "x/y",
        "2026-08-18T06:00/2026-08-18T10:00+00:00",
    ],
)
def test_malformed_forecast_ranges_are_refused(value: str) -> None:
    """A range without an end, ending before it starts, with an offset, or not a date stops."""
    with pytest.raises(ValueError):
        ForecastSettings.from_env({**ENV, "FORECAST_RANGES": value})
