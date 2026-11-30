"""Tests for AnomalyInvestigator with a scripted model."""

import json
from datetime import UTC, datetime, timedelta

from bixi_common.domain.demand_forecast import DemandForecast
from bixi_common.domain.station import Station
from bixi_common.domain.station_status import StationStatus

from bixi_dispatch_agents.domain.suspect import NO_ACTIVITY, Suspect
from bixi_dispatch_agents.domain.tool_call import ToolCall
from bixi_dispatch_agents.ports.model_unavailable_error import ModelUnavailableError
from bixi_dispatch_agents.services.anomaly_investigator import AnomalyInvestigator
from bixi_dispatch_agents.services.station_tools import StationTools
from fake_anomaly_store import FakeAnomalyStore
from scripted_model import ScriptedModel

NOW = datetime(2026, 11, 13, 20, 0, tzinfo=UTC)
STATION = Station("s1", "Main", "Ville-Marie", 45.5, -73.57)
NEIGHBOUR = Station("s2", "Next", "Ville-Marie", 45.501, -73.57)
STATUS = StationStatus(0, 0, True, True, True, NOW - timedelta(hours=5))
SUSPECT = Suspect(STATION, STATUS, NO_ACTIVITY, "No report for 5.0 h while 6.0 trips are forecast.")


def _tools(store: FakeAnomalyStore) -> StationTools:
    """Build the tools over two stations."""
    stations = {"s1": STATION, "s2": NEIGHBOUR}
    store.statuses = {"s1": STATUS, "s2": StationStatus(4, 6, True, True, True, NOW)}
    return StationTools(store, stations, store.statuses, [], NOW, NOW, "QUORUM")


def _investigator() -> AnomalyInvestigator:
    """Build an investigator allowing four steps."""
    return AnomalyInvestigator(max_steps=4, clock=lambda: NOW)


def test_model_uses_tools_then_reports() -> None:
    """Tool results go back to the model, and its report is the verdict."""
    store = FakeAnomalyStore(forecast_hours={"s1": [(NOW, DemandForecast(4, 2))]})
    model = ScriptedModel(
        [ToolCall("get_forecast", {"station_id": "s1"})],
        [ToolCall("report_anomaly", {"kind": "no_activity", "reason": "Silent while busy."})],
    )

    result = _investigator().investigate(SUSPECT, _tools(store), [("m", model)])

    assert result.report.kind == "no_activity" and result.report.llm
    assert result.report.reason == "Silent while busy." and result.report.model == "m"
    assert result.tool_calls == 2 and result.tool_errors == 0
    assert result.prompt_tokens == 200 and result.model_ms == [50.0, 50.0]
    tool_message = model.seen[1][-1]
    assert tool_message["role"] == "tool"
    assert json.loads(tool_message["content"])["forecast"][0]["departures"] == 4


def test_invalid_call_returns_a_tool_error_and_the_loop_continues() -> None:
    """A call breaking the schema is answered with an error, not run."""
    model = ScriptedModel(
        [ToolCall("get_forecast", {"station": "s1"})],
        [ToolCall("report_anomaly", {"kind": "normal", "reason": "Just quiet."})],
    )

    result = _investigator().investigate(SUSPECT, _tools(FakeAnomalyStore()), [("m", model)])

    assert result.tool_errors == 1
    assert "missing required" in model.seen[1][-1]["content"]
    assert result.report.kind == "normal" and not result.report.is_anomaly


def test_unknown_station_is_a_tool_error() -> None:
    """The model cannot read a station that does not exist."""
    model = ScriptedModel(
        [ToolCall("get_neighbours", {"station_id": "nope"})],
        [ToolCall("report_anomaly", {"kind": "no_activity", "reason": "x"})],
    )

    result = _investigator().investigate(SUSPECT, _tools(FakeAnomalyStore()), [("m", model)])

    assert result.tool_errors == 1 and "unknown station" in model.seen[1][-1]["content"]


def test_without_a_model_the_rule_decides() -> None:
    """With no model reachable, the rule's own verdict is reported."""
    result = _investigator().investigate(SUSPECT, _tools(FakeAnomalyStore()), [])

    assert result.model_unavailable and not result.report.llm
    assert result.report.kind == NO_ACTIVITY and result.report.reason == SUSPECT.detail


def test_model_failure_falls_back_to_the_rule() -> None:
    """A model that stops answering mid-investigation leaves the verdict to the rule."""
    model = ScriptedModel([ToolCall("get_alerts", {})], ModelUnavailableError("timed out"))

    result = _investigator().investigate(SUSPECT, _tools(FakeAnomalyStore()), [("m", model)])

    assert result.model_unavailable and not result.report.llm and result.tool_calls == 1
    assert result.failed_models == ["m"]


def test_a_failed_model_hands_the_suspect_to_the_next_one() -> None:
    """When the first model fails, the next one investigates from the start and decides."""
    local = ScriptedModel(ModelUnavailableError("refused"))
    hosted = ScriptedModel(
        [ToolCall("report_anomaly", {"kind": "no_activity", "reason": "Dead."}, "c1")]
    )

    result = _investigator().investigate(
        SUSPECT, _tools(FakeAnomalyStore()), [("local", local), ("hosted", hosted)]
    )

    assert not result.model_unavailable and result.failed_models == ["local"]
    assert result.report.model == "hosted" and result.report.llm
    assert [m["role"] for m in hosted.seen[0]] == ["system", "user"]


def test_tool_results_carry_the_call_id() -> None:
    """Each tool result names the call it answers, as OpenAI-style APIs require."""
    model = ScriptedModel(
        [ToolCall("get_alerts", {}, "call-7")],
        [ToolCall("report_anomaly", {"kind": "normal", "reason": "Fine."})],
    )

    _investigator().investigate(SUSPECT, _tools(FakeAnomalyStore()), [("m", model)])

    assistant, tool = model.seen[1][-2:]
    assert assistant["tool_calls"][0]["id"] == "call-7"
    assert tool["tool_call_id"] == "call-7"


def test_running_out_of_steps_falls_back_to_the_rule() -> None:
    """A model that never reports is cut off after the step limit."""
    model = ScriptedModel([], [], [], [])

    result = _investigator().investigate(SUSPECT, _tools(FakeAnomalyStore()), [("m", model)])

    assert result.no_verdict and not result.report.llm
    assert result.report.reason.startswith("The model gave no verdict")
    assert len(model.seen) == 4


def test_neighbours_list_nearby_and_linked_stations() -> None:
    """The neighbour tool returns stations within 500 m and trip destinations."""
    store = FakeAnomalyStore(trips={"s1": [("s2", 1.5), ("ghost", 9.0)]})
    tools = _tools(store)

    result = tools.run("get_neighbours", {"station_id": "s1"})

    assert [n["station_id"] for n in result["nearby"]] == ["s2"]
    assert result["nearby"][0]["distance_m"] == 111
    assert result["linked_by_trips"] == [{**tools.summary("s2"), "avg_trips_per_hour": 1.5}]
