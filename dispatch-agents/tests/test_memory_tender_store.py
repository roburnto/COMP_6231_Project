"""Tests for MemoryTenderStore's expiry on a clock."""

import uuid
from datetime import UTC, date, datetime, timedelta

from bixi_dispatch_agents.adapters.memory_tender_store import MemoryTenderStore
from bixi_dispatch_agents.domain.replay_clock import ReplayClock
from bixi_dispatch_agents.domain.station_balance import BIKES
from bixi_dispatch_agents.domain.tender import Tender
from bixi_dispatch_agents.domain.tender_bid import TenderBid

START = datetime(2026, 8, 12, 10, tzinfo=UTC)
DAY = date(2026, 8, 12)


def _call() -> Tender:
    """Build a call for 5 bikes.

    Returns:
        The call.
    """
    return Tender(
        day=DAY,
        tender_id=uuid.uuid4(),
        posted_by="downtown",
        kind=BIKES,
        station_id="empty",
        bikes=5,
        posted_at=START,
    )


def test_calls_and_bids_expire_with_the_clock() -> None:
    """A call and its bids disappear once their TTL has passed on the clock."""
    clock = ReplayClock(START)
    store = MemoryTenderStore(clock)
    call = _call()
    store.post(call, ttl_seconds=600)
    store.bid(call, TenderBid("plateau", "rich", 5, 100.0), ttl_seconds=600)

    clock.now = START + timedelta(seconds=599)
    [live] = store.tenders(START)
    assert [bid.bidder for bid in live.bids] == ["plateau"]

    clock.now = START + timedelta(seconds=600)
    assert store.tenders(START) == []
    assert store.award(call, "plateau", clock.now, 600) is False


def test_without_a_clock_nothing_expires_and_awards_happen_once() -> None:
    """The store used by the contract-net tests keeps calls, and awards each only once."""
    store = MemoryTenderStore()
    call = _call()
    store.post(call, ttl_seconds=1)

    assert store.award(call, "plateau", START, 1) is True
    assert store.award(call, "east", START, 1) is False
    [awarded] = store.tenders(START)
    assert awarded.awarded_to == "plateau"
