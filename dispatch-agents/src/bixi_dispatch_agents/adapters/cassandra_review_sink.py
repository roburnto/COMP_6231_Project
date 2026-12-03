"""Writing the model's plan reviews onto the rows in dispatch_plans."""

from datetime import UTC, datetime
from typing import Any
from zoneinfo import ZoneInfo

from bixi_common.adapters.logged_reader import LoggedReader

from bixi_dispatch_agents.domain.plan_review import PlanReview
from bixi_dispatch_agents.domain.zone_plan import ZonePlan

MONTREAL = ZoneInfo("America/Montreal")
LEVELS = ("QUORUM", "ONE")


class CassandraReviewSink:
    """Updates each move's row with the verdict, so the board reads plan and review together.

    The solver's row is written first. Only rows whose move has a fixed ID are updated, so a
    review never creates a row the solver did not write.
    """

    def __init__(
        self, session: Any, reader: LoggedReader, clock: Any = lambda: datetime.now(UTC)
    ) -> None:
        """Prepare the statement.

        Args:
            session: An open session, with one execution profile per consistency level.
            reader: Sends and logs each write.
            clock: Current UTC time, stamped on each verdict.
        """
        self._reader = reader
        self._clock = clock
        self._update = session.prepare(
            "UPDATE dispatch_plans SET review_verdict = ?, review_rank = ?, review_reason = ?, "
            "review_model = ?, reviewed_at = ?, review_consistency = ? "
            "WHERE zone = ? AND day = ? AND planned_at = ? AND move_id = ?"
        )

    def write(self, plan: ZonePlan, review: PlanReview) -> bool:
        """Store each move's verdict at QUORUM, or at ONE if a QUORUM write fails.

        The level written at is stored with the verdict, so the board can tell a review that
        reached a quorum from one that may not have.

        Args:
            plan: The plan as it was stored.
            review: A review with one verdict per move.

        Returns:
            Whether every verdict was stored at some level.
        """
        day = plan.planned_at.astimezone(MONTREAL).date()
        now = self._clock()
        pending = [v for v in review.moves if plan.moves[v.index].move_id is not None]
        if len(pending) != len(review.moves):
            return False
        for level in LEVELS:
            rows = [
                (
                    verdict.verdict,
                    verdict.rank,
                    verdict.reason,
                    review.model,
                    now,
                    level,
                    plan.zone,
                    day,
                    plan.planned_at,
                    plan.moves[verdict.index].move_id,
                )
                for verdict in pending
            ]
            results = self._reader.run_each(self._update, rows, "write_review", level)
            pending = [v for v, result in zip(pending, results, strict=True) if result is None]
            if not pending:
                return True
        return False
