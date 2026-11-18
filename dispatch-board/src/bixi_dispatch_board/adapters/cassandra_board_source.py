"""Reading the board's rows from Cassandra, one station at a time."""

import logging
import threading
import time
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from typing import Any

from bixi_dispatch_board.domain.board_reading import BoardReading
from bixi_dispatch_board.domain.demand_forecast import DemandForecast
from bixi_dispatch_board.domain.request_record import RequestRecord
from bixi_dispatch_board.domain.station import Station
from bixi_dispatch_board.domain.station_status import StationStatus
from bixi_dispatch_board.ports.board_read_error import BoardReadError
from bixi_dispatch_board.ports.request_log import RequestLog

logger = logging.getLogger(__name__)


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
        self._session = session
        self._log = request_log
        self._concurrency = concurrency
        self._clock = clock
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
        scanned = self._scan_stations(consistency)
        if scanned is not None:
            self._known_stations = scanned
        elif not self._known_stations:
            raise BoardReadError("stations scan failed", requests=1, failed_requests=1)
        # Stations rarely change, so after a failed scan the last list still shows which
        # per-station reads fail at this level.
        stations = self._known_stations
        ids = [station.station_id for station in stations]
        latest = self._read_each(self._latest, [(i,) for i in ids], "read_latest", consistency)
        forecast = self._read_each(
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
            station_id: self._status(rows[0])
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

    def _scan_stations(self, consistency: str) -> list[Station] | None:
        """Read the whole stations table, which holds about 1,100 rows.

        Args:
            consistency: Name of the execution profile.

        Returns:
            Every station, or None if the scan failed.
        """
        sent_at = datetime.now(UTC)
        started = self._clock()
        error: BaseException | None = None
        stations: list[Station] = []
        try:
            result = self._session.execute(self._stations, execution_profile=consistency)
            stations = [
                Station(r.station_id, r.name or r.station_id, r.arrondissement) for r in result
            ]
        # Any driver error, such as Unavailable or NoHostAvailable, fails this level's refresh.
        except Exception as caught:
            error = caught
        self._record(sent_at, started, "scan_stations", consistency, error)
        if error is not None:
            logger.warning("Stations scan at %s failed: %s", consistency, type(error).__name__)
            return None
        return stations

    def _read_each(
        self,
        statement: Any,
        parameters: Sequence[tuple[Any, ...]],
        operation: str,
        consistency: str,
    ) -> list[list[Any] | None]:
        """Send one read per parameter set, with a bounded number in flight.

        Args:
            statement: The prepared statement.
            parameters: Values for each read.
            operation: Short name for the request log.
            consistency: Name of the execution profile.

        Returns:
            Each read's rows in the same order, or None where the read failed.
        """
        results: list[list[Any] | None] = [None] * len(parameters)
        slots = threading.Semaphore(self._concurrency)
        for index, values in enumerate(parameters):
            slots.acquire()
            finish = self._finisher(results, index, operation, consistency, slots)
            try:
                future = self._session.execute_async(
                    statement, values, execution_profile=consistency
                )
            # A read that cannot be sent is a failed read, not a crash.
            except Exception as error:
                finish(None, error)
                continue
            future.add_callbacks(
                callback=lambda rows, done=finish: done(rows, None),
                errback=lambda error, done=finish: done(None, error),
            )
        # Holding every slot means no read is still in flight.
        for _ in range(self._concurrency):
            slots.acquire()
        for _ in range(self._concurrency):
            slots.release()
        return results

    def _finisher(
        self,
        results: list[list[Any] | None],
        index: int,
        operation: str,
        consistency: str,
        slots: threading.Semaphore,
    ) -> Callable[[Any, BaseException | None], None]:
        """Build the function that stores a read's rows, logs it and frees its slot.

        Args:
            results: Rows of the current batch, filled in by position.
            index: Position of this read.
            operation: Short name for the request log.
            consistency: Name of the execution profile.
            slots: Semaphore limiting reads in flight.

        Returns:
            A function taking the read's rows and its error, or None on success.
        """
        sent_at = datetime.now(UTC)
        started = self._clock()

        def finish(rows: Any, error: BaseException | None) -> None:
            """Record the outcome of one read.

            Args:
                rows: The first page of rows, if the read succeeded.
                error: The error the read failed with, or None on success.
            """
            try:
                if error is None:
                    results[index] = list(rows or [])
                self._record(sent_at, started, operation, consistency, error)
            # This runs on driver threads, so a logging fault is logged, never raised.
            except Exception:
                logger.exception("Could not record the outcome of a %s read", operation)
            finally:
                slots.release()

        return finish

    def _record(
        self,
        sent_at: datetime,
        started: float,
        operation: str,
        consistency: str,
        error: BaseException | None,
    ) -> None:
        """Append one read to the request log.

        Args:
            sent_at: UTC time the read was sent.
            started: Clock reading when the read was sent.
            operation: Short name of the read.
            consistency: Level the read used.
            error: The error the read failed with, or None on success.
        """
        self._log.record(
            RequestRecord(
                time=sent_at,
                operation=operation,
                consistency=consistency,
                success=error is None,
                latency_ms=(self._clock() - started) * 1000,
                error=None if error is None else type(error).__name__,
            )
        )

    @staticmethod
    def _status(row: Any) -> StationStatus:
        """Convert a station_status_latest row.

        Args:
            row: The row, with naive UTC timestamps as the driver returns them.

        Returns:
            The station's state. A flag the feed left out counts as in service.
        """
        reported_at = row.reported_at
        if reported_at is not None and reported_at.tzinfo is None:
            reported_at = reported_at.replace(tzinfo=UTC)
        return StationStatus(
            bikes_available=row.bikes_available or 0,
            docks_available=row.docks_available or 0,
            is_installed=row.is_installed is not False,
            is_renting=row.is_renting is not False,
            is_returning=row.is_returning is not False,
            reported_at=reported_at,
        )
