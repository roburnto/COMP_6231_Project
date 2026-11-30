"""The nodes holding one partition."""

from dataclasses import dataclass
from datetime import date
from typing import Any


@dataclass(frozen=True)
class ReplicaSet:
    """Where one station-day partition is stored, like nodetool getendpoints.

    Attributes:
        station_id: The station.
        day: The local day.
        token: The partition key's Murmur3 token.
        replicas: Addresses of the nodes holding a copy, in ring order.
    """

    station_id: str
    day: date
    token: int
    replicas: tuple[str, ...]

    def to_dict(self) -> dict[str, Any]:
        """Convert the replica set to JSON-compatible values.

        Returns:
            The replica set, with the day in ISO 8601 format and the token as a string,
            since it does not fit in a JavaScript number.
        """
        return {
            "station_id": self.station_id,
            "day": self.day.isoformat(),
            "token": str(self.token),
            "replicas": list(self.replicas),
        }
