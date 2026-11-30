"""Run progress announced in node_registry."""

import logging
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

logger = logging.getLogger(__name__)

NODE_ID = "pipeline"
ROLE = "trip-data-pipeline"
TTL_SECONDS = 300


class CassandraProgressReporter:
    """Announces the run as a node_registry entry with its chunk counts.

    The entry expires a few minutes after the last update, so a finished or failed run
    drops out of the Cluster View on its own.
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
            "UPDATE node_registry USING TTL ? SET roles = roles + ?, "
            "capabilities = capabilities + ?, seen_at = ? WHERE node_id = ?"
        )

    def report(self, done: int, total: int) -> None:
        """Write the current counts, logging instead of raising if the write fails.

        Args:
            done: Chunks finished.
            total: Chunks in the run.
        """
        capabilities = {"chunks_done": str(done), "chunks_total": str(total)}
        values = (TTL_SECONDS, {ROLE}, capabilities, self._clock(), NODE_ID)
        try:
            self._session.execute(self._announce, values)
        # Progress is only for display, so a failed write must never stop the load.
        except Exception as error:
            logger.warning("Could not publish progress %d/%d: %s", done, total, error)
