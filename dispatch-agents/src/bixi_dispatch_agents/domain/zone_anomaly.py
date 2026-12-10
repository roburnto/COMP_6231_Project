"""Something unusual happening in a zone: a known event or demand far off the forecast."""

from dataclasses import dataclass

EVENT = "event"
SURGE = "surge"


@dataclass(frozen=True)
class ZoneAnomaly:
    """Why a zone may need its trucks to act earlier than usual.

    Attributes:
        zone: The zone.
        kind: "event" for a known event nearby, or "surge" for stations far off the forecast.
        detail: What was seen, in one sentence the model and a dispatcher read.
    """

    zone: str
    kind: str
    detail: str
