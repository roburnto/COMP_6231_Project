"""Reading metro stations from a transit agency's GTFS feed, such as the STM's."""

import csv
import io
import zipfile
from collections.abc import Iterator
from pathlib import Path

from bixi_common.domain.station import Station

SUBWAY = "1"


class GtfsMetroReader:
    """Finds the stations that subway trips stop at, from the standard GTFS files.

    Routes of type 1 are subways. Their trips' stops are often platforms, so each is
    replaced by its parent station when it has one, which gives one point per station.
    """

    def read(self, path: Path) -> tuple[Station, ...]:
        """Read the metro stations from a GTFS zip.

        Args:
            path: The GTFS zip, as the agency publishes it.

        Returns:
            Each metro station once, with its name and coordinates, sorted by ID.

        Raises:
            ValueError: If the feed has no subway route.
        """
        with zipfile.ZipFile(path) as feed:
            routes = {
                row["route_id"]
                for row in self._rows(feed, "routes.txt")
                if row.get("route_type", "").strip() == SUBWAY
            }
            if not routes:
                raise ValueError(f"{path} has no subway route (route_type 1)")
            trips = {
                row["trip_id"] for row in self._rows(feed, "trips.txt") if row["route_id"] in routes
            }
            stops = {
                row["stop_id"]
                for row in self._rows(feed, "stop_times.txt")
                if row["trip_id"] in trips
            }
            details = {row["stop_id"]: row for row in self._rows(feed, "stops.txt")}
        stations: dict[str, Station] = {}
        for stop_id in stops:
            row = details.get(stop_id)
            if row is None:
                continue
            parent = row.get("parent_station", "").strip()
            if parent and parent in details:
                row = details[parent]
            stations[row["stop_id"]] = Station(
                station_id=row["stop_id"],
                name=row.get("stop_name", row["stop_id"]),
                arrondissement=None,
                latitude=float(row["stop_lat"]),
                longitude=float(row["stop_lon"]),
            )
        return tuple(stations[key] for key in sorted(stations))

    @staticmethod
    def _rows(feed: zipfile.ZipFile, name: str) -> Iterator[dict[str, str]]:
        """Stream one GTFS file's rows.

        Args:
            feed: The open zip.
            name: The file inside it.

        Yields:
            Each row by column name.
        """
        with feed.open(name) as raw:
            yield from csv.DictReader(io.TextIOWrapper(raw, encoding="utf-8-sig"))
