"""A contract-net call from one zone, with its bids and award."""

import uuid
from dataclasses import dataclass
from datetime import date, datetime

from bixi_dispatch_agents.domain.tender_bid import TenderBid


@dataclass(frozen=True)
class Tender:
    """A zone's call for another zone to send it bikes or take bikes away.

    Attributes:
        day: Montreal day the call is filed under.
        tender_id: ID of the call.
        posted_by: The zone that posted the call.
        kind: "bikes" if the station is short of bikes, "docks" if it is short of docks.
        station_id: The posting zone's station at risk.
        bikes: Bikes asked for, at most one truckload.
        posted_at: UTC time the call was posted.
        awarded_to: The winning zone, or None while the call is open.
        awarded_at: UTC time of the award, or None while the call is open.
        bids: Bids received so far.
        award_reason: Why the winner was chosen, or None while the call is open.
        award_model: Model that chose the winner, "rules" if the rule chose, or None while open.
    """

    day: date
    tender_id: uuid.UUID
    posted_by: str
    kind: str
    station_id: str
    bikes: int
    posted_at: datetime
    awarded_to: str | None = None
    awarded_at: datetime | None = None
    bids: tuple[TenderBid, ...] = ()
    award_reason: str | None = None
    award_model: str | None = None
