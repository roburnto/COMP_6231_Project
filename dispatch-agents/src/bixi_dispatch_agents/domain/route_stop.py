"""One stop of a truck's route."""

from dataclasses import dataclass

from bixi_dispatch_agents.domain.planned_move import PlannedMove


@dataclass(frozen=True)
class RouteStop:
    """A station where a truck loads or unloads the bikes of one move.

    Attributes:
        move: The move the bikes belong to.
        pickup: True to load at the move's origin, False to unload at its destination.
    """

    move: PlannedMove
    pickup: bool

    @property
    def station_id(self) -> str:
        """The station the truck stops at."""
        return self.move.from_station_id if self.pickup else self.move.to_station_id

    @property
    def change(self) -> int:
        """Planned bikes on board after the stop minus before it."""
        return self.move.bikes if self.pickup else -self.move.bikes
