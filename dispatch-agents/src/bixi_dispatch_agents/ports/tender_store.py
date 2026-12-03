"""Interface for the contract-net table that zones trade moves through."""

from datetime import datetime
from typing import Protocol

from bixi_dispatch_agents.domain.tender import Tender
from bixi_dispatch_agents.domain.tender_bid import TenderBid


class TenderStore(Protocol):
    """Holds calls, bids and awards, all at QUORUM, with a TTL so old tenders disappear."""

    def tenders(self, now: datetime) -> list[Tender] | None:
        """Read every live call, with its bids.

        Args:
            now: The current time.

        Returns:
            The calls, or None if the read failed.
        """
        ...

    def post(self, tender: Tender, ttl_seconds: int) -> bool:
        """Post a call.

        Args:
            tender: The call, with no bids and no award.
            ttl_seconds: Time after which the call disappears.

        Returns:
            Whether it was written.
        """
        ...

    def bid(self, tender: Tender, bid: TenderBid, ttl_seconds: int) -> bool:
        """Answer a call, overwriting the bidder's earlier bid on it.

        Args:
            tender: The call.
            bid: The bid.
            ttl_seconds: Time after which the bid disappears.

        Returns:
            Whether it was written.
        """
        ...

    def award(
        self,
        tender: Tender,
        bidder: str,
        awarded_at: datetime,
        ttl_seconds: int,
        reason: str | None = None,
        model: str | None = None,
    ) -> bool | None:
        """Award a call to one bidder, only if it is still open.

        Args:
            tender: The call.
            bidder: The winning zone.
            awarded_at: UTC time of the award.
            ttl_seconds: Time after which the award disappears.
            reason: Why the bidder won.
            model: The model that chose the bidder, or "rules" if the rule chose.

        Returns:
            Whether this award was the one applied, or None if the request failed.
        """
        ...
