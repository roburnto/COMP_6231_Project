"""Percentiles of request latencies."""

import math
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any


def _nearest_rank(ordered: Sequence[float], percent: float) -> float:
    """Pick a percentile from sorted values with the nearest-rank method.

    Args:
        ordered: Non-empty values in ascending order.
        percent: The percentile, from 0 to 100.

    Returns:
        The smallest value with at least that share of values at or below it.
    """
    rank = max(math.ceil(percent / 100 * len(ordered)), 1)
    return ordered[rank - 1]


@dataclass(frozen=True)
class LatencySummary:
    """Count, mean and percentiles of a set of latencies.

    Attributes:
        count: Number of latencies.
        mean_ms: Mean latency, or None if there were none.
        p50_ms: Median latency, or None if there were none.
        p95_ms: 95th percentile latency, or None if there were none.
        p99_ms: 99th percentile latency, or None if there were none.
    """

    count: int
    mean_ms: float | None
    p50_ms: float | None
    p95_ms: float | None
    p99_ms: float | None

    @classmethod
    def of(cls, latencies_ms: Sequence[float]) -> "LatencySummary":
        """Summarize a set of latencies.

        Args:
            latencies_ms: Latencies in milliseconds, in any order.

        Returns:
            The summary.
        """
        if not latencies_ms:
            return cls(0, None, None, None, None)
        ordered = sorted(latencies_ms)
        return cls(
            count=len(ordered),
            mean_ms=sum(ordered) / len(ordered),
            p50_ms=_nearest_rank(ordered, 50),
            p95_ms=_nearest_rank(ordered, 95),
            p99_ms=_nearest_rank(ordered, 99),
        )

    def to_dict(self) -> dict[str, Any]:
        """Convert the summary to JSON-compatible values.

        Returns:
            The summary, with latencies rounded to microseconds.
        """
        return {
            name: round(value, 3) if isinstance(value, float) else value
            for name, value in vars(self).items()
        }
