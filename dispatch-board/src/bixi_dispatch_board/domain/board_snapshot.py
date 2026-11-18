"""The board's content after one refresh."""

from dataclasses import dataclass, replace
from datetime import datetime
from typing import Any

from bixi_dispatch_board.domain.station_risk import StationRisk


@dataclass(frozen=True)
class BoardSnapshot:
    """What the page shows, and how it was read.

    Attributes:
        generated_at: UTC time the rows were read.
        forecast_hour: UTC start of the forecast hour used.
        consistency: Level the rows were read at, or None if nothing could be read.
        stale: Whether the rows may be out of date, because they were read at ONE or are old.
        rows: Stations most at risk, most urgent first.
        in_service: Stations that were ranked.
        out_of_service: Stations left out because they are not installed, renting or returning.
        without_status: Stations left out because they have no latest state.
        requests: Database requests made in the latest refresh, including failed attempts.
        failed_requests: Requests that failed in the latest refresh.
        error: Why the latest refresh could not read fresh rows, if it could not.
    """

    generated_at: datetime
    forecast_hour: datetime
    consistency: str | None
    stale: bool
    rows: tuple[StationRisk, ...]
    in_service: int
    out_of_service: int
    without_status: int
    requests: int
    failed_requests: int
    error: str | None = None

    def marked_stale(self, requests: int, failed_requests: int, error: str) -> "BoardSnapshot":
        """Keep these rows after a failed refresh, marked as stale.

        Args:
            requests: Requests made by the failed refresh.
            failed_requests: Requests that failed in it.
            error: Why the refresh failed.

        Returns:
            A copy with the stale marker, the failed refresh's counts and its error.
        """
        return replace(
            self, stale=True, requests=requests, failed_requests=failed_requests, error=error
        )

    def to_dict(self) -> dict[str, Any]:
        """Convert the snapshot to JSON-compatible values.

        Returns:
            The snapshot, with times in ISO 8601 format.
        """
        return {
            "generated_at": self.generated_at.isoformat(),
            "forecast_hour": self.forecast_hour.isoformat(),
            "consistency": self.consistency,
            "stale": self.stale,
            "in_service": self.in_service,
            "out_of_service": self.out_of_service,
            "without_status": self.without_status,
            "requests": self.requests,
            "failed_requests": self.failed_requests,
            "error": self.error,
            "rows": [row.to_dict() for row in self.rows],
        }
