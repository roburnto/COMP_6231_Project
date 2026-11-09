"""Interface for storing trip events."""

from collections.abc import Sequence
from typing import Protocol

from bixi_pipeline.domain.trip_event import TripEvent


class TripEventWriter(Protocol):
    """Stores individual trip events."""

    def write(self, events: Sequence[TripEvent]) -> None:
        """Store events, replacing any with the same key.

        Args:
            events: The events to store.
        """
        ...
