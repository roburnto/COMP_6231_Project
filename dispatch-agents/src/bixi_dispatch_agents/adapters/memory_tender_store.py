"""Tender table kept in memory, for replays and tests."""

import dataclasses
import uuid
from collections.abc import Callable
from datetime import datetime, timedelta

from bixi_dispatch_agents.domain.tender import Tender
from bixi_dispatch_agents.domain.tender_bid import TenderBid


class MemoryTenderStore:
    """Keeps calls and bids in memory, awarding each call at most once.

    With a clock, calls and bids expire after their TTL, as in Cassandra, so a station can be
    called for again. Without one, nothing expires.

    Attributes:
        calls: Calls by ID.
        bids: Bids by call ID and bidder.
        failing: Whether every request fails.
    """

    def __init__(self, clock: Callable[[], datetime] | None = None) -> None:
        """Initialize an empty table.

        Args:
            clock: Current time for expiry, such as a replay's simulated time, or None.
        """
        self.calls: dict[uuid.UUID, Tender] = {}
        self.bids: dict[uuid.UUID, dict[str, TenderBid]] = {}
        self.failing = False
        self._clock = clock
        self._expires: dict[uuid.UUID, datetime] = {}

    def tenders(self, now: datetime) -> list[Tender] | None:
        """Return the live calls with their bids.

        Args:
            now: The current time. Expiry follows the store's own clock, if it has one.

        Returns:
            The calls, or None if failing.
        """
        if self.failing:
            return None
        if self._clock is not None:
            now = self._clock()
            for tender_id in [t for t, at in self._expires.items() if at <= now]:
                self.calls.pop(tender_id, None)
                self.bids.pop(tender_id, None)
                del self._expires[tender_id]
        return [
            dataclasses.replace(t, bids=tuple(self.bids.get(t.tender_id, {}).values()))
            for t in self.calls.values()
        ]

    def post(self, tender: Tender, ttl_seconds: int) -> bool:
        """Store a call.

        Args:
            tender: The call.
            ttl_seconds: Lifetime of the call, used only with a clock.

        Returns:
            True.
        """
        self.calls[tender.tender_id] = tender
        if self._clock is not None:
            self._expires[tender.tender_id] = self._clock() + timedelta(seconds=ttl_seconds)
        return True

    def bid(self, tender: Tender, bid: TenderBid, ttl_seconds: int) -> bool:
        """Store a bid.

        Args:
            tender: The call.
            bid: The bid.
            ttl_seconds: Ignored, since a bid lives as long as its call here.

        Returns:
            True.
        """
        self.bids.setdefault(tender.tender_id, {})[bid.bidder] = bid
        return True

    def award(
        self,
        tender: Tender,
        bidder: str,
        awarded_at: datetime,
        ttl_seconds: int,
        reason: str | None = None,
        model: str | None = None,
    ) -> bool | None:
        """Award a call if it is still open.

        Args:
            tender: The call.
            bidder: The winner.
            awarded_at: Time of the award.
            ttl_seconds: Ignored.
            reason: Why the bidder won.
            model: The model that chose the bidder, or "rules" if the rule chose.

        Returns:
            Whether this award applied.
        """
        call = self.calls.get(tender.tender_id)
        if call is None or call.awarded_to is not None:
            return False
        self.calls[tender.tender_id] = dataclasses.replace(
            call, awarded_to=bidder, awarded_at=awarded_at, award_reason=reason, award_model=model
        )
        return True
