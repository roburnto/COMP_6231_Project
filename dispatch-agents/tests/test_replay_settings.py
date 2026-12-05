"""Tests for ReplaySettings and ReplayReport."""

import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

from bixi_dispatch_agents.domain.policy_result import PolicyResult
from bixi_dispatch_agents.domain.replay_report import ReplayReport
from bixi_dispatch_agents.replay_settings import ReplaySettings

ENV = {
    "CASSANDRA_CONTACT_POINTS": "cassandra-1",
    "REPLAY_START": "2026-08-12T06:00",
    "REPLAY_END": "2026-08-12T10:00",
    "REPLAY_STATE_AT": "2026-11-12T12:00:00Z",
}


def test_local_times_and_defaults() -> None:
    """Times without an offset are Montreal time, and trucks default to the agents' own."""
    settings = ReplaySettings.from_env(ENV)

    assert settings.start_at == datetime(2026, 8, 12, 10, tzinfo=UTC)
    assert settings.end_at == datetime(2026, 8, 12, 14, tzinfo=UTC)
    assert settings.state_at == datetime(2026, 11, 12, 12, tzinfo=UTC)
    assert (settings.cycle_minutes, settings.truck_capacity, settings.trucks_per_zone) == (
        10,
        20,
        2,
    )


@pytest.mark.parametrize(
    "change",
    [
        {"REPLAY_START": ""},
        {"REPLAY_END": "2026-08-12T05:00"},
        {"REPLAY_STATE_AT": "yesterday"},
        {"REPLAY_CYCLE_MINUTES": "0"},
    ],
)
def test_rejects_invalid_settings(change: dict[str, str]) -> None:
    """A missing or impossible window stops the job before it reads anything.

    Args:
        change: Values replacing the valid ones.
    """
    with pytest.raises(ValueError):
        ReplaySettings.from_env(ENV | change)


def _result(policy: str, empty: int, full: int, failed: int) -> PolicyResult:
    """Build a policy result.

    Args:
        policy: Its name.
        empty: Empty station-minutes.
        full: Full station-minutes.
        failed: Failed rentals.

    Returns:
        The result.
    """
    return PolicyResult(policy, empty, full, failed, 0, 0, 0, 0, (empty,), (full,))


def test_report_gives_the_share_each_policy_prevented(tmp_path: Path) -> None:
    """Each policy is compared with doing nothing, and the limitation is stated."""
    report = ReplayReport(
        deployment="one-device",
        generated_at=datetime(2026, 11, 30, 18, tzinfo=UTC),
        window_start=datetime(2026, 8, 12, 10, tzinfo=UTC),
        window_end=datetime(2026, 8, 12, 14, tzinfo=UTC),
        state_at=datetime(2026, 11, 12, 12, tzinfo=UTC),
        settings={"cycle_minutes": 10},
        stations=2,
        from_snapshot=1,
        events=10,
        skipped_events=0,
        forecast_sources={"model": 8},
        results=[_result("nothing", 100, 0, 10), _result("agents", 60, 0, 12)],
    )

    path = report.write(tmp_path)
    content = json.loads(path.read_text(encoding="utf-8"))

    assert path.name == "replay-score-20261130T180000Z.json"
    assert content["policies"][1]["prevented"] == {
        "empty_minutes": 0.4,
        "full_minutes": None,
        "failed_trips": -0.2,
    }
    assert "drift" in content["limitations"]


def test_the_reviewed_policy_runs_only_when_asked() -> None:
    """REPLAY_PLAN_REVIEW adds the model-reviewed agents, since it costs tokens."""
    assert not ReplaySettings.from_env(ENV).plan_review
    assert ReplaySettings.from_env(ENV | {"REPLAY_PLAN_REVIEW": "true"}).plan_review


def test_trade_advice_runs_only_when_asked() -> None:
    """REPLAY_TRADE_ADVICE adds the agents with model-picked trades, since it costs tokens."""
    assert not ReplaySettings.from_env(ENV).trade_advice
    assert ReplaySettings.from_env(ENV | {"REPLAY_TRADE_ADVICE": "yes"}).trade_advice


def test_days_replay_the_same_local_hours_on_each_day() -> None:
    """Each day in REPLAY_DAYS gets 06:00 to 10:00 Montreal time, in order and once."""
    settings = ReplaySettings.from_env(ENV | {"REPLAY_DAYS": "2026-08-20, 2026-08-18,2026-08-20"})

    assert settings.windows() == [
        ("", datetime(2026, 8, 18, 10, tzinfo=UTC), datetime(2026, 8, 18, 14, tzinfo=UTC)),
        ("", datetime(2026, 8, 20, 10, tzinfo=UTC), datetime(2026, 8, 20, 14, tzinfo=UTC)),
    ]
    assert ReplaySettings.from_env(ENV).windows() == [
        ("", datetime(2026, 8, 12, 10, tzinfo=UTC), datetime(2026, 8, 12, 14, tzinfo=UTC))
    ]
    with pytest.raises(ValueError):
        ReplaySettings.from_env(ENV | {"REPLAY_DAYS": "August 18"})


def test_days_with_average_forecasts_are_refused_unless_allowed() -> None:
    """A day where any station-hour fell back to the averages is not scored by default."""
    strict = ReplaySettings.from_env(ENV)
    lenient = ReplaySettings.from_env(ENV | {"REPLAY_ALLOW_AVERAGE_FORECASTS": "true"})

    assert strict.accepts({"model": 4324})
    assert not strict.accepts({"model": 4000, "average": 324})
    assert lenient.accepts({"model": 4000, "average": 324})


def test_policies_default_to_all_but_central_and_keep_their_order() -> None:
    """REPLAY_POLICIES picks the policies without a model, and central runs only when named."""
    assert ReplaySettings.from_env(ENV).policies == ("nothing", "greedy", "bixi-priority", "agents")
    named = ReplaySettings.from_env(ENV | {"REPLAY_POLICIES": "central,greedy"})
    assert named.policies == ("greedy", "central")
    chosen = ReplaySettings.from_env(ENV | {"REPLAY_POLICIES": "agents, nothing"})
    assert chosen.policies == ("nothing", "agents")


def test_unknown_policies_are_refused() -> None:
    """A misspelt policy fails at start, instead of silently running fewer."""
    with pytest.raises(ValueError, match="greedi"):
        ReplaySettings.from_env(ENV | {"REPLAY_POLICIES": "greedi"})


def test_window_groups_replay_their_own_hours_on_their_own_days() -> None:
    """REPLAY_WINDOWS names groups, each with its local hours and days, in that order."""
    settings = ReplaySettings.from_env(
        ENV
        | {
            "REPLAY_DAYS": "2026-08-18",
            "REPLAY_WINDOWS": (
                "mornings@06:00-10:00@2026-08-20; nights@19:00-23:59@2026-07-09,2026-07-02"
            ),
        }
    )

    assert settings.windows() == [
        ("mornings", datetime(2026, 8, 20, 10, tzinfo=UTC), datetime(2026, 8, 20, 14, tzinfo=UTC)),
        ("nights", datetime(2026, 7, 2, 23, tzinfo=UTC), datetime(2026, 7, 3, 3, 59, tzinfo=UTC)),
        ("nights", datetime(2026, 7, 9, 23, tzinfo=UTC), datetime(2026, 7, 10, 3, 59, tzinfo=UTC)),
    ]
    for bad in ("nights@19:00@2026-07-02", "nights@23:00-01:00@2026-07-02", "a@06:00-07:00@"):
        with pytest.raises(ValueError):
            ReplaySettings.from_env(ENV | {"REPLAY_WINDOWS": bad})
    with pytest.raises(ValueError):
        ReplaySettings.from_env(
            ENV | {"REPLAY_WINDOWS": "a@06:00-07:00@2026-07-02;a@08:00-09:00@2026-07-02"}
        )


def test_zone_alerts_are_off_unless_asked_and_chaining_matches_live() -> None:
    """The orchestrated agents cost tokens, so they wait to be asked, and trucks chain as live."""
    settings = ReplaySettings.from_env(ENV)
    assert not settings.zone_alerts
    assert settings.moves_per_truck == 3
    single = ReplaySettings.from_env(
        ENV | {"REPLAY_ZONE_ALERTS": "true", "AGENT_MOVES_PER_TRUCK": "1"}
    )
    assert single.zone_alerts
    assert single.moves_per_truck == 1


def test_truck_loans_run_only_when_named_or_asked() -> None:
    """The rules' loans run only when named, and the model's only with REPLAY_LOAN_ADVICE."""
    settings = ReplaySettings.from_env(ENV)
    assert "agents-loans" not in settings.policies
    assert not settings.loan_advice
    named = ReplaySettings.from_env(
        ENV | {"REPLAY_POLICIES": "agents-loans,agents", "REPLAY_LOAN_ADVICE": "true"}
    )
    assert named.policies == ("agents", "agents-loans")
    assert named.loan_advice


def test_hold_back_runs_only_when_named_and_the_model_bids_only_when_asked() -> None:
    """agents-holdback runs only when named, and agents-ai-bids only with REPLAY_BID_ADVICE."""
    settings = ReplaySettings.from_env(ENV)
    assert "agents-holdback" not in settings.policies
    assert not settings.bid_advice
    assert settings.bid_hold_back_percent == 50
    named = ReplaySettings.from_env(
        ENV
        | {
            "REPLAY_POLICIES": "agents-holdback,agents",
            "REPLAY_BID_ADVICE": "true",
            "AGENT_BID_HOLD_BACK_PERCENT": "25",
        }
    )
    assert named.policies == ("agents", "agents-holdback")
    assert named.bid_advice
    assert named.bid_hold_back_percent == 25


def test_live_policy_runs_only_when_asked() -> None:
    """agents-live costs tokens, so it waits for REPLAY_LIVE."""
    assert not ReplaySettings.from_env(ENV).live
    assert ReplaySettings.from_env(ENV | {"REPLAY_LIVE": "true"}).live
