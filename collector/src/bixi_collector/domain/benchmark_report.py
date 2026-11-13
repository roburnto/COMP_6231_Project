"""The summary of a consistency benchmark run."""

from dataclasses import dataclass
from datetime import datetime
from typing import Any

from bixi_collector.domain.phase_result import PhaseResult


@dataclass(frozen=True)
class BenchmarkReport:
    """Write and read results for each consistency level.

    Attributes:
        started_at: UTC time the run started.
        deployment: Where the cluster ran, one device or laptops.
        concurrency: Requests allowed in flight.
        table: Table the benchmark wrote to and read from.
        station_prefix: Prefix of the synthetic station IDs it used.
        writes: Write results by consistency level.
        reads: Read results by consistency level.
    """

    started_at: datetime
    deployment: str
    concurrency: int
    table: str
    station_prefix: str
    writes: dict[str, PhaseResult]
    reads: dict[str, PhaseResult]

    def to_dict(self) -> dict[str, Any]:
        """Convert the report to JSON-compatible values.

        Returns:
            The report, grouped by consistency level.
        """
        return {
            "experiment": "consistency-benchmark",
            "started_at": self.started_at.isoformat(),
            "deployment": self.deployment,
            "concurrency": self.concurrency,
            "table": self.table,
            "station_prefix": self.station_prefix,
            "levels": {
                level: {
                    "write": self.writes[level].to_dict(),
                    "read": self.reads[level].to_dict(),
                }
                for level in self.writes
            },
        }
