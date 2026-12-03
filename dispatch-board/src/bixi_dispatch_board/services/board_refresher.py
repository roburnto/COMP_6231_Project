"""Keeping the board's content up to date, falling back to ONE when QUORUM fails."""

import logging
import threading
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from bixi_dispatch_board.domain.board_snapshot import BoardSnapshot
from bixi_dispatch_board.ports.board_read_error import BoardReadError
from bixi_dispatch_board.ports.board_source import BoardSource
from bixi_dispatch_board.services.risk_ranking import rank_stations

logger = logging.getLogger(__name__)


class BoardRefresher:
    """Reads at QUORUM, or at ONE with a stale marker when a QUORUM read fails."""

    def __init__(
        self,
        source: BoardSource,
        top: int,
        forecast_hour: datetime | None,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        """Initialize the refresher with no content yet.

        Args:
            source: Where rows are read from.
            top: Stations to show.
            forecast_hour: A fixed forecast hour in UTC, or None for the current hour.
            clock: Current UTC time.
        """
        self._source = source
        self._top = top
        self._forecast_hour = forecast_hour
        self._clock = clock
        self._lock = threading.Lock()
        self._snapshot: BoardSnapshot | None = None
        self._stations: list[dict[str, Any]] = []

    def snapshot(self) -> BoardSnapshot | None:
        """Return the latest content.

        Returns:
            The snapshot from the latest refresh, or None before the first one finishes.
        """
        with self._lock:
            return self._snapshot

    def stations(self) -> dict[str, Any]:
        """Return every in-service station with a position, for the map.

        Returns:
            The latest snapshot's time, and each station's ID, name, position, risk kind, rank
            and bikes and docks now and in an hour, most at risk first.
        """
        with self._lock:
            snapshot = self._snapshot
            stations = self._stations
        return {
            "generated_at": None if snapshot is None else snapshot.generated_at.isoformat(),
            "top": self._top,
            "stations": stations,
        }

    def refresh(self) -> BoardSnapshot:
        """Read and rank once, trying QUORUM first so the board recovers on its own.

        Returns:
            The new snapshot. If both levels fail, the previous rows marked as stale.
        """
        now = self._clock()
        hour = self._forecast_hour or now.replace(minute=0, second=0, microsecond=0)
        requests = 0
        failures = 0
        errors: list[str] = []
        for consistency in ("QUORUM", "ONE"):
            try:
                reading = self._source.read(consistency, hour)
            except BoardReadError as error:
                requests += error.requests
                failures += error.failed_requests
                errors.append(f"{consistency}: {error}")
                logger.warning("Board read at %s failed: %s", consistency, error)
                continue
            ranked, out_of_service, without_status = rank_stations(reading)
            stations = [
                {
                    "id": row.station_id,
                    "name": row.name,
                    "lat": row.latitude,
                    "lon": row.longitude,
                    "kind": row.kind,
                    "rank": rank,
                    "bikes": row.bikes_available,
                    "docks": row.docks_available,
                    "bikes_1h": round(row.projected_bikes, 1),
                    "docks_1h": round(row.projected_docks, 1),
                }
                for rank, row in enumerate(ranked, start=1)
                if row.latitude is not None and row.longitude is not None
            ]
            snapshot = BoardSnapshot(
                generated_at=now,
                forecast_hour=hour,
                consistency=consistency,
                stale=consistency != "QUORUM",
                rows=tuple(ranked[: self._top]),
                in_service=len(ranked),
                out_of_service=out_of_service,
                without_status=without_status,
                requests=requests + reading.requests,
                failed_requests=failures,
                error="; ".join(errors) or None,
            )
            break
        else:
            snapshot = self._failed(now, hour, requests, failures, "; ".join(errors))
            stations = None
        with self._lock:
            self._snapshot = snapshot
            if stations is not None:
                self._stations = stations
        return snapshot

    def _failed(
        self, now: datetime, hour: datetime, requests: int, failures: int, error: str
    ) -> BoardSnapshot:
        """Build the snapshot for a refresh where every level failed.

        Args:
            now: Time of the refresh.
            hour: Forecast hour of the refresh.
            requests: Requests made.
            failures: Requests that failed.
            error: Why each level failed.

        Returns:
            The previous rows marked as stale, or an empty board if there are none.
        """
        previous = self.snapshot()
        if previous is not None:
            return previous.marked_stale(requests, failures, error)
        return BoardSnapshot(
            generated_at=now,
            forecast_hour=hour,
            consistency=None,
            stale=True,
            rows=(),
            in_service=0,
            out_of_service=0,
            without_status=0,
            requests=requests,
            failed_requests=failures,
            error=error,
        )
