"""Port for the state the anomaly agent reads and the verdicts it stores."""

from collections.abc import Sequence
from datetime import date, datetime
from typing import Protocol

from bixi_common.domain.demand_forecast import DemandForecast
from bixi_common.domain.station_status import StationStatus

from bixi_dispatch_agents.domain.anomaly_report import AnomalyReport
from bixi_dispatch_agents.domain.live_state import LiveState
from bixi_dispatch_agents.domain.system_alert import SystemAlert


class AnomalyStore(Protocol):
    """Reads live state, history, forecasts, flows and alerts, and stores anomalies.

    Every read raises AnomalyReadError if it fails at the requested level.
    """

    def latest(self, consistency: str) -> LiveState:
        """Read the latest state of the stations still listed in the feed.

        Args:
            consistency: "QUORUM" or "ONE".

        Returns:
            Their latest state, and the time of the newest poll.
        """
        ...

    def forecasts(
        self, station_ids: Sequence[str], start: datetime, end: datetime, consistency: str
    ) -> dict[str, list[tuple[datetime, DemandForecast]]]:
        """Read stations' forecasts for the hours from start up to end.

        Args:
            station_ids: Stations to read.
            start: UTC start of the first hour.
            end: UTC end, not included.
            consistency: "QUORUM" or "ONE".

        Returns:
            Each station's forecast hours in time order, for stations that have any.
        """
        ...

    def average(
        self, station_id: str, weekday: int, hour: int, consistency: str
    ) -> DemandForecast | None:
        """Read a station's average demand for a local weekday and hour.

        Args:
            station_id: The station.
            weekday: Local weekday, where 0 is Monday.
            hour: Local hour.
            consistency: "QUORUM" or "ONE".

        Returns:
            The average, or None if there is none.
        """
        ...

    def history(
        self, station_id: str, start: datetime, end: datetime, consistency: str
    ) -> list[StationStatus]:
        """Read a station's reported changes between two times.

        Args:
            station_id: The station.
            start: UTC start.
            end: UTC end.
            consistency: "QUORUM" or "ONE".

        Returns:
            The changes, newest first.
        """
        ...

    def flows(
        self, station_id: str, weekday: int, hour: int, consistency: str
    ) -> list[tuple[str, float]]:
        """Read the average trips from a station to each destination in a weekday and hour.

        Args:
            station_id: The origin station.
            weekday: Local weekday, where 0 is Monday.
            hour: Local hour.
            consistency: "QUORUM" or "ONE".

        Returns:
            Destination station IDs with their average trips.
        """
        ...

    def alerts(self, consistency: str) -> list[SystemAlert]:
        """Read the alerts in the newest system_alerts snapshot.

        Args:
            consistency: "QUORUM" or "ONE".

        Returns:
            The alerts.
        """
        ...

    def reported(self, day: date, consistency: str) -> set[str]:
        """Read the stations already reported as anomalies on a day.

        Args:
            day: America/Montreal day.
            consistency: "QUORUM" or "ONE".

        Returns:
            Their station IDs.
        """
        ...

    def write(self, report: AnomalyReport, consistency: str) -> bool:
        """Store one anomaly.

        Args:
            report: The verdict, which must be an anomaly.
            consistency: Level the state behind it was read at.

        Returns:
            Whether it was stored.
        """
        ...
