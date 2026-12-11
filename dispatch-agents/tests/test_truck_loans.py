"""Tests for TruckLoans, its in-memory store, the model's advisor, and loans in the replay."""

from collections.abc import Mapping, Sequence
from datetime import UTC, datetime, timedelta

from bixi_common.domain.station import Station
from bixi_common.domain.station_status import StationStatus

from bixi_dispatch_agents.__main__ import _replay_window
from bixi_dispatch_agents.adapters.memory_loan_store import MemoryLoanStore
from bixi_dispatch_agents.adapters.memory_tender_store import MemoryTenderStore
from bixi_dispatch_agents.domain.agent_run_report import AgentRunReport
from bixi_dispatch_agents.domain.model_choice import ModelChoice
from bixi_dispatch_agents.domain.planned_move import PlannedMove
from bixi_dispatch_agents.domain.policy_result import PolicyResult
from bixi_dispatch_agents.domain.replay_clock import ReplayClock
from bixi_dispatch_agents.domain.replay_input import ReplayInput
from bixi_dispatch_agents.domain.truck_loan import TruckLoan
from bixi_dispatch_agents.domain.zone_need import ZoneNeed
from bixi_dispatch_agents.replay_settings import ReplaySettings
from bixi_dispatch_agents.services.agent_policy import AgentPolicy
from bixi_dispatch_agents.services.asker_loan_advisor import AskerLoanAdvisor
from bixi_dispatch_agents.services.contract_net import ContractNet
from bixi_dispatch_agents.services.inline_queue import InlineQueue
from bixi_dispatch_agents.services.model_asker import SCORING_GOALS
from bixi_dispatch_agents.services.replay_simulator import ReplaySimulator
from bixi_dispatch_agents.services.truck_loans import TruckLoans
from bixi_dispatch_agents.services.truck_router import TruckRouter

NOW = datetime(2026, 7, 2, 23, 20, tzinfo=UTC)
HOUR = datetime(2026, 7, 2, 23, tzinfo=UTC)
CENTRES = {"downtown": (45.50, -73.57), "plateau": (45.52, -73.58), "west": (45.48, -73.65)}


class FixedAdvisor:
    """Picks a fixed option, or declines, and records each question.

    Attributes:
        asked: The borrower, lenders and situation of each question.
    """

    def __init__(self, option: str | None) -> None:
        """Initialize the advisor.

        Args:
            option: The zone or "none" to pick, or None to give no answer.
        """
        self._option = option
        self.asked: list[tuple[ZoneNeed, list[str], str | None]] = []

    def advise(
        self, borrower: ZoneNeed, lenders: Sequence[ZoneNeed], situation: str | None
    ) -> ModelChoice | None:
        """Pick the option, or decline."""
        self.asked.append((borrower, [n.zone for n in lenders], situation))
        if self._option is None:
            return None
        return ModelChoice(self._option, "West is quiet tonight", "test-model")


class ChoosingAsker:
    """Picks a fixed option, and records each question as the model would see it.

    Attributes:
        asked: The task, instructions, facts and options of each question.
    """

    label = "hosted:or"

    def __init__(self, option: str) -> None:
        """Set the option to pick."""
        self._option = option
        self.asked: list[tuple[str, str, Mapping, list]] = []

    def choose(self, task: str, instructions: str, facts: Mapping, options: list) -> object:
        """Record the question and pick the option."""
        self.asked.append((task, instructions, facts, list(options)))
        return ModelChoice(self._option, "Plateau is next door", "hosted:or")


class RefusingQueue:
    """A full queue, which refuses every piece of work."""

    def submit(self, task: str, fn: object) -> bool:
        """Refuse the work."""
        return False


def loans(advisor: FixedAdvisor | None = None, trucks: int = 2) -> TruckLoans:
    """Build loans on a fresh store, decided at once.

    Args:
        advisor: Picks the lender, or None for the rules.
        trucks: Trucks each zone owns.

    Returns:
        The loans.
    """
    return TruckLoans(MemoryLoanStore(), trucks, InlineQueue(), advisor, CENTRES)


def report_all(service: TruckLoans, now: datetime = NOW) -> None:
    """Publish a busy downtown, a quiet plateau and a quieter but farther west.

    Args:
        service: The loans.
        now: Time of the cycle.
    """
    service.report("downtown", 2, 9, 4, now)
    service.report("plateau", 2, 3, 0, now)
    service.report("west", 2, 1, 0, now)


def test_the_rules_lend_from_the_nearest_zone_that_serves_its_own_stations() -> None:
    """With no advisor, the nearest zone that serves its own stations lends one truck."""
    service = loans()
    report_all(service)

    service.consider("downtown", NOW)

    assert [(loan.lender, loan.borrower, loan.slot) for loan in service.loans(NOW)] == [
        ("plateau", "downtown", 0)
    ]
    assert service.trucks("downtown", NOW) == 3
    assert service.trucks("plateau", NOW) == 1
    assert service.trucks("west", NOW) == 2
    assert service.loaned == 1
    assert service.decisions[0]["model"] == "rules"
    assert service.decisions[0]["claimed"] is True


def test_at_rush_hour_a_zone_clearly_less_short_lends() -> None:
    """When every zone is short, one with at least the gap fewer stations left short lends."""
    service = loans()
    service.report("downtown", 2, 12, 8, NOW)
    # Plateau is the nearest but only two fewer short, so the farther west lends.
    service.report("plateau", 2, 9, 6, NOW)
    service.report("west", 2, 7, 4, NOW)

    service.consider("downtown", NOW)

    assert [(loan.lender, loan.borrower) for loan in service.loans(NOW)] == [("west", "downtown")]


def test_the_rules_prefer_the_lender_with_fewest_left_short() -> None:
    """Among possible lenders, the one leaving fewest short wins before the nearest."""
    service = loans()
    service.report("downtown", 2, 12, 8, NOW)
    service.report("plateau", 2, 6, 3, NOW)
    service.report("west", 2, 3, 0, NOW)

    service.consider("downtown", NOW)

    assert [loan.lender for loan in service.loans(NOW)] == ["west"]
    assert service.decisions[0]["reason"] == (
        "The rules picked zone west because it leaves the fewest stations short (0) "
        "among the zones within reach."
    )


def test_no_loan_when_every_zone_is_about_as_short() -> None:
    """A zone fewer than the gap below the borrower never lends, and the gap can be set."""
    service = loans()
    service.report("downtown", 2, 9, 5, NOW)
    service.report("plateau", 2, 8, 3, NOW)
    service.report("west", 2, 8, 4, NOW)

    service.consider("downtown", NOW)
    assert service.loans(NOW) == []

    wider = TruckLoans(MemoryLoanStore(), 2, InlineQueue(), None, CENTRES, min_gap=2)
    wider.report("downtown", 2, 9, 5, NOW)
    wider.report("plateau", 2, 8, 3, NOW)
    wider.consider("downtown", NOW)
    assert [loan.lender for loan in wider.loans(NOW)] == ["plateau"]


def test_the_model_picks_the_lender_and_its_reason_is_kept() -> None:
    """The advisor sees every possible lender and the situation, and its pick is claimed."""
    advisor = FixedAdvisor("plateau")
    service = loans(advisor)
    report_all(service)

    service.consider("downtown", NOW, "event: Fireworks at the Old Port")

    borrower, lenders, situation = advisor.asked[0]
    assert (borrower.zone, borrower.unserved) == ("downtown", 4)
    assert lenders == ["plateau", "west"]
    assert situation == "event: Fireworks at the Old Port"
    assert [loan.lender for loan in service.loans(NOW)] == ["plateau"]
    loan = service.loans(NOW)[0]
    assert (loan.model, loan.reason) == ("test-model", "West is quiet tonight")


def test_the_model_may_lend_nothing_and_a_missing_answer_falls_back_to_the_rules() -> None:
    """Answering none makes no loan, and no answer lets the rules choose."""
    declined = loans(FixedAdvisor("none"))
    report_all(declined)
    declined.consider("downtown", NOW)
    silent = loans(FixedAdvisor(None))
    report_all(silent)
    silent.consider("downtown", NOW)

    assert declined.loans(NOW) == []
    assert declined.decisions[0]["lender"] is None
    assert [loan.lender for loan in silent.loans(NOW)] == ["plateau"]


def test_a_zone_asks_once_an_hour_and_only_when_stations_are_left_unserved() -> None:
    """A served zone never asks, a zone asks once per hour, and a new hour starts afresh."""
    advisor = FixedAdvisor("west")
    service = loans(advisor)
    report_all(service)

    service.consider("plateau", NOW)
    service.consider("downtown", NOW)
    service.consider("downtown", NOW + timedelta(minutes=10))
    later = NOW + timedelta(hours=1)
    report_all(service, later)
    service.consider("downtown", later)

    assert len(advisor.asked) == 2
    assert service.trucks("downtown", later) == 3
    assert service.trucks("west", NOW) == 1


def test_a_lender_keeps_one_truck_and_a_taken_slot_moves_to_the_next() -> None:
    """A slot already taken goes to the next free one, and a lender never lends its last."""
    store = MemoryLoanStore()
    service = TruckLoans(store, 3, InlineQueue(), None, CENTRES)
    service.report("downtown", 3, 9, 4, NOW)
    service.report("west", 3, 1, 0, NOW)
    service.report("plateau", 3, 6, 2, NOW)
    # Another agent took west's slot 0 between the read and the claim.
    store.claim(TruckLoan(HOUR, "west", 0, "east", "", "rules", NOW))
    service.consider("downtown", NOW)
    service.consider("plateau", NOW)

    assert sorted((loan.lender, loan.slot, loan.borrower) for loan in store.loans(HOUR)) == [
        ("west", 0, "east"),
        ("west", 1, "downtown"),
    ]
    # West is down to its last truck, so plateau finds no lender.
    assert [d["borrower"] for d in service.decisions] == ["downtown"]


def test_a_failed_read_or_full_queue_lends_nothing_and_asks_again_later() -> None:
    """A store that fails makes no loan, and a refused job leaves the zone free to ask again."""
    store = MemoryLoanStore()
    queued = TruckLoans(store, 2, RefusingQueue(), None, CENTRES)
    report_all(queued)
    queued.consider("downtown", NOW)
    store.failing = True
    failing = TruckLoans(store, 2, InlineQueue(), None, CENTRES)
    failing.consider("downtown", NOW)
    assert failing.trucks("downtown", NOW) == 2
    store.failing = False
    retry = TruckLoans(store, 2, InlineQueue(), None, CENTRES)
    retry.consider("downtown", NOW)

    assert queued.loaned == 0
    assert [loan.lender for loan in store.loans(HOUR)] == ["plateau"]


def test_a_far_zone_never_lends() -> None:
    """A zone beyond the lending distance, such as Sherbrooke, is not a lender."""
    service = TruckLoans(
        MemoryLoanStore(), 2, InlineQueue(), None, CENTRES | {"sherbrooke": (45.40, -71.89)}
    )
    service.report("downtown", 2, 9, 4, NOW)
    service.report("sherbrooke", 2, 0, 0, NOW)

    service.consider("downtown", NOW)

    assert service.loans(NOW) == []


def test_no_zone_asks_in_the_last_cycle_of_an_hour() -> None:
    """A loan that would end before a truck could use it is never asked for."""
    service = loans()
    late = HOUR + timedelta(minutes=50)
    report_all(service, late)

    service.consider("downtown", late)

    assert service.loans(late) == []
    assert service.decisions == []


def test_old_needs_are_ignored() -> None:
    """A need from an earlier plan this hour does not count as a lender or a borrower."""
    service = loans()
    service.report("west", 2, 0, 0, NOW - timedelta(minutes=25))
    service.report("downtown", 2, 9, 4, NOW)

    service.consider("downtown", NOW)

    assert service.loans(NOW) == []


def test_the_advisor_offers_every_lender_and_none_with_the_scoring_goals() -> None:
    """The model sees each lender with its trucks, risk and distance, and may pick none."""
    asker = ChoosingAsker("plateau")
    advisor = AskerLoanAdvisor(asker)  # type: ignore[arg-type]
    borrower = ZoneNeed("downtown", 2, 9, 4, NOW, *CENTRES["downtown"])
    lenders = [
        ZoneNeed("plateau", 2, 3, 0, NOW, *CENTRES["plateau"]),
        ZoneNeed("west", 2, 1, 0, NOW),
    ]

    choice = advisor.advise(borrower, lenders, "surge: 4 stations emptying")

    assert choice is not None
    assert (choice.option_id, choice.reason) == ("plateau", "Plateau is next door")
    task, instructions, facts, options = asker.asked[0]
    assert task == "loan"
    assert facts["borrower"]["stations_its_trucks_cannot_serve"] == 4
    assert facts["borrower"]["situation"] == "surge: 4 stations emptying"
    summaries = {o.option_id: o.summary for o in options}
    assert set(summaries) == {"plateau", "west", "none"}
    assert "2.4 km" in summaries["plateau"]
    assert "km" not in summaries["west"]
    assert SCORING_GOALS.strip() in instructions
    assert AskerLoanAdvisor(ChoosingAsker("east")).advise(borrower, lenders, None) is None  # type: ignore[arg-type]


def test_the_replay_moves_a_lent_truck_to_the_borrower() -> None:
    """A loan takes the lender's last truck and gives the borrower one more free truck."""

    class LendingPolicy:
        """Lends west's truck to downtown and plans nothing.

        Attributes:
            name: "lending".
            seen: Free truck trips by zone at each cycle.
        """

        name = "lending"

        def __init__(self) -> None:
            """Initialize the policy."""
            self.seen: list[dict[str, int]] = []

        def plan(
            self,
            now: datetime,
            statuses: Mapping[str, StationStatus],
            free_trucks: Mapping[str, int],
        ) -> list[PlannedMove]:
            """Record the free trucks."""
            self.seen.append(dict(free_trucks))
            return []

        def loans_now(self, now: datetime) -> list[TruckLoan]:
            """One loan from west to downtown in the first hour."""
            if now.hour != 10:
                return []
            return [TruckLoan(now, "west", 0, "downtown", "", "rules", now)]

    stations = (
        Station("a", "A", "Ville-Marie", 45.50, -73.57),
        Station("b", "B", "Westmount", 45.48, -73.60),
    )
    start = datetime(2026, 8, 12, 10, 50, tzinfo=UTC)
    replay = ReplayInput(
        start_at=start,
        minutes=11,
        stations=stations,
        start={"a": (5, 5), "b": (5, 5)},
        from_snapshot=frozenset({"a", "b"}),
        events=(),
        skipped_events=0,
        forecasts={},
        forecast_sources={},
    )
    simulator = ReplaySimulator(
        {"a": "downtown", "b": "west"}, 2, 10, TruckRouter(20, 1, 60, 2, 60), 20
    )
    policy = LendingPolicy()

    simulator.run(replay, policy)

    assert policy.seen == [{"downtown": 3, "west": 1}, {"downtown": 2, "west": 2}]


def test_the_agents_borrow_a_truck_and_keep_their_decisions() -> None:
    """A zone short of trucks borrows one, and the next cycle plans with it."""
    zones = {
        "downtown": tuple(
            Station(f"d{i}", f"D{i}", "Ville-Marie", 45.50 + i * 0.001, -73.57) for i in range(4)
        ),
        "west": (Station("w", "W", "Westmount", 45.48, -73.60),),
    }
    statuses = {"d0": _status(0, 20), "d1": _status(0, 20), "d2": _status(19, 1)}
    statuses |= {"d3": _status(19, 1), "w": _status(10, 10)}
    clock = ReplayClock(NOW)
    net = ContractNet(
        MemoryTenderStore(clock),
        AgentRunReport("replay", "one-device", NOW),
        truck_capacity=20,
        max_move_m=5000,
        calls_per_zone=3,
        bid_window_seconds=600,
        tender_ttl_seconds=1800,
    )
    service = TruckLoans(MemoryLoanStore(), 2, InlineQueue(), None, TruckLoans.centres_of(zones))
    policy = AgentPolicy(
        zones, {}, net, clock, 20, risk_threshold=3, max_move_m=5000, loans=service, name="loans"
    )

    first = policy.plan(NOW, statuses, {"downtown": 1, "west": 2})

    assert len(first) == 1
    assert [(loan.lender, loan.borrower) for loan in policy.loans_now(NOW)] == [
        ("west", "downtown")
    ]
    assert policy.truck_loans == 1
    assert policy.decisions()["loan"][0]["borrower"] == "downtown"
    result = PolicyResult("loans", 0, 0, 0, 0, 0, 0, 0, (), (), decisions=policy.decisions())
    assert result.to_dict()["decisions"]["loan"][0]["lender"] == "west"


def test_the_replay_builds_the_models_loans_beside_the_rules_loans() -> None:
    """With REPLAY_LOAN_ADVICE, agents-ai-loans runs, asks the model, and keeps its reasons."""
    stations = tuple(
        Station(f"d{i}", f"D{i}", "Ville-Marie", 45.50 + i * 0.001, -73.57) for i in range(6)
    ) + (Station("p", "P", "Le Plateau-Mont-Royal", 45.52, -73.58),)
    # Three empty and three full stations downtown, more than its two trucks can serve.
    start = {f"d{i}": (0, 20) if i < 3 else (19, 1) for i in range(6)} | {"p": (10, 10)}
    replay = ReplayInput(
        start_at=NOW,
        minutes=20,
        stations=stations,
        start=start,
        from_snapshot=frozenset(start),
        events=(),
        skipped_events=0,
        forecasts={},
        forecast_sources={},
    )
    env = {
        "CASSANDRA_CONTACT_POINTS": "x",
        "REPLAY_START": "2026-07-02T19:20",
        "REPLAY_END": "2026-07-02T19:40",
        "REPLAY_STATE_AT": "2026-07-02T19:00",
        "REPLAY_POLICIES": "agents,agents-loans",
        "REPLAY_LOAN_ADVICE": "true",
        "AGENT_TRUCKS_PER_ZONE": "2",
    }
    asker = ChoosingAsker("plateau")

    report = _replay_window(
        ReplaySettings.from_env(env),
        replay,
        NOW,
        NOW,
        (),
        (asker, None, None),  # type: ignore[arg-type]
    )

    by_policy = {r.policy: r for r in report.results}
    assert list(by_policy) == ["agents", "agents-loans", "agents-ai-loans"]
    assert by_policy["agents"].truck_loans == 0
    loan = by_policy["agents-ai-loans"].decisions["loan"][0]
    assert (loan["lender"], loan["model"]) == ("plateau", "hosted:or")
    assert asker.asked[0][0] == "loan"


def _status(bikes: int, docks: int) -> StationStatus:
    """Build an in-service status.

    Args:
        bikes: Bikes available.
        docks: Docks available.

    Returns:
        The status.
    """
    return StationStatus(bikes, docks, True, True, True, None)
