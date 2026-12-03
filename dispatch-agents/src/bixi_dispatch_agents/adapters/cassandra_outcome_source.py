"""Reading BIXI's own station flags from the recorded status history and alerts."""

from collections.abc import Mapping, Sequence
from datetime import UTC, date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from bixi_common.adapters.logged_reader import LoggedReader

from bixi_dispatch_agents.domain.station_outcome import StationOutcome

MONTREAL = ZoneInfo("America/Montreal")
ALERTS_FEED = "system_alerts"
# How far back to look for a station's last report before the verdict.
LOOK_BACK = timedelta(days=1)
CONSISTENCY = "ONE"


class CassandraOutcomeSource:
    """Implements OutcomeSource with station_status_history and system_alerts.

    The system_alerts table holds only the newest snapshot, so an alert that started and ended
    before the judge runs is missed, but each alert it holds is placed by its own start and end
    times. It only reads, at ONE, since a late or missing row changes one station's outcome and the
    judge is run long after the window, when every replica has the rows.
    """

    def __init__(self, session: Any, reader: LoggedReader) -> None:
        """Prepare the statements.

        Args:
            session: An open session, with one execution profile per consistency level.
            reader: Sends and logs each request.
        """
        self._reader = reader
        self._stations = session.prepare("SELECT station_id FROM stations")
        self._history = session.prepare(
            "SELECT reported_at, is_installed, is_renting, is_returning "
            "FROM station_status_history "
            "WHERE station_id = ? AND day = ? AND reported_at >= ? AND reported_at <= ?"
        )
        self._alerts = session.prepare(
            "SELECT station_ids, starts_at, ends_at FROM system_alerts WHERE feed = ?"
        )

    def station_ids(self) -> list[str]:
        """List every station in the stations table.

        Returns:
            Station IDs, sorted.

        Raises:
            RuntimeError: If the read failed.
        """
        rows = self._reader.run(self._stations, None, "judge_stations", CONSISTENCY)
        if rows is None:
            raise RuntimeError("Could not read the stations")
        return sorted(row.station_id for row in rows)

    def outcomes(
        self, station_ids: Sequence[str], at: datetime, until: datetime
    ) -> Mapping[str, StationOutcome]:
        """Read each station's reports around the verdict, and the current alerts.

        Args:
            station_ids: The stations.
            at: UTC time of the verdict.
            until: UTC end of the window.

        Returns:
            Each station's outcome, by ID.

        Raises:
            RuntimeError: If a read failed.
        """
        start = at - LOOK_BACK
        days = _days(start, until)
        parameters = [(s, day, start, until) for s in station_ids for day in days]
        results = self._reader.run_each(self._history, parameters, "judge_history", CONSISTENCY)
        reports: dict[str, list[Any]] = {s: [] for s in station_ids}
        for (station_id, *_), rows in zip(parameters, results, strict=True):
            if rows is None:
                raise RuntimeError(f"Could not read the history of station {station_id}")
            reports[station_id].extend(rows)
        alerts = self._reader.run(self._alerts, (ALERTS_FEED,), "judge_alerts", CONSISTENCY)
        if alerts is None:
            raise RuntimeError("Could not read the system alerts")
        before: set[str] = set()
        after: set[str] = set()
        for row in alerts:
            started = None if row.starts_at is None else _utc(row.starts_at)
            ended = None if row.ends_at is None else _utc(row.ends_at)
            if ended is not None and ended <= at:
                continue
            # An alert with no start time may have been there all along, so it counts as before.
            if started is None or started <= at:
                before.update(row.station_ids or ())
            elif started <= until:
                after.update(row.station_ids or ())
        return {
            station_id: _outcome(station_id, rows, at, station_id in before, station_id in after)
            for station_id, rows in reports.items()
        }


def _outcome(
    station_id: str,
    rows: Sequence[Any],
    at: datetime,
    alert_before: bool = False,
    alert_after: bool = False,
) -> StationOutcome:
    """Turn one station's reports and alerts into its outcome.

    Args:
        station_id: The station.
        rows: Its reports from the look-back to the end of the window.
        at: UTC time of the verdict.
        alert_before: Whether an alert naming it was active at the verdict.
        alert_after: Whether an alert naming it started within the window.

    Returns:
        The outcome.
    """
    dated = sorted(((_utc(row.reported_at), row) for row in rows), key=lambda pair: pair[0])
    before = [row for time, row in dated if time <= at]
    after = [row for time, row in dated if time > at]
    flags = sorted(
        {flag for row in after for flag in _flags(row)} | ({"alert"} if alert_after else set())
    )
    return StationOutcome(
        station_id=station_id,
        flagged_before=alert_before or (bool(before) and bool(_flags(before[-1]))),
        flagged_after=bool(flags),
        reported_after=bool(after),
        flags=tuple(flags),
    )


def _flags(row: Any) -> list[str]:
    """Name the out-of-service signals in one report.

    Args:
        row: A station_status_history row.

    Returns:
        The signals it carries.
    """
    names = []
    if row.is_installed is False:
        names.append("not_installed")
    if row.is_renting is False:
        names.append("not_renting")
    if row.is_returning is False:
        names.append("not_returning")
    return names


def _days(start: datetime, end: datetime) -> list[date]:
    """List the Montreal days that a UTC range touches.

    Args:
        start: UTC start.
        end: UTC end.

    Returns:
        The days in order.
    """
    first = start.astimezone(MONTREAL).date()
    last = end.astimezone(MONTREAL).date()
    return [first + timedelta(days=n) for n in range((last - first).days + 1)]


def _utc(value: datetime) -> datetime:
    """Mark a naive driver timestamp as UTC.

    Args:
        value: A timestamp as the driver returns it.

    Returns:
        The timestamp in UTC.
    """
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value
