"""The stops one truck makes in one cycle."""

from dataclasses import dataclass

from bixi_dispatch_agents.domain.route_stop import RouteStop


@dataclass(frozen=True)
class TruckRoute:
    """An ordered list of stops for one of a zone's trucks.

    A single trip is a route of two stops, the pickup and the drop of one move.

    Attributes:
        truck: Index of the truck within its zone.
        stops: The stops in order. Each move's pickup comes before its drop.
        drive_minutes: Minutes driven empty from where the truck is to the first stop.
    """

    truck: int
    stops: tuple[RouteStop, ...]
    drive_minutes: int = 0
