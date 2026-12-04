"""A truck route on its way, in a replay."""

from dataclasses import dataclass

from bixi_dispatch_agents.domain.route_stop import RouteStop


@dataclass
class TruckRun:
    """A route being driven: the next stop, when it happens, and what is on board.

    Attributes:
        zone: Zone whose truck drives it.
        truck: Index of the truck within its zone.
        stops: The route's stops in order.
        next_stop: Index of the next stop, or len(stops) once every stop is done.
        next_at: Minute of the next stop's loading or unloading.
        onboard: Bikes on the truck.
        last_pickup: Station of the latest pickup done, where undelivered bikes go back.
        returning: Whether the truck is taking undelivered bikes back.
    """

    zone: str
    truck: int
    stops: tuple[RouteStop, ...]
    next_stop: int
    next_at: int
    onboard: int = 0
    last_pickup: str | None = None
    returning: bool = False

    @property
    def done(self) -> bool:
        """Whether every stop is done."""
        return self.next_stop >= len(self.stops)
