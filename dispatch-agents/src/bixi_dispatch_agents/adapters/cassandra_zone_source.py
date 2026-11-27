"""Reading stations and each zone station's state from Cassandra."""

from collections.abc import Sequence
from datetime import datetime
from typing import Any

from bixi_common.adapters.logged_reader import LoggedReader
from bixi_common.domain.demand_forecast import DemandForecast
from bixi_common.domain.station import Station
from bixi_common.domain.station_status import StationStatus

from bixi_dispatch_agents.domain.zone_reading import ZoneReading
from bixi_dispatch_agents.ports.zone_read_error import ZoneReadError


class CassandraZoneSource:
    """Scans the stations table, then reads each station's latest state and forecast by key."""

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
        self._latest = session.prepare(
            "SELECT bikes_available, docks_available, is_installed, is_renting, is_returning, "
            "reported_at FROM station_status_latest WHERE station_id = ?"
        )
        self._forecast = session.prepare(
            "SELECT predicted_departures, predicted_arrivals FROM station_demand_forecast "
            "WHERE station_id = ? AND forecast_hour = ?"
        )

    def stations(self, consistency: str) -> list[Station]:
        """Read every station with its arrondissement and coordinates.

        Args:
            consistency: "QUORUM" or "ONE".

        Returns:
            Every station.

        Raises:
            ZoneReadError: If the scan failed.
        """
        rows = self._reader.run(self._stations, None, "scan_stations", consistency)
        if rows is None:
            raise ZoneReadError("stations scan failed", requests=1, failed_requests=1)
        return [
            Station(r.station_id, r.name or r.station_id, r.arrondissement, r.latitude, r.longitude)
            for r in rows
        ]

    def read(
        self, stations: Sequence[Station], consistency: str, forecast_hour: datetime
    ) -> ZoneReading:
        """Read the latest state and the hour's forecast of each station.

        Args:
            stations: The zone's stations.
            consistency: "QUORUM" or "ONE".
            forecast_hour: UTC start of the forecast hour to read.

        Returns:
            The rows read.

        Raises:
            ZoneReadError: If any read failed.
        """
        ids = [station.station_id for station in stations]
        latest = self._reader.run_each(
            self._latest, [(i,) for i in ids], "read_latest", consistency
        )
        forecast = self._reader.run_each(
            self._forecast, [(i, forecast_hour) for i in ids], "read_forecast", consistency
        )
        requests = len(latest) + len(forecast)
        failures = sum(1 for rows in latest + forecast if rows is None)
        if failures:
            raise ZoneReadError(
                f"{failures} of {requests} reads failed",
                requests=requests,
                failed_requests=failures,
            )
        return ZoneReading(
            statuses={
                station_id: StationStatus.from_row(rows[0])
                for station_id, rows in zip(ids, latest, strict=True)
                if rows
            },
            forecasts={
                station_id: DemandForecast(
                    departures=rows[0].predicted_departures or 0.0,
                    arrivals=rows[0].predicted_arrivals or 0.0,
                )
                for station_id, rows in zip(ids, forecast, strict=True)
                if rows
            },
            requests=requests,
        )
