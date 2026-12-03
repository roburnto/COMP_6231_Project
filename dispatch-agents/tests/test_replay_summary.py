"""Tests for ReplaySummary, which compares policies over several replayed days."""

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

from bixi_dispatch_agents.domain.policy_result import PolicyResult
from bixi_dispatch_agents.domain.replay_report import ReplayReport
from bixi_dispatch_agents.domain.replay_summary import ReplaySummary

DAY = datetime(2026, 8, 18, 10, tzinfo=UTC)


def _result(policy: str, empty: int, failed: int) -> PolicyResult:
    """Build a policy result with no full minutes.

    Args:
        policy: Its name.
        empty: Empty station-minutes.
        failed: Failed rentals.

    Returns:
        The result.
    """
    return PolicyResult(policy, empty, 0, failed, 0, 0, 0, 0, (empty,), (0,))


def _report(day: int, agents_failed: int, greedy_failed: int) -> ReplayReport:
    """Build one day's report.

    Args:
        day: Days after DAY.
        agents_failed: The agents' failed trips.
        greedy_failed: Greedy's failed trips.

    Returns:
        The report.
    """
    start = DAY + timedelta(days=day)
    return ReplayReport(
        deployment="one-device",
        generated_at=start,
        window_start=start,
        window_end=start + timedelta(hours=4),
        state_at=datetime(2026, 11, 11, 11, tzinfo=UTC),
        settings={"cycle_minutes": 10},
        stations=2,
        from_snapshot=2,
        events=100,
        skipped_events=0,
        forecast_sources={"model": 8},
        results=[
            _result("nothing", 100, 50),
            _result("greedy", 80, greedy_failed),
            _result("agents", 90, agents_failed),
        ],
    )


def test_summary_gives_spread_over_days_and_paired_differences(tmp_path: Path) -> None:
    """Means and spreads are over days, and a comparison counts the days each side won."""
    summary = ReplaySummary(
        deployment="one-device",
        generated_at=datetime(2026, 12, 4, tzinfo=UTC),
        reports=[_report(0, 40, 44), _report(1, 42, 44), _report(2, 46, 44)],
        reports_written=["a.json", "b.json", "c.json"],
    )

    path = summary.write(tmp_path)
    content = json.loads(path.read_text(encoding="utf-8"))

    assert path.name == "replay-summary-20261204T000000Z.json"
    assert [day["report"] for day in content["days"]] == ["a.json", "b.json", "c.json"]
    assert content["policies"]["agents"]["failed_trips"] == {
        "days": 3,
        "mean": 42.7,
        "sd": 3.1,
        "min": 40,
        "max": 46,
    }
    [comparison] = content["comparisons"]
    assert (comparison["policy"], comparison["reference"]) == ("agents", "greedy")
    failed = comparison["failed_trips"]
    assert failed["mean_fewer"] == 1.3
    # Differences 4, 2 and -2: sd 3.06, so the half-width is 4.303 * 3.06 / sqrt(3).
    assert failed["ci95"] == [-6.3, 8.9]
    assert (failed["better_days"], failed["same_days"], failed["worse_days"]) == (2, 0, 1)
    assert comparison["empty_minutes"]["mean_fewer"] == -10.0
    assert content["ai"] is None
    assert content["days"][0]["forecast_sources"] == {"model": 8}
    assert content["excluded_days"] == []


def test_one_day_has_no_spread() -> None:
    """A single day gives no standard deviation and no interval."""
    content = ReplaySummary(
        deployment="one-device",
        generated_at=DAY,
        reports=[_report(0, 40, 44)],
        reports_written=["a.json"],
        ai={"cost_usd": 0.01},
        excluded_days=[{"window_start": "2026-08-19T10:00:00+00:00", "reason": "averages"}],
    ).to_dict()

    assert content["policies"]["agents"]["failed_trips"]["sd"] is None
    assert content["comparisons"][0]["failed_trips"]["ci95"] is None
    assert content["ai"] == {"cost_usd": 0.01}
    assert content["excluded_days"][0]["reason"] == "averages"
