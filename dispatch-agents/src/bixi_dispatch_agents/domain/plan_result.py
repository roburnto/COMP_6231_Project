"""A zone's own moves and what they leave unsolved."""

from dataclasses import dataclass

from bixi_dispatch_agents.domain.planned_move import PlannedMove
from bixi_dispatch_agents.domain.station_balance import StationBalance


@dataclass(frozen=True)
class PlanResult:
    """The planner's answer for one zone.

    Attributes:
        moves: Moves inside the zone, largest first.
        at_risk: In-service stations projected to run out of bikes or docks within the hour.
        shortages: Stations at risk that the zone's own moves could not bring to target.
        spares: Stations not at risk that can still give bikes ("bikes") or take them
            ("docks") after the zone's own moves.
        spare_trips: Truck trips the zone had this cycle that its own moves did not use.
    """

    moves: tuple[PlannedMove, ...]
    at_risk: int
    shortages: tuple[StationBalance, ...] = ()
    spares: tuple[StationBalance, ...] = ()
    spare_trips: int = 0
