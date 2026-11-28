"""Tests for AnomalyAgent with in-memory stand-ins."""

import threading
from collections.abc import Mapping
from datetime import UTC, datetime, timedelta

from bixi_common.domain.node_record import NodeRecord
from bixi_common.domain.station import Station
from bixi_common.domain.station_status import StationStatus

from bixi_dispatch_agents.domain.agent_run_report import AgentRunReport
from bixi_dispatch_agents.domain.tool_call import ToolCall
from bixi_dispatch_agents.services.anomaly_agent import AnomalyAgent
from bixi_dispatch_agents.services.anomaly_investigator import AnomalyInvestigator
from bixi_dispatch_agents.services.suspect_finder import SuspectFinder
from fake_anomaly_store import FakeAnomalyStore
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
) -> AnomalyAgent:
    """Build an agent holding the role on node-1."""
    active = threading.Event()
    active.set()
    return AnomalyAgent(
        store,
        FakeSource(),
        FakeRegistry(nodes),
        SuspectFinder(24, 3, 4, 3),
        AnomalyInvestigator(4, clock=lambda: NOW),
        lambda url: models[url],
        report,
        active,
        "node-1",
        60,
        NOW,
        clock=lambda: NOW,
    )


def _node(node_id: str, url: str | None) -> NodeRecord:
    """Build a registry entry, offering a model at url if given."""
    capabilities = {} if url is None else {"llm_url": url}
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


def test_does_nothing_without_the_role() -> None:
    """The loop runs no cycle while the role is held elsewhere."""
    report = AgentRunReport("node-1", "one-device", NOW)
    agent = _agent(_store(), [], {}, report)
    agent._active.clear()
    stop = threading.Event()
    stop.set()

    agent.run(stop)

    assert report.anomaly_cycles == 0
