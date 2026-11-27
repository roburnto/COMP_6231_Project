"""Tests for ContractNet, with two agents trading through an in-memory tender table."""

import dataclasses
import uuid
from datetime import UTC, date, datetime, timedelta

from bixi_common.domain.station import Station

from bixi_dispatch_agents.domain.agent_run_report import AgentRunReport
from bixi_dispatch_agents.domain.plan_result import PlanResult
from bixi_dispatch_agents.domain.station_balance import BIKES, DOCKS, StationBalance
from bixi_dispatch_agents.domain.tender import Tender
from bixi_dispatch_agents.domain.tender_bid import TenderBid
from bixi_dispatch_agents.services.contract_net import ContractNet

NOW = datetime(2026, 11, 13, 20, 41, 0, tzinfo=UTC)
STATIONS = {
    "empty": Station("empty", "Empty", "Ville-Marie", 45.500, -73.57),
    "near": Station("near", "Near", "Le Plateau-Mont-Royal", 45.502, -73.57),
    "far": Station("far", "Far", "Le Plateau-Mont-Royal", 45.510, -73.57),
    "away": Station("away", "Away", "Le Plateau-Mont-Royal", 45.600, -73.57),
}
SHORT = PlanResult((), 1, shortages=(StationBalance("empty", BIKES, 10),))
SPARE = PlanResult(
    (),
    0,
    spares=(
        StationBalance("far", BIKES, 9),
        StationBalance("near", BIKES, 4),
        StationBalance("away", BIKES, 20),
    ),
)


class MemoryTenderStore:
    """Keeps calls and bids in memory, awarding each call at most once.

    Attributes:
        calls: Calls by ID.
        bids: Bids by call ID and bidder.
        failing: Whether every request fails.
    """

    def __init__(self) -> None:
        """Initialize an empty table."""
        self.calls: dict[uuid.UUID, Tender] = {}
        self.bids: dict[uuid.UUID, dict[str, TenderBid]] = {}
        self.failing = False

    def tenders(self, day: date) -> list[Tender] | None:
        """Return the day's calls with their bids.

        Args:
            day: Montreal day.

        Returns:
            The calls, or None if failing.
        """
        if self.failing:
            return None
        return [
            dataclasses.replace(t, bids=tuple(self.bids.get(t.tender_id, {}).values()))
            for t in self.calls.values()
            if t.day == day
        ]

    def post(self, tender: Tender, ttl_seconds: int) -> bool:
        """Store a call.

        Args:
            tender: The call.
            ttl_seconds: Ignored.

        Returns:
            True.
        """
        self.calls[tender.tender_id] = tender
        return True

    def bid(self, tender: Tender, bid: TenderBid, ttl_seconds: int) -> bool:
        """Store a bid.

        Args:
            tender: The call.
            bid: The bid.
            ttl_seconds: Ignored.

        Returns:
            True.
        """
        self.bids.setdefault(tender.tender_id, {})[bid.bidder] = bid
        return True

    def award(
        self, tender: Tender, bidder: str, awarded_at: datetime, ttl_seconds: int
    ) -> bool | None:
        """Award a call if it is still open.

        Args:
            tender: The call.
            bidder: The winner.
            awarded_at: Time of the award.
            ttl_seconds: Ignored.

        Returns:
            Whether this award applied.
        """
        call = self.calls[tender.tender_id]
        if call.awarded_to is not None:
            return False
        self.calls[tender.tender_id] = dataclasses.replace(
            call, awarded_to=bidder, awarded_at=awarded_at
        )
        return True


def make_net(store: MemoryTenderStore, report: AgentRunReport) -> ContractNet:
    """Build the protocol for one agent.

    Args:
        store: The shared table.
        report: That agent's report.

    Returns:
        The protocol.
    """
    return ContractNet(
        store,
        report,
        truck_capacity=20,
        max_move_m=5000,
        calls_per_zone=3,
        bid_window_seconds=10,
        tender_ttl_seconds=600,
    )


def test_a_short_zone_is_served_by_the_nearest_bid_from_another_agent() -> None:
    """Call, bid, award, then both zones store the same move, with no coordinator."""
    store = MemoryTenderStore()
    poster_report = AgentRunReport("a", "one-device", NOW)
    bidder_report = AgentRunReport("b", "one-device", NOW)
    poster = make_net(store, poster_report)
    bidder = make_net(store, bidder_report)

    assert poster.cycle({"downtown": SHORT}, STATIONS, NOW) == []
    assert bidder.cycle({"plateau": SPARE}, STATIONS, NOW + timedelta(seconds=3)) == []
    awarded = poster.cycle({"downtown": SHORT}, STATIONS, NOW + timedelta(seconds=10))
    seen = bidder.cycle({"plateau": SPARE}, STATIONS, NOW + timedelta(seconds=13))

    assert [p.zone for p in awarded] == ["downtown"]
    assert [p.zone for p in seen] == ["plateau"]
    move = awarded[0].moves[0]
    assert (move.from_station_id, move.to_station_id, move.bikes) == ("near", "empty", 4)
    assert (seen[0].moves[0].from_station_id, seen[0].moves[0].to_station_id) == ("near", "empty")
    assert "Contract net" in move.reason and "plateau" in move.reason
    assert awarded[0].planned_at == seen[0].planned_at == NOW + timedelta(seconds=10)
    assert move.move_id == uuid.uuid5(next(iter(store.calls)), "downtown")
    assert (poster_report.calls, poster_report.awards, poster_report.bids) == (1, 1, 0)
    assert bidder_report.bids == 1
    assert len(store.calls) == 1


def test_no_award_before_the_window_and_no_double_promise() -> None:
    """A call waits for its window, and a station's spare is not offered twice."""
    store = MemoryTenderStore()
    poster = make_net(store, AgentRunReport("a", "one-device", NOW))
    bidder = make_net(store, AgentRunReport("b", "one-device", NOW))
    two_short = PlanResult(
        (),
        2,
        shortages=(StationBalance("empty", BIKES, 10), StationBalance("far", BIKES, 3)),
    )
    only_near = PlanResult((), 0, spares=(StationBalance("near", BIKES, 4),))

    poster.cycle({"downtown": two_short}, STATIONS, NOW)
    bidder.cycle({"plateau": only_near}, STATIONS, NOW + timedelta(seconds=1))
    early = poster.cycle({"downtown": two_short}, STATIONS, NOW + timedelta(seconds=5))

    assert early == []
    assert all(t.awarded_to is None for t in store.calls.values())
    bids = [b for by_bidder in store.bids.values() for b in by_bidder.values()]
    assert [(b.station_id, b.bikes) for b in bids] == [("near", 4)]


def test_kinds_must_match_and_a_failed_read_trades_nothing() -> None:
    """A docks call is not answered by spare bikes, and an unreadable table is skipped."""
    store = MemoryTenderStore()
    poster = make_net(store, AgentRunReport("a", "one-device", NOW))
    bidder = make_net(store, AgentRunReport("b", "one-device", NOW))
    full = PlanResult((), 1, shortages=(StationBalance("empty", DOCKS, 6),))

    poster.cycle({"downtown": full}, STATIONS, NOW)
    bidder.cycle({"plateau": SPARE}, STATIONS, NOW + timedelta(seconds=1))
    assert store.bids == {}

    store.failing = True
    assert poster.cycle({"downtown": full}, STATIONS, NOW + timedelta(seconds=20)) == []


def test_a_new_holder_of_the_zone_rewrites_the_same_move_without_awarding_again() -> None:
    """An agent taking over the posting zone records the award under the same move ID."""
    store = MemoryTenderStore()
    first_report = AgentRunReport("a", "one-device", NOW)
    second_report = AgentRunReport("c", "one-device", NOW)
    first = make_net(store, first_report)
    second = make_net(store, second_report)
    bidder = make_net(store, AgentRunReport("b", "one-device", NOW))

    first.cycle({"downtown": SHORT}, STATIONS, NOW)
    bidder.cycle({"plateau": SPARE}, STATIONS, NOW + timedelta(seconds=1))
    later = NOW + timedelta(seconds=10)
    first_plans = first.cycle({"downtown": SHORT}, STATIONS, later)
    second_plans = second.cycle({"downtown": SHORT}, STATIONS, later + timedelta(seconds=30))

    assert [p.zone for p in first_plans] == [p.zone for p in second_plans] == ["downtown"]
    assert first_plans[0].moves[0].move_id == second_plans[0].moves[0].move_id
    assert (first_report.awards, second_report.awards, second_report.calls) == (1, 0, 0)


def test_an_awarded_move_is_returned_until_it_is_stored() -> None:
    """A move whose write failed comes back next cycle, and a stored one does not."""
    store = MemoryTenderStore()
    poster = make_net(store, AgentRunReport("a", "one-device", NOW))
    bidder = make_net(store, AgentRunReport("b", "one-device", NOW))

    poster.cycle({"downtown": SHORT}, STATIONS, NOW)
    bidder.cycle({"plateau": SPARE}, STATIONS, NOW + timedelta(seconds=1))
    first = poster.cycle({"downtown": SHORT}, STATIONS, NOW + timedelta(seconds=10))
    again = poster.cycle({"downtown": SHORT}, STATIONS, NOW + timedelta(seconds=20))
    poster.stored(again[0])
    after = poster.cycle({"downtown": SHORT}, STATIONS, NOW + timedelta(seconds=30))

    assert len(first) == len(again) == 1
    assert first[0].moves[0].move_id == again[0].moves[0].move_id
    assert after == []
