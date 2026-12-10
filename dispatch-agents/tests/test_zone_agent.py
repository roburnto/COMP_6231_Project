"""Tests for ZoneAgent's cycle and its fallback from QUORUM to ONE."""

from collections.abc import Callable, Sequence
from datetime import UTC, date, datetime

from bixi_common.domain.station import Station
from bixi_common.domain.station_status import StationStatus

from bixi_dispatch_agents.adapters.memory_loan_store import MemoryLoanStore
from bixi_dispatch_agents.domain.agent_run_report import AgentRunReport
from bixi_dispatch_agents.domain.plan_review import PlanReview
from bixi_dispatch_agents.domain.tender import Tender
from bixi_dispatch_agents.domain.truck_loan import TruckLoan
from bixi_dispatch_agents.domain.zone_map import ZoneMap
from bixi_dispatch_agents.domain.zone_plan import ZonePlan
from bixi_dispatch_agents.domain.zone_reading import ZoneReading
from bixi_dispatch_agents.ports.zone_read_error import ZoneReadError
from bixi_dispatch_agents.services.contract_net import ContractNet
from bixi_dispatch_agents.services.inline_queue import InlineQueue as RunNow
from bixi_dispatch_agents.services.move_planner import MovePlanner
from bixi_dispatch_agents.services.plan_reviewer import PlanReviewer
from bixi_dispatch_agents.services.truck_loans import TruckLoans
from bixi_dispatch_agents.services.truck_router import TruckRouter
from bixi_dispatch_agents.services.zone_agent import ZoneAgent
from scripted_asker import ScriptedAsker

NOW = datetime(2026, 11, 13, 20, 41, 7, tzinfo=UTC)
STATIONS = [
    Station("empty", "Empty", "Ville-Marie", 45.500, -73.57),
    Station("full", "Full", "Ville-Marie", 45.501, -73.57),
]


class FakeSource:
    """Returns one zone's state, or fails at the levels it is told to.

    Attributes:
        failing: Consistency levels whose reads fail.
        bikes: Bikes reported at the empty station.
        stations_listed: The stations the station scan returns.
    """

    def __init__(self) -> None:
        """Initialize a source where every level works."""
        self.failing: set[str] = set()
        self.bikes = 0
        self.stations_listed = list(STATIONS)

    def stations(self, consistency: str) -> list[Station]:
        """Return the two stations.

        Args:
            consistency: The level asked for.

        Returns:
            The stations.

        Raises:
            ZoneReadError: If the level is set to fail.
        """
        if consistency in self.failing:
            raise ZoneReadError("scan failed", 1, 1)
        return list(self.stations_listed)

    def read(
        self, stations: Sequence[Station], consistency: str, forecast_hour: datetime
    ) -> ZoneReading:
        """Return an empty station beside a full one.

        Args:
            stations: The zone's stations.
            consistency: The level asked for.
            forecast_hour: The hour asked for.

        Returns:
            The reading.

        Raises:
            ZoneReadError: If the level is set to fail.
        """
        if consistency in self.failing:
            raise ZoneReadError("2 of 4 reads failed", 4, 2)
        statuses = {
            "empty": StationStatus(self.bikes, 20 - self.bikes, True, True, True, None),
            "full": StationStatus(19, 1, True, True, True, None),
        }
        return ZoneReading(statuses, {}, requests=4)


class FixedLeases:
    """Always holds the downtown zone."""

    def cycle(self) -> tuple[list[str], list[object]]:
        """Return the held zones.

        Returns:
            Downtown, and no takeovers.
        """
        return ["downtown"], []


class ListSink:
    """Keeps written plans.

    Attributes:
        plans: The written plans.
    """

    def __init__(self) -> None:
        """Initialize an empty sink."""
        self.plans: list[ZonePlan] = []

    def write(self, plan: ZonePlan) -> bool:
        """Keep a plan.

        Args:
            plan: The plan.

        Returns:
            True.
        """
        self.plans.append(plan)
        return True


class RecordingTenders:
    """An empty tender table that records each call posted.

    Attributes:
        reads: Times the table was read.
        posted: Calls posted.
    """

    def __init__(self) -> None:
        """Initialize an empty table."""
        self.reads = 0
        self.posted: list[Tender] = []

    def tenders(self, day: date) -> list[Tender]:
        """Return only the calls posted so far, with no bids.

        Args:
            day: Montreal day.

        Returns:
            The calls.
        """
        self.reads += 1
        return list(self.posted)

    def post(self, tender: Tender, ttl_seconds: int) -> bool:
        """Record a call.

        Args:
            tender: The call.
            ttl_seconds: Ignored.

        Returns:
            True.
        """
        self.posted.append(tender)
        return True


def make_agent(
    source: FakeSource,
    sink: ListSink,
    report: AgentRunReport,
    tenders: RecordingTenders | None = None,
    timer: Callable[[], float] = lambda: 0.0,
    router: TruckRouter | None = None,
    loans: TruckLoans | None = None,
) -> ZoneAgent:
    """Wire an agent with fakes.

    Args:
        source: The fake source.
        sink: The fake sink.
        report: The run report.
        tenders: The fake tender table, or None for a new one.
        timer: Monotonic clock in seconds.
        router: The truck router, or None to store the planner's moves as they are.
        loans: Truck loans between zones, or None.

    Returns:
        The agent.
    """
    planner = MovePlanner(truck_capacity=20, trucks=1, risk_threshold=3, max_move_m=5000)
    contract_net = ContractNet(
        tenders or RecordingTenders(),
        report,
        truck_capacity=20,
        max_move_m=5000,
        calls_per_zone=3,
        bid_window_seconds=10,
        tender_ttl_seconds=600,
    )
    return ZoneAgent(
        source,
        FixedLeases(),
        planner,
        sink,
        contract_net,
        ZoneMap(),
        report,
        cycle_seconds=10,
        forecast_hour=None,
        clock=lambda: NOW,
        timer=timer,
        router=router,
        trucks=1,
        loans=loans,
    )


def test_plans_at_quorum_and_falls_back_to_one_with_a_stale_marker() -> None:
    """A healthy read gives a fresh plan, a failed QUORUM read a stale ONE plan."""
    source = FakeSource()
    sink = ListSink()
    report = AgentRunReport("a", "one-device", NOW)
    tenders = RecordingTenders()
    agent = make_agent(source, sink, report, tenders)

    fresh = agent.run_once()
    source.failing = {"QUORUM"}
    stale = agent.run_once()

    assert [(p.consistency, p.stale) for p in fresh] == [("QUORUM", False)]
    assert [(p.consistency, p.stale) for p in stale] == [("ONE", True)]
    assert fresh[0].moves[0].from_station_id == "full"
    assert len(sink.plans) == 2
    assert (report.cycles, report.plans, report.stale_plans) == (2, 2, 1)


def test_only_fresh_zones_trade_their_shortages() -> None:
    """The bike the zone could not supply is called for at QUORUM, and nothing at ONE."""
    source = FakeSource()
    report = AgentRunReport("a", "one-device", NOW)
    tenders = RecordingTenders()
    agent = make_agent(source, ListSink(), report, tenders)

    agent.run_once()
    source.failing = {"QUORUM"}
    agent.run_once()

    assert tenders.reads == 1
    assert [(t.posted_by, t.station_id, t.kind, t.bikes) for t in tenders.posted] == [
        ("downtown", "empty", "bikes", 1)
    ]
    assert report.calls == 1


def test_an_unreadable_zone_is_counted_and_drift_is_measured() -> None:
    """A zone failing at every level makes no plan, and drift compares cycles."""
    source = FakeSource()
    report = AgentRunReport("a", "one-device", NOW)
    agent = make_agent(source, ListSink(), report)

    agent.run_once()
    source.bikes = 2
    agent.run_once()
    source.failing = {"QUORUM", "ONE"}
    assert agent.run_once() == []

    assert report.failed_zones == 1
    assert report.drift == [1.0]
    data = report.to_dict(NOW)
    assert data["cycles"] == 3 and data["plans"] == 2


def test_stations_are_read_again_until_found_and_then_every_hour() -> None:
    """An empty station table is read again next cycle, and a loaded one after an hour."""
    source = FakeSource()
    source.stations_listed = []
    sink = ListSink()
    report = AgentRunReport("a", "one-device", NOW)
    seconds = [0.0]
    agent = make_agent(source, sink, report, timer=lambda: seconds[0])

    assert agent.run_once()[0].at_risk == 0
    source.stations_listed = list(STATIONS)
    seconds[0] = 10.0
    planned = agent.run_once()
    assert planned[0].at_risk == 2

    source.stations_listed = [STATIONS[0]]
    seconds[0] = 1000.0
    assert agent.run_once()[0].at_risk == 2
    seconds[0] = 10.0 + 3600
    assert agent.run_once()[0].at_risk == 1


class InlineQueue:
    """Runs a job when told to, or refuses it when full.

    Attributes:
        jobs: Queued jobs, not yet run.
        full: Whether to refuse new jobs.
    """

    def __init__(self) -> None:
        """Start empty and open."""
        self.jobs: list[Callable[[], None]] = []
        self.full = False

    def submit(self, task: str, job: Callable[[], None]) -> bool:
        """Queue a job unless full."""
        if self.full:
            return False
        self.jobs.append(job)
        return True


class ListReviews:
    """Keeps written reviews.

    Attributes:
        written: The plan and review of each write.
    """

    def __init__(self) -> None:
        """Start empty."""
        self.written: list[tuple[ZonePlan, PlanReview]] = []

    def write(self, plan: ZonePlan, review: PlanReview) -> bool:
        """Keep a review."""
        self.written.append((plan, review))
        return True


def test_the_plan_is_stored_before_its_review_runs_beside_the_cycle() -> None:
    """The cycle stores the plan with fixed move IDs and only queues the review."""
    source = FakeSource()
    sink = ListSink()
    report = AgentRunReport("a", "one-device", NOW)
    queue = InlineQueue()
    reviews = ListReviews()
    asker = ScriptedAsker(
        {"moves": [{"move": 1, "keep": True, "reason": "Full gives Empty bikes."}]}
    )
    agent = make_agent(source, sink, report)
    agent._reviewer = PlanReviewer(asker, reviews, report)
    agent._queue = queue

    [plan] = agent.run_once()

    assert sink.plans == [plan] and plan.moves[0].move_id is not None
    assert asker.asked == [] and len(queue.jobs) == 1
    queue.jobs.pop()()
    [(reviewed, review)] = reviews.written
    assert reviewed is plan and review.moves[0].reason == "Full gives Empty bikes."
    queue.full = True
    agent.run_once()
    assert report.reviews_not_queued == 1


def test_the_shared_router_marks_each_stored_move_with_its_truck_and_stops() -> None:
    """Live moves go through the replay's router and keep their truck and stop order."""
    sink = ListSink()
    router = TruckRouter(20, 1, 60, 10, 20)
    agent = make_agent(FakeSource(), sink, AgentRunReport("a", "one-device", NOW), router=router)

    plans = agent.run_once()

    move = plans[0].moves[0]
    assert (move.truck, move.pickup_stop, move.drop_stop) == (0, 0, 1)
    assert sink.plans[0].moves[0].truck == 0


def test_a_zone_read_at_quorum_publishes_its_need_and_one_at_one_does_not() -> None:
    """Only a zone read at QUORUM takes part in loans, as only those trade."""
    hour = NOW.replace(minute=0, second=0, microsecond=0)
    healthy, degraded = MemoryLoanStore(), MemoryLoanStore()
    make_agent(
        FakeSource(), ListSink(), AgentRunReport("a", "one-device", NOW),
        loans=TruckLoans(healthy, 1, RunNow()),
    ).run_once()  # fmt: skip
    source = FakeSource()
    source.failing = {"QUORUM"}
    make_agent(
        source, ListSink(), AgentRunReport("a", "one-device", NOW),
        loans=TruckLoans(degraded, 1, RunNow()),
    ).run_once()  # fmt: skip

    assert [need.zone for need in healthy.needs(hour)] == ["downtown"]
    assert degraded.needs(hour) == []


def test_a_borrowed_truck_is_planned_and_routed_live() -> None:
    """With one truck borrowed, the zone plans and routes with two trucks."""
    hour = NOW.replace(minute=0, second=0, microsecond=0)
    store = MemoryLoanStore()
    store.claim(TruckLoan(hour, "west", 0, "downtown", "", "rules", NOW))
    agent = make_agent(
        FakeSource(),
        ListSink(),
        AgentRunReport("a", "one-device", NOW),
        router=TruckRouter(20, 1, 60, 10, 20),
        loans=TruckLoans(store, 1, RunNow()),
    )

    [plan] = agent.run_once()

    assert store.needs(hour)[0].trucks == 2
    assert [move.truck for move in plan.moves] == [0]
