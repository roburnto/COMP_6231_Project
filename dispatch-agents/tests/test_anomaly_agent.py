"""Tests for AnomalyAgent with in-memory stand-ins."""

import threading
from collections.abc import Mapping
from datetime import UTC, datetime, timedelta

from bixi_common.domain.node_record import NodeRecord
from bixi_common.domain.station import Station
from bixi_common.domain.station_status import StationStatus

from bixi_dispatch_agents.domain.agent_run_report import AgentRunReport
from bixi_dispatch_agents.domain.model_offer import HOSTED, LOCAL, OPENAI_API, ModelOffer
from bixi_dispatch_agents.domain.tool_call import ToolCall
from bixi_dispatch_agents.ports.model_unavailable_error import ModelUnavailableError
from bixi_dispatch_agents.services.anomaly_agent import AnomalyAgent
from bixi_dispatch_agents.services.anomaly_investigator import AnomalyInvestigator
from bixi_dispatch_agents.services.suspect_claims import SuspectClaims
from bixi_dispatch_agents.services.suspect_finder import SuspectFinder
from fake_anomaly_store import FakeAnomalyStore
from memory_leases import MemoryLeases
from scripted_model import ScriptedModel

NOW = datetime(2026, 11, 13, 20, 0, tzinfo=UTC)
STATIONS = [
    Station("stuck", "Stuck", "Ville-Marie", 45.50, -73.57),
    Station("fine", "Fine", "Ville-Marie", 45.51, -73.57),
]


class FakeSource:
    """Serves the stations."""

    def stations(self, consistency: str) -> list[Station]:
        """Return every station."""
        return list(STATIONS)


class FakeRegistry:
    """Lists fixed nodes."""

    def __init__(self, nodes: list[NodeRecord]) -> None:
        """Initialize the registry with its nodes."""
        self._nodes = nodes

    def nodes(self) -> list[NodeRecord]:
        """Return the nodes."""
        return list(self._nodes)

    def announce(
        self, node_id: str, role: str, capabilities: Mapping[str, str], ttl_seconds: int
    ) -> bool:
        """Accept an announcement."""
        return True


def _store(**overrides: object) -> FakeAnomalyStore:
    """Build a store where one station has been silent for 30 hours."""
    store = FakeAnomalyStore(
        statuses={
            "stuck": StationStatus(3, 7, True, True, True, NOW - timedelta(hours=30)),
            "fine": StationStatus(3, 7, True, True, True, NOW),
        }
    )
    for name, value in overrides.items():
        setattr(store, name, value)
    return store


def _agent(
    store: FakeAnomalyStore,
    nodes: list[NodeRecord],
    models: dict[str, ScriptedModel],
    report: AgentRunReport,
    hosted: ModelOffer | None = None,
    order: tuple[str, ...] = (LOCAL, HOSTED),
    claims: SuspectClaims | None = None,
) -> AnomalyAgent:
    """Build an active agent on node-1, with clients looked up by URL."""
    active = threading.Event()
    active.set()
    return AnomalyAgent(
        store,
        FakeSource(),
        FakeRegistry(nodes),
        SuspectFinder(24, 3, 4, 3),
        AnomalyInvestigator(4, clock=lambda: NOW),
        lambda offer: models[offer.url],
        report,
        active,
        "node-1",
        60,
        NOW,
        hosted=hosted,
        order=order,
        clock=lambda: NOW,
        claims=claims,
    )


def _node(node_id: str, url: str | None) -> NodeRecord:
    """Build a registry entry, offering a model at url if given."""
    capabilities = {} if url is None else {"llm_url": url, "llm_model": "qwen2.5:3b"}
    return NodeRecord(node_id, frozenset({"dispatch-agent"}), capabilities, NOW)


def test_prefers_its_own_nodes_model_and_stores_the_verdict() -> None:
    """The model on this node is used over another node's, and its anomaly is stored."""
    report = AgentRunReport("node-1", "one-device", NOW)
    own = ScriptedModel(
        [ToolCall("report_anomaly", {"kind": "stuck_report", "reason": "No reports for a day."})]
    )
    store = _store()
    agent = _agent(
        store,
        [_node("node-2", "http://b"), _node("node-1", "http://a")],
        {"http://a": own, "http://b": ScriptedModel()},
        report,
    )

    assert agent.run_once() == 1

    [(verdict, level)] = store.written
    assert verdict.station_id == "stuck" and verdict.llm and level == "QUORUM"
    assert report.anomalies_by_model == 1 and report.suspects == 1


def test_without_any_model_the_rules_report() -> None:
    """With no model in the registry, the suspect is reported by the rules alone."""
    report = AgentRunReport("node-1", "one-device", NOW)
    store = _store()

    _agent(store, [_node("node-1", None)], {}, report).run_once()

    [(verdict, _)] = store.written
    assert not verdict.llm and verdict.kind == "stuck_report"
    assert report.anomalies_by_rules == 1 and report.model_unavailable == 1


def test_falls_back_to_one_and_skips_reported_stations() -> None:
    """Without quorum it reads at ONE, and a station already reported today is skipped."""
    report = AgentRunReport("node-1", "one-device", NOW)
    store = _store(failing={"QUORUM"})
    agent = _agent(store, [], {}, report)

    agent.run_once()
    agent.run_once()

    assert [level for _, level in store.written] == ["ONE"]
    assert report.anomaly_cycles == 2


def test_cleared_suspect_is_not_stored_or_asked_again_today() -> None:
    """A suspect the model judges normal is not written, and not investigated again."""
    report = AgentRunReport("node-1", "one-device", NOW)
    model = ScriptedModel([ToolCall("report_anomaly", {"kind": "normal", "reason": "Quiet."})])
    store = _store()
    agent = _agent(store, [_node("node-1", "http://a")], {"http://a": model}, report)

    agent.run_once()
    agent.run_once()

    assert store.written == [] and report.cleared == 1 and report.suspects == 1


def test_agents_sharing_claims_investigate_each_suspect_once() -> None:
    """Two agents find the same suspect, and only the one that claims it investigates it."""
    leases = MemoryLeases(lambda: NOW)
    store = _store()
    reports = [AgentRunReport(name, "one-device", NOW) for name in ("one", "two")]
    agents = [
        _agent(store, [], {}, report, claims=SuspectClaims(leases, report.agent_id, 600))
        for report in reports
    ]

    for agent in agents:
        agent.run_once()

    assert [verdict.station_id for verdict, _ in store.written] == ["stuck"]
    assert [report.suspects for report in reports] == [1, 0]
    # The finished suspect stays claimed, so the first agent does not take it again either.
    agents[0].run_once()
    assert len(store.written) == 1


def test_does_nothing_while_inactive() -> None:
    """The loop runs no cycle while the agent is not active."""
    report = AgentRunReport("node-1", "one-device", NOW)
    agent = _agent(_store(), [], {}, report)
    agent._active.clear()
    stop = threading.Event()
    stop.set()

    agent.run(stop)

    assert report.anomaly_cycles == 0


HOSTED_OFFER = ModelOffer(HOSTED, "openrouter.ai", OPENAI_API, "https://hosted", "some/model")


def test_candidates_put_own_local_model_first_then_others_then_hosted() -> None:
    """Local models come first, this node's own ahead of the rest, then the hosted one."""
    report = AgentRunReport("node-1", "one-device", NOW)
    nodes = [_node("node-3", "http://c"), _node("node-1", "http://a"), _node("node-2", None)]

    agent = _agent(_store(), nodes, {}, report, hosted=HOSTED_OFFER)

    assert [o.label for o in agent.candidates()] == [
        "qwen2.5:3b on node-1",
        "qwen2.5:3b on node-3",
        "some/model via openrouter.ai",
    ]


def test_order_can_put_the_hosted_model_first_or_use_it_alone() -> None:
    """The order setting decides which kind is tried first, and may leave one kind out."""
    report = AgentRunReport("node-1", "one-device", NOW)
    nodes = [_node("node-1", "http://a")]

    first = _agent(_store(), nodes, {}, report, HOSTED_OFFER, (HOSTED, LOCAL)).candidates()
    alone = _agent(_store(), nodes, {}, report, HOSTED_OFFER, (HOSTED,)).candidates()

    assert [o.kind for o in first] == [HOSTED, LOCAL]
    assert alone == [HOSTED_OFFER]


def test_a_failed_model_is_skipped_for_the_rest_of_the_cycle() -> None:
    """After the local model fails, every suspect goes to the hosted one, which is recorded."""
    report = AgentRunReport("node-1", "one-device", NOW)
    silent = StationStatus(3, 7, True, True, True, NOW - timedelta(hours=30))
    fresh = StationStatus(3, 7, True, True, True, NOW)
    store = _store(statuses={"stuck": silent, "fine": silent, "elsewhere": fresh})
    local = ScriptedModel(ModelUnavailableError("refused"))
    verdict = [ToolCall("report_anomaly", {"kind": "stuck_report", "reason": "Silent."})]
    hosted = ScriptedModel(verdict, verdict)
    agent = _agent(
        store,
        [_node("node-1", "http://a")],
        {"http://a": local, "https://hosted": hosted},
        report,
        hosted=HOSTED_OFFER,
    )

    assert agent.run_once() == 2

    assert len(local.seen) == 1 and len(hosted.seen) == 2
    assert {v.model for v, _ in store.written} == {"some/model via openrouter.ai"}
    assert report.verdicts_by_model == {"some/model via openrouter.ai": 2}


def test_sensing_for_a_comparison_keeps_stations_reported_today() -> None:
    """A model comparison sees the same suspects again, even once they are reported."""
    report = AgentRunReport("node-1", "one-device", NOW)
    store = _store()
    agent = _agent(store, [], {}, report)
    agent.run_once()

    assert agent.sense().suspects == ()
    assert [s.station.station_id for s in agent.sense(skip_done=False).suspects] == ["stuck"]
