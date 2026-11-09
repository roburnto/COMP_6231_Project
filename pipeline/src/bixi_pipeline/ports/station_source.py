"""Interface for reading reference stations."""

from typing import Protocol

from bixi_pipeline.domain.station import Station


class StationSource(Protocol):
    """Provides the current list of stations."""

    def load(self) -> list[Station]:
        """Read the stations.

        Returns:
            The current stations.
        """
        ...
