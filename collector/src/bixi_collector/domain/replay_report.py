"""The summary of a snapshot replay run."""

from dataclasses import dataclass
from datetime import datetime
from typing import Any


@dataclass(frozen=True)
class ReplayReport:
    """Totals for a completed replay.

    Attributes:
        started_at: UTC time the run started.
        deployment: Where the cluster ran, one device or laptops.
        speed: Replay speed factor, where 0 means as fast as possible.
        first_fetched_at: Fetch time of the first replayed snapshot, if any.
        last_fetched_at: Fetch time of the last replayed snapshot, if any.
        snapshots: Snapshots replayed.
        failed_snapshots: Snapshots with at least one failed write.
        requests: Write requests sent.
        failed_requests: Write requests that failed.
        elapsed_seconds: Wall-clock duration of the replay.
    """

    started_at: datetime
    deployment: str
    speed: float
    first_fetched_at: datetime | None
    last_fetched_at: datetime | None
    snapshots: int
    failed_snapshots: int
    requests: int
    failed_requests: int
    elapsed_seconds: float

    def to_dict(self) -> dict[str, Any]:
        """Convert the report to JSON-compatible values.

        Returns:
            The report, with the write rate added.
        """
        rate = self.requests / self.elapsed_seconds if self.elapsed_seconds > 0 else 0.0
        return {
            "experiment": "replay",
            "started_at": self.started_at.isoformat(),
            "deployment": self.deployment,
            "speed": self.speed,
            "first_fetched_at": self.first_fetched_at and self.first_fetched_at.isoformat(),
            "last_fetched_at": self.last_fetched_at and self.last_fetched_at.isoformat(),
            "snapshots": self.snapshots,
            "failed_snapshots": self.failed_snapshots,
            "requests": self.requests,
            "failed_requests": self.failed_requests,
            "elapsed_seconds": round(self.elapsed_seconds, 1),
            "writes_per_second": round(rate, 1),
        }
