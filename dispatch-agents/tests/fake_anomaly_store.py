"""An in-memory stand-in for the anomaly store."""

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date, datetime

from bixi_common.domain.demand_forecast import DemandForecast
from bixi_common.domain.station_status import StationStatus

from bixi_dispatch_agents.domain.anomaly_report import AnomalyReport
from bixi_dispatch_agents.domain.live_state import LiveState
from bixi_dispatch_agents.domain.system_alert import SystemAlert
from bixi_dispatch_agents.ports.anomaly_read_error import AnomalyReadError


@dataclass
class FakeAnomalyStore:
    """Serves fixed state and records the anomalies written.

    Attributes:
        statuses: Latest state by station ID.
        forecast_hours: Forecast hours by station ID.
        averages: Weekday-and-hour averages by station ID.
        changes: Reported changes by station ID, newest first.
        trips: Flows by origin station ID.
        current_alerts: The alerts.
        already_reported: Stations reported today.
        written: Anomalies written, with their level.
        failing: Levels at which every read fails.
    """

    statuses: dict[str, StationStatus] = field(default_factory=dict)
    forecast_hours: dict[str, list[tuple[datetime, DemandForecast]]] = field(default_factory=dict)
    averages: dict[str, DemandForecast] = field(default_factory=dict)
    changes: dict[str, list[StationStatus]] = field(default_factory=dict)
    trips: dict[str, list[tuple[str, float]]] = field(default_factory=dict)
    current_alerts: list[SystemAlert] = field(default_factory=list)
    already_reported: set[str] = field(default_factory=set)
    written: list[tuple[AnomalyReport, str]] = field(default_factory=list)
    failing: set[str] = field(default_factory=set)

    def _check(self, consistency: str) -> None:
        """Fail if reads at this level are set to fail.

        Args:
            consistency: The level.

        Raises:
            AnomalyReadError: If the level is failing.
        """
        if consistency in self.failing:
            raise AnomalyReadError(f"unavailable at {consistency}")

    def latest(self, consistency: str) -> LiveState:
        """Return every station's latest state, polled at the newest report time."""
        self._check(consistency)
        reports = [s.reported_at for s in self.statuses.values() if s.reported_at]
        return LiveState(dict(self.statuses), max(reports, default=None))

    def forecasts(
        self, station_ids: Sequence[str], start: datetime, end: datetime, consistency: str
    ) -> dict[str, list[tuple[datetime, DemandForecast]]]:
        """Return the forecast hours inside the window."""
        self._check(consistency)
        found = {}
        for station_id in station_ids:
            hours = [(h, f) for h, f in self.forecast_hours.get(station_id, []) if start <= h < end]
            if hours:
                found[station_id] = hours
        return found

    def average(
        self, station_id: str, weekday: int, hour: int, consistency: str
    ) -> DemandForecast | None:
        """Return the station's average."""
        self._check(consistency)
        return self.averages.get(station_id)

    def history(
        self, station_id: str, start: datetime, end: datetime, consistency: str
    ) -> list[StationStatus]:
        """Return the station's changes."""
        self._check(consistency)
        return list(self.changes.get(station_id, []))

    def flows(
        self, station_id: str, weekday: int, hour: int, consistency: str
    ) -> list[tuple[str, float]]:
        """Return the station's flows."""
        self._check(consistency)
        return list(self.trips.get(station_id, []))

    def alerts(self, consistency: str) -> list[SystemAlert]:
        """Return the alerts."""
        self._check(consistency)
        return list(self.current_alerts)

    def reported(self, day: date, consistency: str) -> set[str]:
        """Return the stations reported today."""
        self._check(consistency)
        return set(self.already_reported)

    def write(self, report: AnomalyReport, consistency: str) -> bool:
        """Record an anomaly."""
        self.written.append((report, consistency))
        self.already_reported.add(report.station_id)
        return True
