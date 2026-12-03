"""Reading a replay's stations, starting counts, trips and forecasts from Cassandra."""

from collections import Counter
from collections.abc import Sequence
from datetime import UTC, date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from bixi_common.adapters.logged_reader import LoggedReader
from bixi_common.domain.demand_forecast import DemandForecast
from bixi_common.domain.station import Station

from bixi_dispatch_agents.domain.replay_input import ReplayInput
from bixi_dispatch_agents.domain.station_event import ARRIVAL, DEPARTURE, StationEvent
from bixi_dispatch_agents.ports.replay_read_error import ReplayReadError

MONTREAL = ZoneInfo("America/Montreal")
LEVEL = "QUORUM"


class CassandraReplaySource:
    """Reads everything a replay needs, every station by key, at QUORUM.

    A station starts from its last report at or before the snapshot time in
    station_status_history. A station with no such report, or one reporting no bikes or docks,
    starts at half of the bikes plus docks of its latest state. A station with neither is not
    simulated, and its trips are counted as skipped.
    """

    def __init__(self, session: Any, reader: LoggedReader) -> None:
        """Prepare the statements.

        Args:
            session: An open session, with one execution profile per consistency level.
            reader: Sends and logs each read.
        """
        self._reader = reader
        self._stations = session.prepare(
            "SELECT station_id, name, arrondissement, latitude, longitude FROM stations"
        )
        self._snapshot = session.prepare(
            "SELECT bikes_available, docks_available FROM station_status_history "
            "WHERE station_id = ? AND day = ? AND reported_at <= ? LIMIT 1"
        )
        self._latest = session.prepare(
            "SELECT bikes_available, docks_available FROM station_status_latest "
            "WHERE station_id = ?"
        )
        self._trips = session.prepare(
            "SELECT event_time, direction, trip_id FROM station_trips_by_day "
            "WHERE station_id = ? AND day = ? AND event_time >= ? AND event_time < ?"
        )
        self._forecast = session.prepare(
            "SELECT predicted_departures, predicted_arrivals FROM station_demand_forecast "
            "WHERE station_id = ? AND forecast_hour = ?"
        )
        self._average = session.prepare(
            "SELECT avg_departures, avg_arrivals FROM station_hourly_demand "
            "WHERE station_id = ? AND weekday = ? AND hour = ?"
        )

    def read(self, start_at: datetime, end_at: datetime, state_at: datetime) -> ReplayInput:
        """Read one window's inputs.

        Args:
            start_at: UTC start of the window.
            end_at: UTC end of the window.
            state_at: UTC time of the snapshot the stations start from.

        Returns:
            The inputs.

        Raises:
            ReplayReadError: If any read failed.
        """
        rows = self._run(self._stations, None)
        stations = [
            Station(r.station_id, r.name or r.station_id, r.arrondissement, r.latitude, r.longitude)
            for r in rows
        ]
        start, from_snapshot = self._start(stations, state_at)
        simulated = tuple(s for s in stations if s.station_id in start)
        events, skipped = self._events(stations, start, start_at, end_at)
        forecasts, sources = self._forecasts(simulated, start_at, end_at)
        return ReplayInput(
            start_at=start_at,
            minutes=int((end_at - start_at).total_seconds() // 60),
            stations=simulated,
            start=start,
            from_snapshot=frozenset(from_snapshot),
            events=events,
            skipped_events=skipped,
            forecasts=forecasts,
            forecast_sources=sources,
        )

    def _start(
        self, stations: Sequence[Station], state_at: datetime
    ) -> tuple[dict[str, tuple[int, int]], set[str]]:
        """Find each station's starting bikes and docks.

        Args:
            stations: Every station.
            state_at: UTC time of the snapshot.

        Returns:
            Bikes and docks by station ID, and the stations taken from the snapshot.
        """
        day = state_at.astimezone(MONTREAL).date()
        ids = [s.station_id for s in stations]
        snapshots = self._run_each(self._snapshot, [(i, day, state_at) for i in ids])
        # History is filed by each station's own report time, so a station that last reported
        # the evening before is found in the previous day's partition.
        earlier = [i for i, rows in zip(ids, snapshots, strict=True) if not rows]
        previous = self._run_each(
            self._snapshot, [(i, day - timedelta(days=1), state_at) for i in earlier]
        )
        found = dict(zip(earlier, previous, strict=True))
        snapshots = [rows or found.get(i, []) for i, rows in zip(ids, snapshots, strict=True)]
        latest = self._run_each(self._latest, [(i,) for i in ids])
        start: dict[str, tuple[int, int]] = {}
        from_snapshot: set[str] = set()
        for station_id, snapshot, now in zip(ids, snapshots, latest, strict=True):
            if snapshot and snapshot[0].bikes_available + snapshot[0].docks_available > 0:
                start[station_id] = (snapshot[0].bikes_available, snapshot[0].docks_available)
                from_snapshot.add(station_id)
            elif now and now[0].bikes_available + now[0].docks_available > 0:
                total = now[0].bikes_available + now[0].docks_available
                start[station_id] = (total // 2, total - total // 2)
        return start, from_snapshot

    def _events(
        self,
        stations: Sequence[Station],
        start: dict[str, tuple[int, int]],
        start_at: datetime,
        end_at: datetime,
    ) -> tuple[tuple[StationEvent, ...], int]:
        """Read the trip starts and ends in the window.

        Args:
            stations: Every station.
            start: Starting counts of the simulated stations.
            start_at: UTC start of the window.
            end_at: UTC end of the window.

        Returns:
            Events at simulated stations in time order, and the number at other stations.
        """
        days = self._days(start_at, end_at)
        keys = [(s.station_id, day) for s in stations for day in days]
        results = self._run_each(self._trips, [(i, d, start_at, end_at) for i, d in keys])
        events: list[StationEvent] = []
        skipped = 0
        # Trips that start at a station with no start state, whose bike is never simulated.
        unsimulated: set[str] = set()
        for (station_id, _), rows in zip(keys, results, strict=True):
            for row in rows or ():
                trip_id = None if row.trip_id is None else str(row.trip_id)
                if station_id not in start:
                    skipped += 1
                    if row.direction == DEPARTURE and trip_id is not None:
                        unsimulated.add(trip_id)
                    continue
                at = row.event_time.replace(tzinfo=UTC)
                minute = int((at - start_at).total_seconds() // 60)
                events.append(StationEvent(minute, station_id, row.direction, trip_id))
        # Their returns are skipped too, so no bike appears that never left a station.
        kept = [e for e in events if e.direction != ARRIVAL or e.trip_id not in unsimulated]
        skipped += len(events) - len(kept)
        kept.sort(key=lambda e: (e.minute, e.station_id, e.direction))
        return tuple(kept), skipped

    def _forecasts(
        self, stations: Sequence[Station], start_at: datetime, end_at: datetime
    ) -> tuple[dict[datetime, dict[str, DemandForecast]], Counter[str]]:
        """Read each station's forecast for every hour of the window.

        Args:
            stations: The simulated stations.
            start_at: UTC start of the window.
            end_at: UTC end of the window.

        Returns:
            Forecasts by UTC hour and station ID, and the count of station-hours taken from
            the model and from the weekday-and-hour averages.
        """
        hours: list[datetime] = []
        hour = start_at.replace(minute=0, second=0, microsecond=0)
        while hour < end_at:
            hours.append(hour)
            hour += timedelta(hours=1)
        keys = [(s.station_id, h) for h in hours for s in stations]
        model = self._run_each(self._forecast, keys)
        local = [h.astimezone(MONTREAL) for _, h in keys]
        averages = self._run_each(
            self._average,
            [(i, at.weekday(), at.hour) for (i, _), at in zip(keys, local, strict=True)],
        )
        forecasts: dict[datetime, dict[str, DemandForecast]] = {h: {} for h in hours}
        sources = Counter[str]()
        for (station_id, at), predicted, average in zip(keys, model, averages, strict=True):
            if predicted:
                row = predicted[0]
                forecast = DemandForecast(row.predicted_departures, row.predicted_arrivals)
                sources["model"] += 1
            elif average:
                row = average[0]
                forecast = DemandForecast(row.avg_departures, row.avg_arrivals)
                sources["average"] += 1
            else:
                continue
            forecasts[at][station_id] = forecast
        return forecasts, sources

    @staticmethod
    def _days(start_at: datetime, end_at: datetime) -> list[date]:
        """List the Montreal days the window touches.

        Args:
            start_at: UTC start of the window.
            end_at: UTC end of the window.

        Returns:
            Each local day from the start to the end.
        """
        first = start_at.astimezone(MONTREAL).date()
        last = (end_at - timedelta(microseconds=1)).astimezone(MONTREAL).date()
        return [first + timedelta(days=n) for n in range((last - first).days + 1)]

    def _run(self, statement: Any, values: Any) -> list[Any]:
        """Send one read.

        Args:
            statement: The prepared statement.
            values: Its values.

        Returns:
            The rows.

        Raises:
            ReplayReadError: If the read failed.
        """
        rows = self._reader.run(statement, values, "replay_scan", LEVEL)
        if rows is None:
            raise ReplayReadError("the stations scan failed")
        return rows

    def _run_each(self, statement: Any, parameters: Sequence[tuple[Any, ...]]) -> list[Any]:
        """Send one read per parameter set.

        Args:
            statement: The prepared statement.
            parameters: Values for each read.

        Returns:
            Rows for each read.

        Raises:
            ReplayReadError: If any read failed.
        """
        results = self._reader.run_each(statement, parameters, "replay_read", LEVEL)
        failed = sum(1 for rows in results if rows is None)
        if failed:
            raise ReplayReadError(f"{failed} of {len(results)} reads failed")
        return results
