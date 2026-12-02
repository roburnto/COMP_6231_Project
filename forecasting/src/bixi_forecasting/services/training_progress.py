"""The state of a training run, as the demo console shows it."""

import threading
from collections.abc import Sequence
from datetime import datetime

from bixi_forecasting.domain.target_result import TargetResult
from bixi_forecasting.ports.progress_reporter import ProgressReporter


class TrainingProgress:
    """Keeps the run's state and publishes all of it on every change.

    Stages, in order: "reading", "training", "forecasting", then "done" or "failed".
    """

    def __init__(
        self,
        reporter: ProgressReporter,
        targets: Sequence[str],
        rounds_total: int,
        workers: int,
        started_at: datetime,
    ) -> None:
        """Start in the reading stage, without publishing yet.

        Args:
            reporter: Where the state is published.
            targets: The targets trained, in order.
            rounds_total: Boosting rounds in each model.
            workers: Ray Train workers that share each model.
            started_at: When the run started, in UTC.
        """
        self._reporter = reporter
        self._lock = threading.Lock()
        self._fields: dict[str, str] = {
            "stage": "reading",
            "targets": ",".join(targets),
            "rounds_total": str(rounds_total),
            "workers": str(workers),
            "started_at": started_at.isoformat(),
        }

    def fields(self) -> dict[str, str]:
        """Return a copy of the current state.

        Returns:
            The state as published.
        """
        with self._lock:
            return dict(self._fields)

    def update(self, **fields: object) -> None:
        """Change some fields and publish the whole state.

        Args:
            **fields: Fields to set. None removes a field.
        """
        with self._lock:
            for name, value in fields.items():
                if value is None:
                    self._fields.pop(name, None)
                else:
                    self._fields[name] = str(value)
            snapshot = dict(self._fields)
        self._reporter.report(snapshot)

    def start_target(self, target: str) -> None:
        """Move to training one target from zero rounds.

        Args:
            target: The target about to be trained.
        """
        self.update(stage="training", target=target, rounds_done=0, attempts=0)

    def finish_target(self, result: TargetResult) -> None:
        """Record one target's training time, restarts and test accuracy.

        Args:
            result: The target's result.
        """
        prefix = result.target
        self.update(
            rounds_done=result.boost_rounds,
            attempts=result.attempts,
            **{
                f"{prefix}_seconds": round(result.training_seconds, 1),
                f"{prefix}_attempts": result.attempts,
                f"{prefix}_mae": round(result.lightgbm.mae, 3),
                f"{prefix}_baseline_mae": round(result.baseline.mae, 3),
                f"{prefix}_winner": result.winner,
            },
        )
