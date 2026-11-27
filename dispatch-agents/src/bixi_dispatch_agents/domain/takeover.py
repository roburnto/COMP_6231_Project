"""A zone claimed after another agent's lease on it expired."""

from dataclasses import dataclass
from datetime import datetime
from typing import Any


@dataclass(frozen=True)
class Takeover:
    """How long a zone went without a holder before this agent claimed it.

    Attributes:
        zone: Name of the zone.
        previous_holder: Agent that held the zone before.
        claimed_at: UTC time this agent claimed it.
        seconds: Time from the previous holder's last renewal to the claim.
    """

    zone: str
    previous_holder: str
    claimed_at: datetime
    seconds: float

    def to_dict(self) -> dict[str, Any]:
        """Convert the takeover to JSON-compatible values.

        Returns:
            The takeover, with the time in ISO 8601 format.
        """
        return {
            "zone": self.zone,
            "previous_holder": self.previous_holder,
            "claimed_at": self.claimed_at.isoformat(),
            "seconds": round(self.seconds, 3),
        }
