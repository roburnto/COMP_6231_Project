"""Tests for ModelComparison and its report, with scripted models."""

import json
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

from bixi_common.domain.station import Station
from bixi_common.domain.station_status import StationStatus

from bixi_dispatch_agents.domain.model_comparison_report import ModelComparisonReport
from bixi_dispatch_agents.domain.sensed_suspects import SensedSuspects
from bixi_dispatch_agents.domain.suspect import NO_ACTIVITY, Suspect
from bixi_dispatch_agents.domain.tool_call import ToolCall
from bixi_dispatch_agents.ports.model_unavailable_error import ModelUnavailableError
from bixi_dispatch_agents.services.anomaly_investigator import AnomalyInvestigator
from bixi_dispatch_agents.services.model_comparison import ModelComparison
from bixi_dispatch_agents.services.station_tools import StationTools
from fake_anomaly_store import FakeAnomalyStore
from scripted_model import ScriptedModel

NOW = datetime(2026, 11, 13, 20, 0, tzinfo=UTC)
STATIONS = {
    "s1": Station("s1", "One", "Ville-Marie", 45.5, -73.57),
    "s2": Station("s2", "Two", "Ville-Marie", 45.501, -73.57),
}
STATUS = StationStatus(0, 0, True, True, True, NOW - timedelta(hours=5))
SUSPECTS = tuple(
    Suspect(station, STATUS, NO_ACTIVITY, "No report for 5.0 h while trips are forecast.")
    for station in STATIONS.values()
)


def _sensed() -> SensedSuspects:
    """Build two suspects with tools over their state.

    Returns:
        The sensed suspects.
    """
    store = FakeAnomalyStore(statuses={"s1": STATUS, "s2": STATUS})
    tools = StationTools(store, STATIONS, store.statuses, [], NOW, NOW, "QUORUM")
    return SensedSuspects(date(2026, 11, 13), "QUORUM", SUSPECTS, tools)


def _report(kind: str) -> list[ToolCall]:
    """Script one model reply that reports a verdict.

    Args:
        kind: The verdict.

    Returns:
        The reply.
    """
    return [ToolCall("report_anomaly", {"kind": kind, "reason": f"Looks {kind}."})]


def test_every_model_sees_every_suspect_and_a_dead_model_stops_early() -> None:
    """Each model judges the same suspects, and one that stops answering is not asked again."""
    confirms = ScriptedModel(_report(NO_ACTIVITY), _report(NO_ACTIVITY))
    clears = ScriptedModel(_report("normal"), _report(NO_ACTIVITY))
    dead = ScriptedModel(ModelUnavailableError("down"), _report("normal"))
    investigator = AnomalyInvestigator(max_steps=3, clock=lambda: NOW)

    results = ModelComparison(investigator, [("a", confirms), ("b", clears), ("dead", dead)]).run(
        _sensed(), limit=5
    )

    assert [r.kinds() for r in results] == [
        [NO_ACTIVITY, NO_ACTIVITY],
        ["normal", NO_ACTIVITY],
        [None],
    ]
    assert results[2].failed


class BrokenModel:
    """A client that fails in a way the investigator does not expect."""

    def chat(self, *args: object, **kwargs: object) -> None:
        """Fail.

        Args:
            *args: Ignored.
            **kwargs: Ignored.

        Raises:
            RuntimeError: Always.
        """
        raise RuntimeError("provider bug")


def test_an_unexpected_fault_marks_the_model_failed_and_the_rest_still_run() -> None:
    """A model that crashes stops early, and the models after it are still compared."""
    investigator = AnomalyInvestigator(max_steps=3, clock=lambda: NOW)
    after = ScriptedModel(_report(NO_ACTIVITY), _report(NO_ACTIVITY))

    results = ModelComparison(investigator, [("broken", BrokenModel()), ("after", after)]).run(
        _sensed(), limit=2
    )

    assert results[0].failed and results[0].investigations == []
    assert results[1].kinds() == [NO_ACTIVITY, NO_ACTIVITY]


def test_report_gives_cost_speed_and_agreement(tmp_path: Path) -> None:
    """The report sets each model against the majority and the rule, and stores nothing."""
    investigator = AnomalyInvestigator(max_steps=3, clock=lambda: NOW)
    models = [
        ("a", ScriptedModel(_report(NO_ACTIVITY), _report(NO_ACTIVITY))),
        ("b", ScriptedModel(_report(NO_ACTIVITY), _report(NO_ACTIVITY))),
        ("c", ScriptedModel(_report("normal"), _report("stuck_report"))),
    ]
    results = ModelComparison(investigator, models).run(_sensed(), limit=2)
    report = ModelComparisonReport("one-device", NOW, "QUORUM", SUSPECTS, results)

    content = json.loads(report.write(tmp_path).read_text(encoding="utf-8"))

    by_model = {m["model"]: m for m in content["models"]}
    assert by_model["a"]["agrees_on_anomaly"] == 1.0 and by_model["a"]["agrees_on_kind"] == 1.0
    # c clears s1 against the majority, and calls s2 an anomaly of another kind.
    assert by_model["c"]["agrees_on_anomaly"] == 0.5
    assert by_model["c"]["agrees_on_kind"] == 0.0
    assert by_model["c"]["confirms_rule"] == 0.0
    assert by_model["c"]["cleared"] == 1 and by_model["c"]["anomalies"] == 1
    assert by_model["a"]["requests"] == 2 and by_model["a"]["tokens_per_suspect"] > 0
    assert [s["station_id"] for s in content["suspects"]] == ["s1", "s2"]
