"""Reading what the anomaly agent needs from Cassandra, and storing its verdicts."""

from collections.abc import Sequence
from datetime import UTC, date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from bixi_common.adapters.logged_reader import LoggedReader
from bixi_common.domain.demand_forecast import DemandForecast
from bixi_common.domain.station_status import StationStatus

from bixi_dispatch_agents.domain.anomaly_report import AnomalyReport
from bixi_dispatch_agents.domain.live_state import LiveState
from bixi_dispatch_agents.domain.system_alert import SystemAlert
from bixi_dispatch_agents.ports.anomaly_read_error import AnomalyReadError

MONTREAL = ZoneInfo("America/Montreal")
ALERTS_FEED = "system_alerts"
# A station missing from every poll in the last hour has been removed from the feed.
LISTED_WITHIN = timedelta(hours=1)


def _utc(value: datetime | None) -> datetime | None:
    """Mark a naive driver timestamp as UTC.

    Args:
        value: A timestamp as the driver returns it.

    Returns:
        The timestamp in UTC, or None.
    """
    if value is not None and value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value


class CassandraAnomalyStore:
    """Implements AnomalyStore with one prepared statement per read or write."""

    def __init__(self, session: Any, reader: LoggedReader) -> None:
        """Prepare the statements.

        Args:
            session: An open session, with one execution profile per consistency level.
            reader: Sends and logs each request.
        """
        self._reader = reader
        self._latest = session.prepare(
            "SELECT station_id, bikes_available, docks_available, is_installed, is_renting, "
            "is_returning, reported_at, last_seen_at FROM station_status_latest"
        )
        self._forecasts = session.prepare(
            "SELECT forecast_hour, predicted_departures, predicted_arrivals "
            "FROM station_demand_forecast "
            "WHERE station_id = ? AND forecast_hour >= ? AND forecast_hour < ?"
        )
        self._average = session.prepare(
            "SELECT avg_departures, avg_arrivals FROM station_hourly_demand "
            "WHERE station_id = ? AND weekday = ? AND hour = ?"
        )
        self._history = session.prepare(
            "SELECT bikes_available, docks_available, is_installed, is_renting, is_returning, "
            "reported_at FROM station_status_history "
            "WHERE station_id = ? AND day = ? AND reported_at >= ? AND reported_at <= ?"
        )
        self._flows = session.prepare(
            "SELECT destination_station_id, avg_trips FROM station_pair_flows "
            "WHERE origin_station_id = ? AND weekday = ? AND hour = ?"
        )
        self._alerts = session.prepare(
            "SELECT alert_id, type, station_ids, summary, starts_at, ends_at "
            "FROM system_alerts WHERE feed = ?"
        )
        self._reported = session.prepare("SELECT station_id FROM station_anomalies WHERE day = ?")
        self._insert = session.prepare(
            "INSERT INTO station_anomalies "
            "(day, detected_at, station_id, kind, reason, llm, model) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)"
        )

    def latest(self, consistency: str) -> LiveState:
        """Scan every station's latest state and keep those still listed in the feed.

        A station counts as listed if a poll within LISTED_WITHIN of the newest one saw it.

        Args:
            consistency: "QUORUM" or "ONE".

        Returns:
            The listed stations' latest state, and the time of the newest poll.

        Raises:
            AnomalyReadError: If the scan failed.
        """
        rows = self._run(self._latest, None, "scan_latest", consistency)
        seen = {row.station_id: _utc(row.last_seen_at) for row in rows}
        polled_at = max((t for t in seen.values() if t is not None), default=None)
        if polled_at is None:
            return LiveState({}, None)
        return LiveState(
            {
                row.station_id: StationStatus.from_row(row)
                for row in rows
                if seen[row.station_id] is not None
                and seen[row.station_id] >= polled_at - LISTED_WITHIN
            },
            polled_at,
        )

    def forecasts(
        self, station_ids: Sequence[str], start: datetime, end: datetime, consistency: str
    ) -> dict[str, list[tuple[datetime, DemandForecast]]]:
        """Read stations' forecasts for the hours from start up to end, one request each.

        Args:
            station_ids: Stations to read.
            start: UTC start of the first hour.
            end: UTC end, not included.
            consistency: "QUORUM" or "ONE".

        Returns:
            Each station's forecast hours in time order, for stations that have any.

        Raises:
            AnomalyReadError: If any read failed.
        """
        results = self._reader.run_each(
            self._forecasts,
            [(station_id, start, end) for station_id in station_ids],
            "read_forecast_window",
            consistency,
        )
        if any(rows is None for rows in results):
            raise AnomalyReadError("forecast reads failed")
        forecasts = {}
        for station_id, rows in zip(station_ids, results, strict=True):
            hours = sorted(
                (
                    (
                        _utc(row.forecast_hour),
                        DemandForecast(
                            row.predicted_departures or 0.0, row.predicted_arrivals or 0.0
                        ),
                    )
                    for row in rows or []
                ),
                key=lambda pair: pair[0],
            )
            if hours:
                forecasts[station_id] = hours
        return forecasts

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

        Raises:
            AnomalyReadError: If the read failed.
        """
        rows = self._run(
            self._average, (station_id, weekday, hour), "read_average_demand", consistency
        )
        if not rows:
            return None
        return DemandForecast(rows[0].avg_departures or 0.0, rows[0].avg_arrivals or 0.0)

    def history(
        self, station_id: str, start: datetime, end: datetime, consistency: str
    ) -> list[StationStatus]:
        """Read a station's reported changes, one partition per Montreal day in the range.

        Args:
            station_id: The station.
            start: UTC start.
            end: UTC end.
            consistency: "QUORUM" or "ONE".

        Returns:
            The changes, newest first.

        Raises:
            AnomalyReadError: If any read failed.
        """
        first = start.astimezone(MONTREAL).date()
        last = end.astimezone(MONTREAL).date()
        days = [first + timedelta(days=n) for n in range((last - first).days + 1)]
        results = self._reader.run_each(
            self._history,
            [(station_id, day, start, end) for day in days],
            "read_status_history",
            consistency,
        )
        if any(rows is None for rows in results):
            raise AnomalyReadError("history reads failed")
        changes = [StationStatus.from_row(row) for rows in results for row in rows or []]
        return sorted(
            changes, key=lambda s: s.reported_at or datetime.min.replace(tzinfo=UTC), reverse=True
        )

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

        Raises:
            AnomalyReadError: If the read failed.
        """
        rows = self._run(self._flows, (station_id, weekday, hour), "read_pair_flows", consistency)
        return [(row.destination_station_id, row.avg_trips or 0.0) for row in rows]

    def alerts(self, consistency: str) -> list[SystemAlert]:
        """Read the alerts in the newest system_alerts snapshot.

        Args:
            consistency: "QUORUM" or "ONE".

        Returns:
            The alerts.

        Raises:
            AnomalyReadError: If the read failed.
        """
        rows = self._run(self._alerts, (ALERTS_FEED,), "read_system_alerts", consistency)
        return [
            SystemAlert(
                alert_id=row.alert_id,
                type=row.type,
                station_ids=frozenset(row.station_ids or ()),
                summary=row.summary,
                starts_at=_utc(row.starts_at),
                ends_at=_utc(row.ends_at),
            )
            for row in rows
        ]

    def reported(self, day: date, consistency: str) -> set[str]:
        """Read the stations already reported as anomalies on a day.

        Args:
            day: America/Montreal day.
            consistency: "QUORUM" or "ONE".

        Returns:
            Their station IDs.

        Raises:
            AnomalyReadError: If the read failed.
        """
        rows = self._run(self._reported, (day,), "read_anomalies", consistency)
        return {row.station_id for row in rows}

    def write(self, report: AnomalyReport, consistency: str) -> bool:
        """Store one anomaly in the partition of its Montreal day.

        Args:
            report: The verdict, which must be an anomaly.
            consistency: Level the state behind it was read at.

        Returns:
            Whether it was stored.
        """
        values = (
            report.detected_at.astimezone(MONTREAL).date(),
            report.detected_at,
            report.station_id,
            report.kind,
            report.reason,
            report.llm,
            report.model,
        )
        return self._reader.run(self._insert, values, "write_anomaly", consistency) is not None

    def _run(
        self, statement: Any, values: tuple[Any, ...] | None, operation: str, consistency: str
    ) -> list[Any]:
        """Send one read, raising if it failed.

        Args:
            statement: The prepared statement.
            values: Bound values, or None.
            operation: Short name for the request log.
            consistency: Name of the execution profile.

        Returns:
            The rows.

        Raises:
            AnomalyReadError: If the read failed.
        """
        rows = self._reader.run(statement, values, operation, consistency)
        if rows is None:
            raise AnomalyReadError(f"{operation} failed at {consistency}")
        return rows
