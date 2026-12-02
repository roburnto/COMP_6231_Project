"""Training progress announced in node_registry."""

import logging
from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from typing import Any

logger = logging.getLogger(__name__)

NODE_ID = "training"
ROLE = "demand-forecasting"
TTL_SECONDS = 300


class CassandraProgressReporter:
    """Announces the run as a node_registry entry whose capabilities hold its state.

    Each report replaces the whole entry, so fields from an earlier run never linger. The
    entry expires a few minutes after the last report, so a finished or failed run drops out
    of the console on its own.
    """

    def __init__(
        self, session: Any, clock: Callable[[], datetime] = lambda: datetime.now(UTC)
    ) -> None:
        """Prepare the statement.

        Args:
            session: An open session that writes at QUORUM.
            clock: Current UTC time.
        """
        self._session = session
        self._clock = clock
        self._announce = session.prepare(
            "UPDATE node_registry USING TTL ? SET roles = ?, capabilities = ?, seen_at = ? "
            "WHERE node_id = ?"
        )

    def report(self, fields: Mapping[str, str]) -> None:
        """Write the state, logging instead of raising if the write fails.

        Args:
            fields: The whole current state.
        """
        values = (TTL_SECONDS, {ROLE}, dict(fields), self._clock(), NODE_ID)
        try:
            self._session.execute(self._announce, values)
        # Progress is only for display, so a failed write must never stop training.
        except Exception as error:
            logger.warning("Could not publish training progress: %s", error)
