"""Reading the board's rows from Cassandra, one station at a time."""

import time
from collections.abc import Callable
from datetime import datetime
from typing import Any

from bixi_common.adapters.logged_reader import LoggedReader
from bixi_common.domain.demand_forecast import DemandForecast
from bixi_common.domain.station import Station
from bixi_common.domain.station_status import StationStatus
from bixi_common.ports.request_log import RequestLog

from bixi_dispatch_board.domain.board_reading import BoardReading
from bixi_dispatch_board.ports.board_read_error import BoardReadError


class CassandraBoardSource:
    """Reads stations, then each station's latest state and forecast by its partition key."""

    def __init__(
        self,
        session: Any,
        request_log: RequestLog,
        concurrency: int,
        clock: Callable[[], float] = time.perf_counter,
    ) -> None:
        """Prepare the statements.

        Args:
            session: An open session, with one execution profile per consistency level.
            request_log: Receives one entry per read.
            concurrency: Reads allowed in flight.
            clock: Monotonic clock in seconds, used to measure latency.
        """
        self._reader = LoggedReader(session, request_log, concurrency, clock)
        self._known_stations: list[Station] = []
        self._stations = session.prepare("SELECT station_id, name, arrondissement FROM stations")
        self._latest = session.prepare(
            "SELECT bikes_available, docks_available, is_installed, is_renting, is_returning, "
            "reported_at FROM station_status_latest WHERE station_id = ?"
        )
        self._forecast = session.prepare(
            "SELECT predicted_departures, predicted_arrivals FROM station_demand_forecast "
            "WHERE station_id = ? AND forecast_hour = ?"
        )

    def read(self, consistency: str, forecast_hour: datetime) -> BoardReading:
        """Read every row the board needs at one consistency level.

        Args:
            consistency: Name of the execution profile, such as "QUORUM" or "ONE".
            forecast_hour: UTC start of the forecast hour to read.

        Returns:
            The rows read.

        Raises:
            BoardReadError: If any read failed.
        """
        scanned = self._reader.run(self._stations, None, "scan_stations", consistency)
        if scanned is not None:
            self._known_stations = [
                Station(r.station_id, r.name or r.station_id, r.arrondissement) for r in scanned
            ]
        elif not self._known_stations:
            raise BoardReadError("stations scan failed", requests=1, failed_requests=1)
        # Stations rarely change, so after a failed scan the last list still shows which
        # per-station reads fail at this level.
        stations = self._known_stations
        ids = [station.station_id for station in stations]
        latest = self._reader.run_each(
            self._latest, [(i,) for i in ids], "read_latest", consistency
        )
        forecast = self._reader.run_each(
            self._forecast, [(i, forecast_hour) for i in ids], "read_forecast", consistency
        )
        requests = 1 + len(latest) + len(forecast)
        failures = sum(1 for rows in latest + forecast if rows is None) + (scanned is None)
        if failures:
            raise BoardReadError(
                f"{failures} of {requests} reads failed",
                requests=requests,
                failed_requests=failures,
            )
        statuses = {
            station_id: StationStatus.from_row(rows[0])
            for station_id, rows in zip(ids, latest, strict=True)
            if rows
        }
        forecasts = {
            station_id: DemandForecast(
                departures=rows[0].predicted_departures or 0.0,
                arrivals=rows[0].predicted_arrivals or 0.0,
            )
            for station_id, rows in zip(ids, forecast, strict=True)
            if rows
        }
        return BoardReading(
            stations=tuple(stations), statuses=statuses, forecasts=forecasts, requests=requests
        )
