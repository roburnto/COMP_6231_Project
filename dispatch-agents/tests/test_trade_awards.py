"""Tests for TradeAwards, which lets a model pick contract-net winners off the planning loop."""

import uuid
from collections.abc import Callable, Mapping
from datetime import UTC, datetime, timedelta

from bixi_common.domain.station import Station

from bixi_dispatch_agents.adapters.memory_tender_store import MemoryTenderStore
from bixi_dispatch_agents.domain.agent_run_report import AgentRunReport
from bixi_dispatch_agents.domain.award_choice import AwardChoice
from bixi_dispatch_agents.domain.model_choice import ModelChoice
from bixi_dispatch_agents.domain.plan_result import PlanResult
from bixi_dispatch_agents.domain.station_balance import BIKES, StationBalance
from bixi_dispatch_agents.domain.tender import Tender
from bixi_dispatch_agents.domain.tender_bid import TenderBid
from bixi_dispatch_agents.services.asker_trade_advisor import AskerTradeAdvisor
from bixi_dispatch_agents.services.contract_net import ContractNet
from bixi_dispatch_agents.services.inline_queue import InlineQueue
from bixi_dispatch_agents.services.trade_awards import TradeAwards

NOW = datetime(2026, 11, 13, 20, 41, 0, tzinfo=UTC)
WAIT = timedelta(seconds=10)
NEAR = TenderBid("plateau", "near", 4, 220.0)
FAR = TenderBid("east", "far", 10, 1100.0)
TENDER = Tender(NOW.date(), uuid.UUID(int=1), "downtown", BIKES, "empty", 10, NOW, bids=(NEAR, FAR))


class HeldQueue:
    """Keeps submitted work until run, or refuses it.

    Attributes:
        jobs: Work not yet run, by task name.
        full: Whether every submission is refused.
    """

    def __init__(self, full: bool = False) -> None:
        """Start empty."""
        self.jobs: list[tuple[str, Callable[[], None]]] = []
        self.full = full

    def submit(self, task: str, fn: Callable[[], None]) -> bool:
        """Hold the work unless full."""
        if self.full:
            return False
        self.jobs.append((task, fn))
        return True

    def run_all(self) -> None:
        """Run every held job, as a worker thread would."""
        while self.jobs:
            self.jobs.pop(0)[1]()


class FixedAdvisor:
    """Always gives the same answer, and counts the calls asked about.

    Attributes:
        answer: The choice to give, or None to decline.
        asked: Calls asked about.
    """

    def __init__(self, answer: AwardChoice | None) -> None:
        """Set the answer."""
        self.answer = answer
        self.asked: list[Tender] = []

    def advise(
        self, tender: Tender, stations: Mapping[str, Station], target: object = None
    ) -> AwardChoice | None:
        """Give the answer."""
        self.asked.append(tender)
        return self.answer


def test_the_model_pick_wins_on_the_next_cycle() -> None:
    """The first cycle queues the call and waits, the next one awards the model's pick."""
    queue = HeldQueue()
    advisor = FixedAdvisor(AwardChoice(FAR, "Covers all 10 bikes.", "hosted:or"))
    awards = TradeAwards(advisor, queue, WAIT)

    assert awards.decide(TENDER, {}, NOW) is None
    assert [task for task, _ in queue.jobs] == ["trade"]
    assert awards.decide(TENDER, {}, NOW + timedelta(seconds=1)) is None
    queue.run_all()
    choice = awards.decide(TENDER, {}, NOW + timedelta(seconds=2))

    assert choice == AwardChoice(FAR, "Covers all 10 bikes.", "hosted:or")
    assert len(advisor.asked) == 1


def test_a_queue_that_runs_at_once_gives_the_pick_in_the_same_cycle() -> None:
    """In a replay the model answers before the cycle ends, so the call does not wait."""
    advisor = FixedAdvisor(AwardChoice(FAR, "Covers all 10 bikes.", "hosted:or"))
    declined = TradeAwards(FixedAdvisor(None), InlineQueue(), WAIT)

    choice = TradeAwards(advisor, InlineQueue(), WAIT).decide(TENDER, {}, NOW)
    fallback = declined.decide(TENDER, {}, NOW)

    assert choice == AwardChoice(FAR, "Covers all 10 bikes.", "hosted:or")
    assert fallback is not None
    assert (fallback.bid, fallback.model) == (NEAR, None)


def test_the_rule_decides_when_the_model_declines_is_late_or_the_queue_is_full() -> None:
    """Declined, unanswered after the wait, or refused: the nearest bid wins."""
    declined = TradeAwards(FixedAdvisor(None), queue := HeldQueue(), WAIT)
    declined.decide(TENDER, {}, NOW)
    queue.run_all()
    late = TradeAwards(FixedAdvisor(None), HeldQueue(), WAIT)
    late.decide(TENDER, {}, NOW)
    full = TradeAwards(FixedAdvisor(None), HeldQueue(full=True), WAIT)

    for choice in (
        declined.decide(TENDER, {}, NOW + timedelta(seconds=1)),
        late.decide(TENDER, {}, NOW + WAIT),
        full.decide(TENDER, {}, NOW),
    ):
        assert choice is not None
        assert (choice.bid, choice.model) == (NEAR, None)
        assert choice.reason == "The rules picked the nearest bid, which is 220 m away."


def test_a_pick_takes_the_bidders_current_bid_or_falls_back_if_it_is_gone() -> None:
    """A rewritten bid is used as it is now, and a vanished bidder means the rule decides."""
    queue = HeldQueue()
    awards = TradeAwards(FixedAdvisor(AwardChoice(FAR, "Most bikes.", "m")), queue, WAIT)
    awards.decide(TENDER, {}, NOW)
    queue.run_all()
    rewritten = TradeAwards(
        FixedAdvisor(AwardChoice(FAR, "Most bikes.", "m")), q2 := HeldQueue(), WAIT
    )
    rewritten.decide(TENDER, {}, NOW)
    q2.run_all()
    newer = TenderBid("east", "far", 6, 1100.0)

    gone = awards.decide(
        Tender(NOW.date(), TENDER.tender_id, "downtown", BIKES, "empty", 10, NOW, bids=(NEAR,)),
        {},
        NOW + timedelta(seconds=1),
    )
    current = rewritten.decide(
        Tender(
            NOW.date(), TENDER.tender_id, "downtown", BIKES, "empty", 10, NOW, bids=(NEAR, newer)
        ),
        {},
        NOW + timedelta(seconds=1),
    )

    assert gone is not None and (gone.bid, gone.model) == (NEAR, None)
    assert current == AwardChoice(newer, "Most bikes.", "m")


STATIONS = {
    "empty": Station("empty", "Empty", "Ville-Marie", 45.500, -73.57),
    "near": Station("near", "Near", "Le Plateau-Mont-Royal", 45.502, -73.57),
    "far": Station("far", "Far", "Le Plateau-Mont-Royal", 45.510, -73.57),
}
SHORT = PlanResult((), 1, shortages=(StationBalance("empty", BIKES, 10),))
SPARE = PlanResult(
    (), 0, spares=(StationBalance("near", BIKES, 4), StationBalance("far", BIKES, 9))
)
EAST = PlanResult((), 0, spares=(StationBalance("far", BIKES, 9),))


def make_net(
    store: MemoryTenderStore, report: AgentRunReport, awards: TradeAwards | None
) -> ContractNet:
    """Build the protocol for one agent."""
    return ContractNet(store, report, 20, 5000, 3, 10, 600, awards=awards)


def test_contract_net_awards_the_models_pick_and_stores_its_reason() -> None:
    """The poster waits one cycle for the model, then both zones store the move with its reason."""
    store = MemoryTenderStore()
    queue = HeldQueue()
    advisor = FixedAdvisor(None)
    poster_report = AgentRunReport("a", "one-device", NOW)
    poster = make_net(store, poster_report, TradeAwards(advisor, queue, WAIT))
    plateau = make_net(store, AgentRunReport("b", "one-device", NOW), None)
    east = make_net(store, AgentRunReport("c", "one-device", NOW), None)

    poster.cycle({"downtown": SHORT}, STATIONS, NOW)
    plateau.cycle({"plateau": SPARE}, STATIONS, NOW + timedelta(seconds=2))
    east.cycle({"east": EAST}, STATIONS, NOW + timedelta(seconds=3))
    call = next(iter(store.calls.values()))
    far_bid = next(b for b in store.bids[call.tender_id].values() if b.bidder == "east")
    advisor.answer = AwardChoice(
        far_bid, "East can send 9 bikes, nearly the whole ask.", "hosted:or"
    )

    assert poster.cycle({"downtown": SHORT}, STATIONS, NOW + timedelta(seconds=10)) == []
    assert store.calls[call.tender_id].awarded_to is None
    queue.run_all()
    awarded = poster.cycle({"downtown": SHORT}, STATIONS, NOW + timedelta(seconds=20))
    seen = east.cycle({"east": EAST}, STATIONS, NOW + timedelta(seconds=21))

    stored = store.calls[call.tender_id]
    assert (stored.awarded_to, stored.award_model) == ("east", "hosted:or")
    assert stored.award_reason == "East can send 9 bikes, nearly the whole ask."
    assert [p.zone for p in awarded] == ["downtown"] and [p.zone for p in seen] == ["east"]
    for plan in (awarded[0], seen[0]):
        move = plan.moves[0]
        assert (move.from_station_id, move.to_station_id, move.bikes) == ("far", "empty", 9)
        assert "hosted:or chose it: East can send 9 bikes" in move.reason
    assert (poster_report.awards, poster_report.awards_by_model, poster_report.awards_by_rules) == (
        1,
        1,
        0,
    )


def test_contract_net_without_a_model_stores_the_rule_as_the_chooser() -> None:
    """With no advisor, the nearest bid wins at once and the award names the rules."""
    store = MemoryTenderStore()
    report = AgentRunReport("a", "one-device", NOW)
    poster = make_net(store, report, None)
    bidder = make_net(store, AgentRunReport("b", "one-device", NOW), None)

    poster.cycle({"downtown": SHORT}, STATIONS, NOW)
    bidder.cycle({"plateau": SPARE}, STATIONS, NOW + timedelta(seconds=2))
    awarded = poster.cycle({"downtown": SHORT}, STATIONS, NOW + timedelta(seconds=10))

    stored = next(iter(store.calls.values()))
    assert (stored.awarded_to, stored.award_model) == ("plateau", "rules")
    assert stored.award_reason == "The rules picked the nearest bid, which is 222 m away."
    assert "chose it" not in awarded[0].moves[0].reason
    assert (report.awards_by_model, report.awards_by_rules) == (0, 1)


class FakeAsker:
    """Answers choose with a fixed option, and records what it was offered.

    Attributes:
        answer: Option ID to choose, or None to let the rules decide.
        offered: The options and facts of each ask.
    """

    def __init__(self, answer: str | None) -> None:
        """Set the answer."""
        self.answer = answer
        self.offered: list[tuple[str, dict, list]] = []

    def choose(self, task: str, instructions: str, facts: dict, options: list) -> object:
        """Record the ask and give the answer."""
        self.offered.append((task, facts, options))
        if self.answer is None:
            return None
        return ModelChoice(self.answer, "Closest full truckload.", "hosted:or")


def test_the_advisor_offers_every_bid_and_maps_the_pick_back() -> None:
    """Each bid is an option named by its zone, and the chosen zone's bid is returned."""
    asker = FakeAsker("east")
    advisor = AskerTradeAdvisor(asker)  # type: ignore[arg-type]

    choice = advisor.advise(TENDER, {"far": Station("far", "Far", "Le Plateau", 45.5, -73.5)})

    assert choice == AwardChoice(FAR, "Closest full truckload.", "hosted:or")
    task, facts, options = asker.offered[0]
    assert task == "trade"
    assert facts["call"] == {
        "zone": "downtown",
        "station": "empty",
        "short_of": "bikes",
        "bikes_asked": 10,
    }
    assert [o.option_id for o in options] == ["east", "plateau"]
    assert options[0].summary == "Zone east offers 10 from Far, 1100 m away"
    assert AskerTradeAdvisor(FakeAsker(None)).advise(TENDER, {}) is None  # type: ignore[arg-type]


def test_the_advisor_shows_the_call_state_and_each_bids_station_and_trucks() -> None:
    """With the poster's balance and the bid's source state, the model sees both ends."""
    asker = FakeAsker("east")
    advisor = AskerTradeAdvisor(asker)  # type: ignore[arg-type]
    rich = TenderBid("east", "far", 10, 1100.0, 0, 14, 6, -2.5)
    tender = Tender(NOW.date(), uuid.UUID(int=1), "downtown", BIKES, "empty", 10, NOW, bids=(rich,))
    target = StationBalance("empty", BIKES, 8, bikes_now=1, docks_now=19, net_hour=-3.0)

    advisor.advise(tender, {}, target)

    _, facts, options = asker.offered[0]
    assert facts["call"]["bikes_now"] == 1
    assert facts["call"]["net_change_this_hour"] == -3.0
    assert facts["call"]["still_short_after_own_moves"] == 8
    assert "14 bikes and 6 free docks now, -2.5 bikes expected this hour" in options[0].summary
    assert "zone east has no truck trip left this cycle" in options[0].summary
