"""Tests that a replay counts and caps its model calls over the whole run."""

from datetime import date

import pytest

from bixi_dispatch_agents import __main__ as entry

RUN_DAY = date(2026, 12, 3)


def test_replay_counts_the_whole_run_across_midnight(monkeypatch: pytest.MonkeyPatch) -> None:
    """A replay that crosses Montreal midnight keeps its calls and its spend toward the cap."""
    days = iter([RUN_DAY, date(2026, 12, 4), date(2026, 12, 5)])
    monkeypatch.setattr(entry, "montreal_today", lambda: next(days))
    monkeypatch.setenv("CASSANDRA_CONTACT_POINTS", "127.0.0.1")
    monkeypatch.setenv("HOSTED_LLM_API_KEY", "test-key")
    monkeypatch.setenv("AI_COST_CAP_USD", "1")
    _, metrics, budget = entry._replay_asker()
    metrics.record_call("review", 100, 10, 5.0, 0.6, True)
    budget.record(110, 0.6, True)
    metrics.record_call("trades", 100, 10, 5.0, 0.6, True)
    budget.record(110, 0.6, True)

    usage = entry._ai_usage(metrics, budget)

    assert usage["day"] == RUN_DAY.isoformat()
    assert usage["calls"] == 2
    assert usage["cost_usd"] == pytest.approx(1.2)
    assert usage["scope"] == "run"
    assert budget.blocked() == "cost_cap"
