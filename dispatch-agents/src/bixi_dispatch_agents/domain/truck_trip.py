"""A truck move on its way, in a replay."""

from dataclasses import dataclass

from bixi_dispatch_agents.domain.planned_move import PlannedMove


@dataclass
class TruckTrip:
    """A move on its way: when it loads and lands, and what it carries once loaded.

    Attributes:
        loads_at: Minute the truck loads at the origin.
        lands_at: Minute the truck unloads at the destination and is free again.
        zone: Zone whose truck carries it.
        move: The planned move.
        truck: Index of the truck within its zone.
        carried: Bikes on board, or None before loading.
        returning: Whether the truck is taking undelivered bikes back to their origin.
    """

    loads_at: int
    lands_at: int
    zone: str
    move: PlannedMove
    truck: int = 0
    carried: int | None = None
    returning: bool = False
