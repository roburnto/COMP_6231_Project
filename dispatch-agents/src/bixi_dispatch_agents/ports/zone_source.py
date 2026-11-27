"""Interface for reading stations and a zone's live state."""

from collections.abc import Sequence
from datetime import datetime
from typing import Protocol

from bixi_common.domain.station import Station

from bixi_dispatch_agents.domain.zone_reading import ZoneReading


class ZoneSource(Protocol):
    """Reads the stations table, then each zone station's latest state and forecast."""

    def stations(self, consistency: str) -> list[Station]:
        """Read every station with its arrondissement and coordinates.

        Args:
            consistency: "QUORUM" or "ONE".

        Returns:
            Every station.

        Raises:
            ZoneReadError: If the scan failed.
        """
        ...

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
        ...
