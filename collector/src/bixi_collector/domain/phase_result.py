"""The outcome of one benchmark phase."""

from dataclasses import dataclass
from typing import Any

from bixi_collector.domain.latency_summary import LatencySummary


@dataclass(frozen=True)
class PhaseResult:
    """Throughput and latency of one operation at one consistency level.

    Attributes:
        requests: Requests sent.
        failed: Requests that failed.
        elapsed_seconds: Wall-clock time for all requests to finish.
        latency: Latencies of the requests that succeeded.
    """

    requests: int
    failed: int
    elapsed_seconds: float
    latency: LatencySummary

    @property
    def throughput_per_second(self) -> float:
        """Return successful requests per second of wall-clock time."""
        if self.elapsed_seconds <= 0:
            return 0.0
        return (self.requests - self.failed) / self.elapsed_seconds

    def to_dict(self) -> dict[str, Any]:
        """Convert the result to JSON-compatible values.

        Returns:
            The result, including its throughput.
        """
        return {
            "requests": self.requests,
            "failed": self.failed,
            "elapsed_seconds": round(self.elapsed_seconds, 3),
            "throughput_per_second": round(self.throughput_per_second, 1),
            "latency_ms": self.latency.to_dict(),
        }
