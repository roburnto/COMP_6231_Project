"""One zone's offer in answer to a contract-net call."""

from dataclasses import dataclass


@dataclass(frozen=True)
class TenderBid:
    """A zone's offer to fill a call from one of its stations.

    Attributes:
        bidder: The bidding zone.
        station_id: The bidding zone's station that gives bikes or takes them.
        bikes: Bikes offered, at most what the call asks for.
        cost: Distance between the two stations, in metres. The lowest cost wins.
        spare_trips: Truck trips the bidder had left when it bid, or None if not told.
        source_bikes: Bikes at the bidding station when it bid, or None if not told.
        source_docks: Free docks there when it bid, or None if not told.
        source_net: Its forecast arrivals minus departures this hour, or None if not told.
        reason: Why the bidder offers this much, for whoever awards the call, or None.
        offered_by: Label of the model that set the offer, "rules", or None if no limit was
            set.
    """

    bidder: str
    station_id: str
    bikes: int
    cost: float
    spare_trips: int | None = None
    source_bikes: int | None = None
    source_docks: int | None = None
    source_net: float | None = None
    reason: str | None = None
    offered_by: str | None = None
