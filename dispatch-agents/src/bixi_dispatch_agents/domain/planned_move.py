"""One truck move between two stations."""

import uuid
from dataclasses import dataclass


@dataclass(frozen=True)
class PlannedMove:
    """Bikes a truck should carry from one station to another.

    Attributes:
        from_station_id: Station the bikes are taken from.
        to_station_id: Station the bikes are left at.
        bikes: Bikes moved, at most one truck's capacity.
        distance_m: Straight-line distance between the stations, in metres.
        reason: Why the move is needed, naming the station at risk.
        move_id: A fixed ID, so writing the move again overwrites one row, or None for a
            new ID on each write.
    """

    from_station_id: str
    to_station_id: str
    bikes: int
    distance_m: int
    reason: str
    move_id: uuid.UUID | None = None
