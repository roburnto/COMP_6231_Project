"""Request log that also counts recent requests for the Cluster View."""

import threading
import time
from collections import deque
from collections.abc import Callable
from typing import Any

from bixi_common.domain.request_record import RequestRecord
from bixi_common.ports.request_log import RequestLog


class TallyingRequestLog:
    """Passes each request to another log, and keeps a window of outcomes per level.

    Attributes:
        window_seconds: Length of the counting window.
    """

    def __init__(
        self,
        inner: RequestLog,
        window_seconds: int = 60,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        """Initialize with an empty window.

        Args:
            inner: The log every request is also written to.
            window_seconds: Length of the counting window.
            clock: Monotonic clock in seconds.
        """
        self._inner = inner
        self.window_seconds = window_seconds
        self._clock = clock
        self._lock = threading.Lock()
        self._outcomes: deque[tuple[float, str, bool, str | None]] = deque()

    def record(self, entry: RequestRecord) -> None:
        """Write one request to the inner log and count it.

        Args:
            entry: The finished request.
        """
        self._inner.record(entry)
        with self._lock:
            self._outcomes.append((self._clock(), entry.consistency, entry.success, entry.error))
            self._prune()

    def counts(self) -> dict[str, dict[str, Any]]:
        """Count the requests in the window.

        Returns:
            Per consistency level, "successes", "failures" and "errors" by error type.
        """
        counts: dict[str, dict[str, Any]] = {}
        with self._lock:
            self._prune()
            for _, consistency, success, error in self._outcomes:
                level = counts.setdefault(
                    consistency, {"successes": 0, "failures": 0, "errors": {}}
                )
                if success:
                    level["successes"] += 1
                else:
                    level["failures"] += 1
                    name = error or "unknown"
                    level["errors"][name] = level["errors"].get(name, 0) + 1
        return counts

    def _prune(self) -> None:
        """Drop outcomes older than the window. The caller holds the lock."""
        oldest = self._clock() - self.window_seconds
        while self._outcomes and self._outcomes[0][0] < oldest:
            self._outcomes.popleft()
