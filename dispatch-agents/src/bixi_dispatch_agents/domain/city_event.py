"""A known event in the city that changes bike demand around it."""

from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True)
class CityEvent:
    """One occurrence of an event, such as one fireworks night.

    Attributes:
        name: What the event is.
        starts_at: UTC start.
        ends_at: UTC end.
        latitude: Centre of the area it affects.
        longitude: Centre of the area it affects.
        radius_m: Distance from the centre within which stations are affected, in metres.
    """

    name: str
    starts_at: datetime
    ends_at: datetime
    latitude: float
    longitude: float
    radius_m: int
