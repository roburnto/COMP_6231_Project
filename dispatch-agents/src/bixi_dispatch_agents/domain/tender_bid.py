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
    """

    bidder: str
    station_id: str
    bikes: int
    cost: float
