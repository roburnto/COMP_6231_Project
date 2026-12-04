"""Tests that the replay's agents-live policy runs every live model role together."""

from collections.abc import Mapping, Sequence
from datetime import UTC, datetime

from bixi_common.domain.station import Station

from bixi_dispatch_agents.__main__ import _replay_window
from bixi_dispatch_agents.domain.model_choice import ModelChoice
from bixi_dispatch_agents.domain.replay_input import ReplayInput
from bixi_dispatch_agents.replay_settings import ReplaySettings

NOW = datetime(2026, 7, 2, 23, 20, tzinfo=UTC)


class FirstOptionAsker:
    """Picks the first option and gives no review, recording the task of each question.

    Attributes:
        tasks: The task of each question, in order.
    """

    label = "hosted:test"

    def __init__(self) -> None:
        """Start with no questions."""
        self.tasks: list[str] = []

    def ask(self, task: str, instructions: str, facts: Mapping, schema: Mapping) -> None:
        """Record the question and leave the decision to the rules."""
        self.tasks.append(task)

    def choose(
        self, task: str, instructions: str, facts: Mapping, options: Sequence
    ) -> ModelChoice:
        """Record the question and pick the first option."""
        self.tasks.append(task)
        return ModelChoice(options[0].option_id, "first option", self.label)


def test_the_replay_runs_every_live_model_role_in_one_policy() -> None:
    """With REPLAY_LIVE, agents-live runs beside the agents and asks the model as live does."""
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
        "REPLAY_POLICIES": "agents",
        "REPLAY_LIVE": "true",
        "AGENT_TRUCKS_PER_ZONE": "2",
    }
    asker = FirstOptionAsker()

    report = _replay_window(
        ReplaySettings.from_env(env),
        replay,
        NOW,
        NOW,
        (),
        (asker, None, None),  # type: ignore[arg-type]
    )

    by_policy = {r.policy: r for r in report.results}
    assert list(by_policy) == ["agents", "agents-live"]
    live = by_policy["agents-live"]
    assert live.zone_alerts is not None
    assert "plan_review" in asker.tasks
    assert "loan" in asker.tasks
    assert live.decisions["loan"][0]["model"] == "hosted:test"
    advice = report.to_dict()["live_advice"]
    assert set(advice) == {"plan_review", "contract_net"}
    assert "traded_moves" not in advice["contract_net"]


def test_the_live_policy_asks_the_bidding_zone_for_its_offers() -> None:
    """In agents-live, a zone with spare bikes in reach of a call asks the model what to offer."""
    stations = tuple(
        Station(f"d{i}", f"D{i}", "Ville-Marie", 45.50 + i * 0.001, -73.57) for i in range(6)
    ) + (Station("p", "P", "Le Plateau-Mont-Royal", 45.51, -73.57),)
    # Downtown has more stations at risk than its trucks serve, and the Plateau has bikes spare.
    start = {f"d{i}": (0, 20) if i < 3 else (19, 1) for i in range(6)} | {"p": (19, 1)}
    replay = ReplayInput(
        start_at=NOW,
        minutes=30,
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
        "REPLAY_END": "2026-07-02T19:50",
        "REPLAY_STATE_AT": "2026-07-02T19:00",
        "REPLAY_POLICIES": "agents",
        "REPLAY_LIVE": "true",
    }
    asker = FirstOptionAsker()

    report = _replay_window(
        ReplaySettings.from_env(env),
        replay,
        NOW,
        NOW,
        (),
        (asker, None, None),  # type: ignore[arg-type]
    )

    assert "bid" in asker.tasks
    # The model declined every offer here, so the rule limited each bid, and the report says so.
    bids = report.to_dict()["live_advice"]["contract_net"]
    assert bids["bids_by_model"] == 0
    assert bids["bids"] == bids["bids_by_rules"] > 0
