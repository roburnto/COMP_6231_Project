"""Interface for storing stations."""

from collections.abc import Sequence
from typing import Protocol

from bixi_pipeline.domain.station import Station


class StationWriter(Protocol):
    """Stores reference stations."""

    def write(self, stations: Sequence[Station]) -> None:
        """Store stations, replacing any with the same ID.

        Args:
            stations: The stations to store.
        """
        ...
