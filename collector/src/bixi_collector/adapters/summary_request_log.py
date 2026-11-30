"""Request log that keeps one summary line per time window."""

import json
import logging
import threading
import time
from collections import defaultdict
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from bixi_common.domain.request_record import RequestRecord

from bixi_collector.domain.latency_summary import LatencySummary

logger = logging.getLogger(__name__)


class SummaryRequestLog:
    """Counts requests and appends one JSON line per window, for long-running writers.

    Each line gives successes, failures and p50/p99 latency for every operation
    and consistency level, plus the overall request rate. Writing to the file
    never raises, so a missing results directory cannot stop the caller.
    """

    def __init__(
        self,
        path: Path,
        interval_seconds: float = 60,
        clock: Callable[[], float] = time.monotonic,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        """Initialize the log without touching the file.

        Args:
            path: The JSON Lines file to append summaries to.
            interval_seconds: Length of each summary window.
            clock: Monotonic clock in seconds.
            now: Current UTC time, written on each line.
        """
        self._path = path
        self._interval = interval_seconds
        self._clock = clock
        self._now = now
        self._lock = threading.Lock()
        self._window_start: float | None = None
        self._latencies: defaultdict[tuple[str, str], list[float]] = defaultdict(list)
        self._failures: defaultdict[tuple[str, str], int] = defaultdict(int)
        self._last: tuple[float, dict[str, Any]] | None = None

    def latest_rate(self) -> dict[str, str]:
        """Give the last finished window's write rate, for announcing in the node registry.

        Returns:
            "writes_per_second" and "write_failures" from the last summary, or nothing if
            no summary was written in the last two windows, so a stopped writer drops out.
        """
        with self._lock:
            if self._last is None or self._clock() - self._last[0] > 2 * self._interval:
                return {}
            summary = self._last[1]
        return {
            "writes_per_second": str(summary["requests_per_second"]),
            "write_failures": str(summary["failures"]),
        }

    def record(self, entry: RequestRecord) -> None:
        """Count one request, and write a summary if its window has ended.

        Args:
            entry: The finished request.
        """
        with self._lock:
            if self._window_start is None:
                self._window_start = self._clock()
            key = (entry.operation, entry.consistency)
            if entry.success:
                self._latencies[key].append(entry.latency_ms)
            else:
                self._failures[key] += 1
            if self._clock() - self._window_start >= self._interval:
                summary = self._take_summary()
                self._last = (self._clock(), summary)
                self._append(summary)

    def close(self) -> None:
        """Write a summary of any requests counted since the last one."""
        with self._lock:
            if self._window_start is not None:
                self._append(self._take_summary())

    def _take_summary(self) -> dict[str, Any]:
        """Summarize the current window and start a new one.

        Returns:
            The summary line's values.
        """
        elapsed = self._clock() - (self._window_start or 0.0)
        groups = []
        for key in sorted(set(self._latencies) | set(self._failures)):
            latency = LatencySummary.of(self._latencies.get(key, []))
            groups.append(
                {
                    "operation": key[0],
                    "consistency": key[1],
                    "successes": latency.count,
                    "failures": self._failures.get(key, 0),
                    "p50_ms": None if latency.p50_ms is None else round(latency.p50_ms, 3),
                    "p99_ms": None if latency.p99_ms is None else round(latency.p99_ms, 3),
                }
            )
        requests = sum(g["successes"] + g["failures"] for g in groups)
        self._window_start = None
        self._latencies.clear()
        self._failures.clear()
        return {
            "time": self._now().isoformat(),
            "window_seconds": round(elapsed, 1),
            "requests": requests,
            "failures": sum(g["failures"] for g in groups),
            "requests_per_second": round(requests / elapsed, 1) if elapsed > 0 else None,
            "groups": groups,
        }

    def _append(self, summary: dict[str, Any]) -> None:
        """Append one summary line, logging instead of raising on failure.

        Args:
            summary: The summary line's values.
        """
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            with self._path.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(summary, separators=(",", ":")) + "\n")
        except OSError as error:
            logger.warning("Could not write request summary to %s: %s", self._path, error)
