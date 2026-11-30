"""One Cassandra node as the driver sees it in the token ring."""

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class RingHost:
    """A Cassandra node, whether it is up, and how much of the data it holds.

    Attributes:
        address: The node's address.
        datacenter: Its data centre, if known.
        rack: Its rack, if known.
        up: Whether the driver sees it as up, or None if not known yet.
        tokens: Tokens it owns in the ring.
        ownership: Share of all rows it holds a replica of, from 0 to 1, like the effective
            ownership in nodetool status, or None before the ring is known.
    """

    address: str
    datacenter: str | None
    rack: str | None
    up: bool | None
    tokens: int
    ownership: float | None

    def to_dict(self) -> dict[str, Any]:
        """Convert the host to JSON-compatible values.

        Returns:
            The host, with ownership rounded to four decimals.
        """
        return {
            "address": self.address,
            "datacenter": self.datacenter,
            "rack": self.rack,
            "up": self.up,
            "tokens": self.tokens,
            "ownership": None if self.ownership is None else round(self.ownership, 4),
        }
