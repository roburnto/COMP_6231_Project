"""Tests for PlanReviewer and CassandraReviewSink."""

import uuid
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any

from bixi_common.domain.demand_forecast import DemandForecast
from bixi_common.domain.station import Station
from bixi_common.domain.station_status import StationStatus

from bixi_dispatch_agents.adapters.cassandra_review_sink import CassandraReviewSink
from bixi_dispatch_agents.domain.agent_run_report import AgentRunReport
from bixi_dispatch_agents.domain.planned_move import PlannedMove
from bixi_dispatch_agents.domain.zone_plan import ZonePlan
from bixi_dispatch_agents.services.plan_reviewer import PlanReviewer
from scripted_asker import ScriptedAsker

NOW = datetime(2026, 11, 13, 20, 41, 7, tzinfo=UTC)
STATIONS = {
    s.station_id: s
    for s in (
        Station("a", "Atwater", None),
        Station("b", "Berri", None),
        Station("c", "Cote", None),
    )
}
STATUSES = {
    "a": StationStatus(18, 2, True, True, True, None),
    "b": StationStatus(1, 19, True, True, True, None),
    "c": StationStatus(2, 18, True, True, True, None),
}
FORECASTS = {"b": DemandForecast(departures=6.0, arrivals=1.0)}
MOVES = (
    PlannedMove("a", "b", 8, 900, "Berri runs out of bikes", uuid.uuid4()),
    PlannedMove("a", "c", 5, 1200, "Cote runs out of bikes", uuid.uuid4()),
)


def plan() -> ZonePlan:
    """Build a stored plan with two moves.

    Returns:
        The plan.
    """
    return ZonePlan("downtown", NOW, "QUORUM", False, MOVES, at_risk=2)


def answer(*items: tuple[int, bool]) -> dict[str, Any]:
    """Build a model answer.

    Args:
        *items: (move number, keep) in the model's order.

    Returns:
        The answer data.
    """
    return {"moves": [{"move": n, "keep": k, "reason": f"Move {n}  checked."} for n, k in items]}


def test_the_model_reorders_and_drops_only_the_solver_moves() -> None:
    """The kept moves run in the model's order, and each move gets its reason."""
    report = AgentRunReport("a", "one-device", NOW)
    asker = ScriptedAsker(answer((2, True), (1, False)))
    reviewer = PlanReviewer(asker, report=report)

    review = reviewer.review_and_store(plan(), STATIONS, STATUSES, FORECASTS)

    assert review is not None and review.model == "gemini via openrouter.ai"
    assert [(m.verdict, m.rank) for m in review.moves] == [("drop", None), ("keep", 1)]
    assert review.moves[0].reason == "Move 1 checked."
    assert PlanReviewer.apply(MOVES, review) == [MOVES[1]]
    task, facts = asker.asked[0]
    assert task == "plan_review"
    assert facts["moves"][0]["to"] == {
        "name": "Berri",
        "bikes": 1,
        "docks": 19,
        "forecast_departures": 6.0,
        "forecast_arrivals": 1.0,
        "minutes_until_empty": 12,
        "minutes_until_full": None,
    }
    assert (report.plan_reviews, report.review_dropped_moves) == (1, 1)


def test_an_answer_that_misses_or_invents_a_move_leaves_the_plan_to_the_rules() -> None:
    """A missing, repeated or unknown move number is rejected, and the solver's order stands."""
    report = AgentRunReport("a", "one-device", NOW)
    asker = ScriptedAsker(
        answer((1, True)), answer((1, True), (3, True)), answer((1, True), (1, False))
    )
    reviewer = PlanReviewer(asker, report=report)

    reviews = [reviewer.review("downtown", MOVES, STATIONS, STATUSES, {}) for _ in range(3)]

    for review in reviews:
        assert review is not None and review.model == "rules"
        assert PlanReviewer.apply(MOVES, review) == list(MOVES)
    assert reviews[0].moves[1].reason.startswith("No model answered, so the solver's order")
    assert reviews[0].moves[1].reason.endswith("Cote runs out of bikes")
    assert report.reviews_invalid == 3


def test_a_failed_model_is_marked_rules_and_asked_again_next_time() -> None:
    """With no model answering, the rules decide and the next plan asks again."""
    report = AgentRunReport("a", "one-device", NOW)
    asker = ScriptedAsker(None, answer((1, True), (2, True)))
    reviewer = PlanReviewer(asker, report=report)

    first = reviewer.review("downtown", MOVES, STATIONS, STATUSES, {})
    second = reviewer.review("downtown", MOVES, STATIONS, STATUSES, {})

    assert first is not None and first.model == "rules"
    assert second is not None and second.model == "gemini via openrouter.ai"
    assert (report.reviews_failed, report.plan_reviews) == (1, 1)


def test_the_same_moves_reuse_the_last_review_without_asking() -> None:
    """A repeated plan copies the review, and a changed plan asks again."""
    report = AgentRunReport("a", "one-device", NOW)
    asker = ScriptedAsker(answer((1, True), (2, True)), answer((1, True)))
    reviewer = PlanReviewer(asker, report=report)

    reviewer.review("downtown", MOVES, STATIONS, STATUSES, {})
    again = reviewer.review("downtown", MOVES, STATIONS, STATUSES, {})
    changed = reviewer.review("downtown", MOVES[:1], STATIONS, STATUSES, {})

    assert again is not None and again.reused
    assert changed is not None and not changed.reused
    assert len(asker.asked) == 2 and report.reviews_reused == 1
    assert reviewer.review("downtown", (), STATIONS, STATUSES, {}) is None


class FakeSession:
    """Prepares a statement as its CQL text."""

    def prepare(self, cql: str) -> str:
        """Return the CQL itself."""
        return cql


class FailingQuorumReader:
    """Fails every write at QUORUM and records each write.

    Attributes:
        writes: The level and bound values of every write.
    """

    def __init__(self) -> None:
        """Start with no writes."""
        self.writes: list[tuple[str, tuple[Any, ...]]] = []

    def run_each(self, statement: str, rows: list, operation: str, level: str) -> list[Any]:
        """Record the writes, failing them at QUORUM."""
        self.writes.extend((level, row) for row in rows)
        return [None if level == "QUORUM" else SimpleNamespace() for _ in rows]


def test_the_sink_falls_back_to_one_and_stores_the_level() -> None:
    """A review that cannot reach a quorum is written at ONE, and says so."""
    reader = FailingQuorumReader()
    sink = CassandraReviewSink(FakeSession(), reader, clock=lambda: NOW)
    review = PlanReviewer(ScriptedAsker(answer((2, True), (1, True)))).review(
        "downtown", MOVES, STATIONS, STATUSES, {}
    )
    assert review is not None

    assert sink.write(plan(), review)

    assert [level for level, _ in reader.writes] == ["QUORUM", "QUORUM", "ONE", "ONE"]
    verdict, rank, _, model, _, level, zone, _, _, move_id = reader.writes[-1][1]
    assert (verdict, rank, model, level, zone) == (
        "keep",
        1,
        "gemini via openrouter.ai",
        "ONE",
        "downtown",
    )
    assert move_id == MOVES[1].move_id


def test_the_model_sees_the_zones_truck_trips_and_the_scoring_goals() -> None:
    """The trips the zone can start this cycle go with the moves, and none are sent unknown."""
    asker = ScriptedAsker(answer((1, True), (2, True)), answer((1, True), (2, True)))

    PlanReviewer(asker).review("downtown", MOVES, STATIONS, STATUSES, FORECASTS, trips=2)
    PlanReviewer(asker).review("downtown", MOVES, STATIONS, STATUSES, FORECASTS)

    assert asker.asked[0][1]["truck_trips_this_cycle"] == 2
    assert "truck_trips_this_cycle" not in asker.asked[1][1]
