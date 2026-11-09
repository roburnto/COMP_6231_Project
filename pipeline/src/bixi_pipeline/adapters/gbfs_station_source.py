"""Reading stations from recorded GBFS snapshots."""

import gzip
import json
import logging
from pathlib import Path

from bixi_pipeline.domain.station import Station

logger = logging.getLogger(__name__)


class GbfsStationSource:
    """Reads the newest recorded station_information snapshot."""

    def __init__(self, root: Path) -> None:
        """Initialize the source.

        Args:
            root: Directory holding one subdirectory per GBFS feed.
        """
        self._root = root

    def load(self) -> list[Station]:
        """Read the stations from the newest readable snapshot.

        Returns:
            The current stations.

        Raises:
            FileNotFoundError: If no readable snapshot exists.
        """
        pattern = "date=*/hour=*.jsonl.gz"
        paths = sorted((self._root / "station_information").glob(pattern), reverse=True)
        for path in paths:
            stations = self._read(path)
            if stations:
                return stations
        raise FileNotFoundError(f"no station_information snapshot under {self._root}")

    @staticmethod
    def _read(path: Path) -> list[Station]:
        """Read the last snapshot in a file.

        Args:
            path: The hourly snapshot file.

        Returns:
            The stations, or an empty list if the file is unreadable.
        """
        last_line = ""
        try:
            with gzip.open(path, "rt", encoding="utf-8") as handle:
                for line in handle:
                    last_line = line
            records = json.loads(last_line)["payload"]["data"]["stations"]
        except (OSError, EOFError, ValueError, KeyError) as error:
            logger.warning("Could not read %s: %s", path, error)
            return []
        return [
            Station(
                station_id=str(record["station_id"]),
                name=record["name"],
                latitude=float(record["lat"]),
                longitude=float(record["lon"]),
                capacity=record.get("capacity"),
            )
            for record in records
        ]
