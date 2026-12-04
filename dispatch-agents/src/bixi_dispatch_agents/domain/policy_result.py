"""How one dispatch policy did over a replayed window."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class PolicyResult:
    """Totals and per-minute counts of one policy's replay.

    Attributes:
        policy: Name of the policy.
        empty_minutes: Station-minutes with no bikes.
        full_minutes: Station-minutes with no docks.
        failed_rentals: Departures from a station with no bikes.
        failed_returns: Arrivals at a station with no docks.
        moves: Truck moves that landed.
        bikes_moved: Bikes those moves carried.
        dropped_moves: Moves the policy planned with no free truck in the zone.
        empty_series: Stations with no bikes at each minute.
        full_series: Stations with no docks at each minute.
        returned_bikes: Bikes that found no free dock on arrival and were taken back to the
            origin.
        stranded_bikes: Bikes with no free dock at either end, left on the truck.
        empty_drive_minutes: Minutes trucks drove empty to their next pickup.
        cancelled_returns: Returns dropped because the same trip's rental failed.
        redirected_returns: Failed returns docked at the nearest station with a free dock.
        lost_returns: Failed returns with no free dock at any station.
        traded_moves: Moves awarded by contract net that landed, counted in moves too.
        dropped_trades: Moves awarded by contract net with no free truck in the origin's
            zone, counted in dropped_moves too.
        stale_trades: Awarded moves the policy skipped because their call station was no
            longer short when the award came.
        chained_routes: Routes with more than one move, so more than two stops.
        zone_alerts: Zone anomalies, known events or demand surges, the model was asked about.
        truck_loans: Trucks lent between zones for an hour.
        decisions: Decisions with their reasons, by kind (review, trade, alert, loan), so
            a model's reasons can be quoted.
    """

    policy: str
    empty_minutes: int
    full_minutes: int
    failed_rentals: int
    failed_returns: int
    moves: int
    bikes_moved: int
    dropped_moves: int
    empty_series: tuple[int, ...]
    full_series: tuple[int, ...]
    returned_bikes: int = 0
    stranded_bikes: int = 0
    empty_drive_minutes: int = 0
    cancelled_returns: int = 0
    redirected_returns: int = 0
    lost_returns: int = 0
    traded_moves: int = 0
    dropped_trades: int = 0
    stale_trades: int = 0
    chained_routes: int = 0
    zone_alerts: int = 0
    truck_loans: int = 0
    decisions: Mapping[str, Sequence[Mapping[str, Any]]] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        """Convert the result to JSON-compatible values.

        Returns:
            The result.
        """
        return {
            "policy": self.policy,
            "empty_minutes": self.empty_minutes,
            "full_minutes": self.full_minutes,
            "failed_rentals": self.failed_rentals,
            "failed_returns": self.failed_returns,
            "moves": self.moves,
            "bikes_moved": self.bikes_moved,
            "dropped_moves": self.dropped_moves,
            "returned_bikes": self.returned_bikes,
            "stranded_bikes": self.stranded_bikes,
            "empty_drive_minutes": self.empty_drive_minutes,
            "cancelled_returns": self.cancelled_returns,
            "redirected_returns": self.redirected_returns,
            "lost_returns": self.lost_returns,
            "traded_moves": self.traded_moves,
            "dropped_trades": self.dropped_trades,
            "stale_trades": self.stale_trades,
            "chained_routes": self.chained_routes,
            "zone_alerts": self.zone_alerts,
            "truck_loans": self.truck_loans,
            "decisions": {kind: [dict(d) for d in items] for kind, items in self.decisions.items()},
            "empty_series": list(self.empty_series),
            "full_series": list(self.full_series),
        }
