"""Tests for publishing training progress to the demo console."""

from collections.abc import Mapping
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any

import pytest

from bixi_forecasting.adapters.cassandra_progress_reporter import CassandraProgressReporter
from bixi_forecasting.domain.accuracy import Accuracy
from bixi_forecasting.domain.target_result import TargetResult
from bixi_forecasting.jobs.checkpoint_store import CheckpointStore
from bixi_forecasting.jobs.progress_callback import ProgressCallback
from bixi_forecasting.services.training_progress import TrainingProgress

NOW = datetime(2026, 12, 2, 20, tzinfo=UTC)


class FakeSession:
    """Keeps each executed statement, or fails every write.

    Attributes:
        executed: Each (statement, values) executed.
        failing: Whether execute raises.
    """

    def __init__(self, failing: bool = False) -> None:
        """Initialize the session.

        Args:
            failing: Whether execute raises.
        """
        self.executed: list[tuple[str, Any]] = []
        self.failing = failing

    def prepare(self, query: str) -> str:
        """Return the query itself as the prepared statement.

        Args:
            query: The CQL.

        Returns:
            The query.
        """
        return query

    def execute(self, statement: str, values: Any) -> None:
        """Record or fail one write.

        Args:
            statement: The prepared statement.
            values: Bound values.

        Raises:
            RuntimeError: If the session is failing.
        """
        if self.failing:
            raise RuntimeError("no hosts")
        self.executed.append((statement, values))


class ListReporter:
    """Keeps every published state.

    Attributes:
        reports: Each state published, in order.
    """

    def __init__(self) -> None:
        """Start with nothing published."""
        self.reports: list[dict[str, str]] = []

    def report(self, fields: Mapping[str, str]) -> None:
        """Keep one state.

        Args:
            fields: The state.
        """
        self.reports.append(dict(fields))


def test_reporter_replaces_the_training_entry_with_a_ttl() -> None:
    """Each report overwrites the whole entry, so an earlier run's fields never linger."""
    session = FakeSession()

    CassandraProgressReporter(session, clock=lambda: NOW).report({"stage": "training"})

    [(statement, values)] = session.executed
    assert "SET roles = ?, capabilities = ?" in statement
    assert values == (300, {"demand-forecasting"}, {"stage": "training"}, NOW, "training")


def test_reporter_never_raises() -> None:
    """A failed write must not stop training."""
    CassandraProgressReporter(FakeSession(failing=True)).report({"stage": "training"})


def test_progress_moves_through_the_stages_and_keeps_each_targets_result() -> None:
    """The console sees the target, its rounds and restarts, then its accuracy."""
    reporter = ListReporter()
    progress = TrainingProgress(reporter, ("departures", "arrivals"), 200, 4, NOW)

    progress.update()
    progress.start_target("departures")
    progress.update(rounds_done=45, attempts=2, ray_nodes=3)
    progress.finish_target(
        TargetResult(
            target="departures",
            lightgbm=Accuracy(mae=1.4661, rmse=2.0),
            baseline=Accuracy(mae=1.5502, rmse=2.2),
            stored_baseline=Accuracy(mae=1.6, rmse=2.3),
            training_seconds=111.04,
            attempts=2,
            boost_rounds=200,
        )
    )
    progress.update(stage="done", target=None)

    assert reporter.reports[0] == {
        "stage": "reading",
        "targets": "departures,arrivals",
        "rounds_total": "200",
        "workers": "4",
        "started_at": NOW.isoformat(),
    }
    assert reporter.reports[2]["rounds_done"] == "45"
    assert reporter.reports[2]["attempts"] == "2"
    final = reporter.reports[-1]
    assert final["stage"] == "done"
    assert "target" not in final
    assert final["departures_mae"] == "1.466"
    assert final["departures_baseline_mae"] == "1.55"
    assert final["departures_attempts"] == "2"
    assert final["departures_seconds"] == "111.0"
    assert final["departures_winner"] == "lightgbm"


def test_store_progress_follows_the_model_back_after_a_restart() -> None:
    """Rounds go back to the checkpoint after a restart, while starts keep counting."""
    store = CheckpointStore()
    store.record_attempt("departures")
    store.report_rounds("departures", 45)
    store.record_attempt("departures")
    store.report_rounds("departures", 40)

    assert store.progress("departures") == (40, 2)
    assert store.progress("arrivals") == (0, 0)


def test_callback_rejects_a_zero_interval() -> None:
    """A zero interval would never report."""
    with pytest.raises(ValueError):
        ProgressCallback(lambda rounds: None, 0)


def test_callback_reports_every_interval_and_the_last_round() -> None:
    """Resumed at 40 of 52 with an interval of 5, reports hold 45, 50 and 52 rounds."""
    reported: list[int] = []
    callback = ProgressCallback(reported.append, 5)
    for iteration in range(40, 52):
        callback(SimpleNamespace(iteration=iteration, end_iteration=52))

    assert reported == [45, 50, 52]
