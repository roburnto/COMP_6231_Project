"""Tests for BidLimits and AskerBidAdvisor: how much of its spare a zone offers other zones."""

from collections.abc import Callable, Mapping, Sequence
from datetime import UTC, datetime, timedelta

from bixi_common.domain.station import Station

from bixi_dispatch_agents.adapters.memory_tender_store import MemoryTenderStore
from bixi_dispatch_agents.domain.agent_run_report import AgentRunReport
from bixi_dispatch_agents.domain.city_event import CityEvent
from bixi_dispatch_agents.domain.plan_result import PlanResult
from bixi_dispatch_agents.domain.spare_limit import SpareLimit
from bixi_dispatch_agents.domain.station_balance import BIKES, DOCKS, StationBalance
from bixi_dispatch_agents.domain.tender_bid import TenderBid
from bixi_dispatch_agents.services.asker_bid_advisor import AskerBidAdvisor
from bixi_dispatch_agents.services.asker_trade_advisor import AskerTradeAdvisor
from bixi_dispatch_agents.services.bid_limits import BidLimits
from bixi_dispatch_agents.services.contract_net import ContractNet
from bixi_dispatch_agents.services.inline_queue import InlineQueue
from scripted_asker import ScriptedAsker

NOW = datetime(2026, 7, 2, 23, 0, 0, tzinfo=UTC)
REFRESH = timedelta(minutes=10)
STATIONS = {
    "empty": Station("empty", "Empty", "Ville-Marie", 45.500, -73.57),
    "near": Station("near", "Near", "Le Plateau-Mont-Royal", 45.502, -73.57),
    "far": Station("far", "Far", "Le Plateau-Mont-Royal", 45.510, -73.57),
}
SHORT = PlanResult((), 1, shortages=(StationBalance("empty", BIKES, 10),))
SPARE = PlanResult(
    (),
    2,
    shortages=(StationBalance("x", DOCKS, 3),),
    spares=(StationBalance("near", BIKES, 9, 15, 4, -2.5), StationBalance("far", BIKES, 7)),
    spare_trips=1,
)
FIREWORKS = CityEvent(
    "Fireworks", NOW + timedelta(minutes=45), NOW + timedelta(hours=2), 45.502, -73.57, 500
)


class HeldQueue:
    """Keeps submitted work until run, or refuses it.

    Attributes:
        jobs: Work not yet run.
        full: Whether every submission is refused.
    """

    def __init__(self, full: bool = False) -> None:
        """Start empty."""
        self.jobs: list[Callable[[], None]] = []
        self.full = full

    def submit(self, task: str, fn: Callable[[], None]) -> bool:
        """Hold the work unless full."""
        if self.full:
            return False
        self.jobs.append(fn)
        return True

    def run_all(self) -> None:
        """Run every held job, as a worker thread would."""
        while self.jobs:
            self.jobs.pop(0)()


class FixedAdvisor:
    """Always gives the same limits, and records what it was told.

    Attributes:
        answer: The limits to give, or None to decline.
        asked: The zone and events of each question.
        spares: The spare stations of each question.
    """

    def __init__(self, answer: list[SpareLimit] | None) -> None:
        """Set the answer."""
        self.answer = answer
        self.asked: list[tuple[str, Mapping[str, Sequence[str]]]] = []
        self.spares: list[list[str]] = []

    def advise(
        self,
        zone: str,
        result: PlanResult,
        stations: Mapping[str, Station],
        events: Mapping[str, Sequence[str]],
    ) -> list[SpareLimit] | None:
        """Give the answer."""
        self.asked.append((zone, events))
        self.spares.append([s.station_id for s in result.spares])
        return self.answer


KEEP_NEAR = [SpareLimit("near", BIKES, 0, "Fireworks start nearby within the hour.", "gemini")]


def offers(limits: Mapping[tuple[str, str], SpareLimit]) -> dict[str, tuple[int, str]]:
    """Summarize limits by station.

    Args:
        limits: Limits by station and kind.

    Returns:
        Each station's offer and who set it.
    """
    return {key[0]: (limit.bikes, limit.model) for key, limit in limits.items()}


def test_the_rule_offers_a_fixed_share_of_each_spare() -> None:
    """Without an advisor, half of each spare is offered, rounded down."""
    limits = BidLimits(InlineQueue(), 50, REFRESH)

    assert offers(limits.limits("plateau", SPARE, STATIONS, NOW)) == {
        "near": (4, "rules"),
        "far": (3, "rules"),
    }
    assert "50% of the 9 bikes" in limits.by_rule(SPARE)[("near", BIKES)].reason


def test_the_model_limit_applies_once_answered_and_the_rule_fills_the_rest() -> None:
    """While the model thinks the rule decides; its answer then holds until refresh."""
    queue = HeldQueue()
    advisor = FixedAdvisor(KEEP_NEAR)
    limits = BidLimits(queue, 50, REFRESH, advisor, (FIREWORKS,))

    assert offers(limits.limits("plateau", SPARE, STATIONS, NOW))["near"] == (4, "rules")
    queue.run_all()
    later = limits.limits("plateau", SPARE, STATIONS, NOW + timedelta(seconds=10))

    assert offers(later) == {"near": (0, "gemini"), "far": (3, "rules")}
    assert len(advisor.asked) == 1
    assert advisor.asked[0][1]["near"][0].startswith("Fireworks from 19:45 Montreal time")
    assert "far" not in advisor.asked[0][1]
    assert limits.decisions[0]["reason"] == "Fireworks start nearby within the hour."
    limits.limits("plateau", SPARE, STATIONS, NOW + REFRESH)
    assert len(queue.jobs) == 1


def test_a_full_queue_or_a_declined_answer_leaves_the_rule() -> None:
    """The rule decides when the queue refuses or the model gives no answer."""
    full = BidLimits(HeldQueue(full=True), 50, REFRESH, FixedAdvisor(KEEP_NEAR))
    declined = BidLimits(InlineQueue(), 50, REFRESH, FixedAdvisor(None))

    assert offers(full.limits("plateau", SPARE, STATIONS, NOW))["near"] == (4, "rules")
    assert offers(declined.limits("plateau", SPARE, STATIONS, NOW))["near"] == (4, "rules")
    assert declined.decisions == []


def test_a_model_offer_never_exceeds_the_spare_of_this_cycle() -> None:
    """A reused answer is capped by the station's spare now."""
    generous = [SpareLimit("near", BIKES, 9, "Nothing nearby needs them.", "gemini")]
    limits = BidLimits(InlineQueue(), 50, REFRESH, FixedAdvisor(generous))
    limits.limits("plateau", SPARE, STATIONS, NOW)
    smaller = PlanResult(
        (), 0, spares=(StationBalance("near", BIKES, 2), StationBalance("far", BIKES, 7))
    )

    assert offers(limits.limits("plateau", smaller, STATIONS, NOW))["near"] == (2, "gemini")


def test_the_bidder_offers_only_its_limit_and_tells_the_poster_why() -> None:
    """Contract net bids within the limit, carries the reason, and skips a zero offer."""
    store = MemoryTenderStore()
    poster = ContractNet(store, AgentRunReport("a", "x", NOW), 20, 5000, 3, 10, 600)
    report = AgentRunReport("b", "x", NOW)
    limits = BidLimits(InlineQueue(), 50, REFRESH, FixedAdvisor(KEEP_NEAR))
    bidder = ContractNet(store, report, 20, 5000, 3, 10, 600, limits=limits)

    poster.cycle({"downtown": SHORT}, STATIONS, NOW)
    bidder.cycle({"plateau": SPARE}, STATIONS, NOW + timedelta(seconds=3))

    bids = [b for by_bidder in store.bids.values() for b in by_bidder.values()]
    assert [(b.station_id, b.bikes, b.offered_by) for b in bids] == [("far", 3, "rules")]
    assert (report.bids, report.bids_by_model, report.bids_by_rules) == (1, 0, 1)
    assert bidder.bid_decisions[0]["station"] == "near"


def test_the_award_question_quotes_a_model_bidders_reason() -> None:
    """The poster's model sees what the bidder's model said, and not the rule's text."""
    said = TenderBid("plateau", "near", 4, 220.0, reason="Keep 5 for fireworks.", offered_by="m")
    ruled = TenderBid(
        "east",
        "far",
        4,
        900.0,
        reason="The rules offer at most 50% of the spare.",
        offered_by="rules",
    )

    assert "zone plateau says: Keep 5 for fireworks." in AskerTradeAdvisor._summary(said, STATIONS)
    assert "says" not in AskerTradeAdvisor._summary(ruled, STATIONS)


def test_the_asker_advisor_clamps_offers_and_skips_bad_numbers() -> None:
    """Offers are bounded by each spare, and repeated or unknown stations are ignored."""
    asker = ScriptedAsker(
        {
            "offers": [
                {"station": 1, "offer": 40, "reason": "Nothing nearby."},
                {"station": 1, "offer": 0, "reason": "Repeat."},
                {"station": 2, "offer": 2, "reason": "Fireworks soon."},
                {"station": 9, "offer": 1, "reason": "Unknown."},
            ]
        },
        None,
    )
    advisor = AskerBidAdvisor(asker)  # type: ignore[arg-type]

    limits = advisor.advise("plateau", SPARE, STATIONS, {"far": ["Fireworks from 19:45"]})

    assert [(lim.station_id, lim.bikes, lim.reason) for lim in limits or []] == [
        ("near", 9, "Nothing nearby."),
        ("far", 2, "Fireworks soon."),
    ]
    facts = asker.asked[0][1]
    assert facts["truck_trips_left_this_cycle"] == 1
    assert facts["spare_stations"][1]["events_soon"] == ["Fireworks from 19:45"]
    assert facts["spare_stations"][0]["can_spare"] == "gives up to 9 bikes"
    assert advisor.advise("plateau", SPARE, STATIONS, {}) is None


def test_a_zone_is_asked_at_most_once_per_refresh_even_as_its_spares_change() -> None:
    """A new spare station within the refresh gets the rule, and no new question is sent."""
    queue = HeldQueue()
    limits = BidLimits(queue, 50, REFRESH, FixedAdvisor(KEEP_NEAR))
    limits.limits("plateau", SPARE, STATIONS, NOW)
    queue.run_all()
    grown = PlanResult(
        (), 0, spares=(*SPARE.spares, StationBalance("empty", BIKES, 6)), spare_trips=1
    )

    later = limits.limits("plateau", grown, STATIONS, NOW + timedelta(minutes=5))

    assert offers(later) == {"near": (0, "gemini"), "far": (3, "rules"), "empty": (3, "rules")}
    assert queue.jobs == []


def test_only_spares_in_reach_of_an_open_call_are_asked_about() -> None:
    """A spare station beyond the longest move is left out of the question, nearest first."""
    store = MemoryTenderStore()
    poster = ContractNet(store, AgentRunReport("a", "x", NOW), 20, 5000, 3, 10, 600)
    advisor = FixedAdvisor(None)
    limits = BidLimits(InlineQueue(), 50, REFRESH, advisor)
    bidder = ContractNet(store, AgentRunReport("b", "x", NOW), 20, 5000, 3, 10, 600, limits=limits)
    stations = STATIONS | {"away": Station("away", "Away", "Le Plateau-Mont-Royal", 45.600, -73.57)}
    spare = PlanResult(
        (),
        0,
        spares=(
            StationBalance("far", BIKES, 7),
            StationBalance("away", BIKES, 20),
            StationBalance("near", BIKES, 9),
        ),
    )

    poster.cycle({"downtown": SHORT}, stations, NOW)
    bidder.cycle({"plateau": spare}, stations, NOW + timedelta(seconds=3))

    assert advisor.spares == [["near", "far"]]


def test_a_zone_with_no_spare_in_reach_is_not_asked() -> None:
    """No open call within reach means no question at all."""
    store = MemoryTenderStore()
    poster = ContractNet(store, AgentRunReport("a", "x", NOW), 20, 5000, 3, 10, 600)
    advisor = FixedAdvisor(None)
    limits = BidLimits(InlineQueue(), 50, REFRESH, advisor)
    bidder = ContractNet(store, AgentRunReport("b", "x", NOW), 20, 5000, 3, 10, 600, limits=limits)
    docks_only = PlanResult((), 0, spares=(StationBalance("near", DOCKS, 5),))

    poster.cycle({"downtown": SHORT}, STATIONS, NOW)
    bidder.cycle({"plateau": docks_only}, STATIONS, NOW + timedelta(seconds=3))

    assert advisor.asked == []
