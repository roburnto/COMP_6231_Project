"""Interface for reading what BIXI reported about stations after a verdict."""

from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import Protocol

from bixi_dispatch_agents.domain.station_outcome import StationOutcome


class OutcomeSource(Protocol):
    """Reads BIXI's own later signals for stations."""

    def station_ids(self) -> list[str]:
        """List every known station.

        Returns:
            Station IDs.
        """
        ...

    def outcomes(
        self, station_ids: Sequence[str], at: datetime, until: datetime
    ) -> Mapping[str, StationOutcome]:
        """Read each station's signals before a verdict and up to the end of the window.

        Args:
            station_ids: The stations.
            at: UTC time of the verdict.
            until: UTC end of the window.

        Returns:
            Each station's outcome, by ID.
        """
        ...
