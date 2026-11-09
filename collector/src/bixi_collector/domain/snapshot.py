"""A single response from a feed."""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Any


@dataclass(frozen=True)
class Snapshot:
    """One feed response, with the payload kept as received.

    Attributes:
        feed: Name of the feed that produced this snapshot.
        fetched_at: UTC time the response was received.
        payload: Complete, unmodified feed response.
    """

    feed: str
    fetched_at: datetime
    payload: Mapping[str, Any]

    @property
    def ttl(self) -> int | None:
        """Return the feed's refresh interval in seconds, if it is valid."""
        return self._integer_field("ttl")

    @property
    def last_updated(self) -> int | None:
        """Return the feed's own update time as a Unix timestamp, if it is valid."""
        return self._integer_field("last_updated")

    def _integer_field(self, field: str) -> int | None:
        """Read an integer from the top level of the payload.

        Args:
            field: Name of the payload field.

        Returns:
            The value, or None if it is missing or not an integer.
        """
        value = self.payload.get(field)
        # bool is a subclass of int, but is not a valid GBFS integer.
        if isinstance(value, int) and not isinstance(value, bool):
            return value
        return None
