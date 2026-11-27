"""The moves planned for one zone in one cycle."""

from dataclasses import dataclass
from datetime import datetime

from bixi_dispatch_agents.domain.planned_move import PlannedMove


@dataclass(frozen=True)
class ZonePlan:
    """A zone's truck moves and how the state behind them was read.

    Attributes:
        zone: Name of the zone.
        planned_at: UTC time of the plan.
        consistency: Level the zone's state was read at.
        stale: Whether the state may be out of date, because it was read at ONE.
        moves: The planned moves, empty when no station is at risk or none can be helped.
        at_risk: In-service stations projected to run out of bikes or docks within the hour.
    """

    zone: str
    planned_at: datetime
    consistency: str
    stale: bool
    moves: tuple[PlannedMove, ...]
    at_risk: int

    @property
    def bikes_moved(self) -> int:
        """Bikes moved by every move in the plan."""
        return sum(move.bikes for move in self.moves)
