"""Tests for judging anomaly verdicts against BIXI's own later flags."""

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest

from bixi_dispatch_agents.adapters.cassandra_outcome_source import _outcome
from bixi_dispatch_agents.domain.anomaly_judge_report import AnomalyJudgeReport
from bixi_dispatch_agents.domain.station_outcome import StationOutcome
from bixi_dispatch_agents.judge_settings import JudgeSettings
from bixi_dispatch_agents.services.anomaly_judge import AnomalyJudge

AT = datetime(2026, 12, 4, 14, tzinfo=UTC)
SUSPECTS = [
    {"station_id": "1", "name": "A", "rule": "stuck_report"},
    {"station_id": "2", "name": "B", "rule": "no_activity"},
    {"station_id": "3", "name": "C", "rule": "no_activity"},
]
MODELS = [
    {
        "model": "gemini",
        "verdicts": [
            {"station_id": "1", "kind": "stuck_report"},
            {"station_id": "2", "kind": "normal"},
            {"station_id": "3", "kind": "no_activity"},
        ],
    },
    {"model": "slow", "verdicts": [{"station_id": "1", "kind": "normal"}]},
]


def outcome(station_id: str, before: bool = False, after: bool = False) -> StationOutcome:
    """Build an outcome.

    Args:
        station_id: The station.
        before: Whether it was flagged before the verdict.
        after: Whether it was flagged after.

    Returns:
        The outcome.
    """
    return StationOutcome(station_id, before, after, True, ("not_renting",) if after else ())


OUTCOMES = {
    "1": outcome("1", after=True),
    "2": outcome("2"),
    "3": outcome("3", before=True, after=True),
    "4": outcome("4", after=True),
    "5": outcome("5"),
    "6": outcome("6"),
    "7": outcome("7"),
}


def test_rules_and_each_model_are_scored_on_new_flags_only() -> None:
    """A flag already there before the verdict is not a later signal, so 3 is not a hit."""
    rules, gemini, slow = (s.to_dict() for s in AnomalyJudge().score(SUSPECTS, MODELS, OUTCOMES))

    assert (rules["decided"], rules["true_positives"], rules["false_positives"]) == (3, 1, 2)
    assert rules["precision"] == 0.3333
    assert (gemini["true_positives"], gemini["false_positives"], gemini["true_negatives"]) == (
        1,
        1,
        1,
    )
    assert (gemini["precision"], gemini["recall"]) == (0.5, 1.0)
    assert (slow["decided"], slow["false_negatives"], slow["precision"]) == (1, 1, None)


def test_base_rate_counts_only_stations_that_were_not_suspects() -> None:
    """One of the four other stations was newly flagged."""
    assert AnomalyJudge.base_rate(OUTCOMES, {"1", "2", "3"}) == {
        "stations": 4,
        "newly_flagged": 1,
        "share": 0.25,
    }


def row(minutes: int, installed: bool = True, renting: bool = True) -> SimpleNamespace:
    """Build a station_status_history row relative to the verdict.

    Args:
        minutes: Minutes after the verdict, negative for before.
        installed: is_installed.
        renting: is_renting.

    Returns:
        The row, with a naive timestamp as the driver returns it.
    """
    reported = (AT + timedelta(minutes=minutes)).replace(tzinfo=None)
    return SimpleNamespace(
        reported_at=reported, is_installed=installed, is_renting=renting, is_returning=True
    )


def test_outcome_reads_the_last_report_before_and_every_report_after() -> None:
    """Only the newest report before the verdict sets flagged_before."""
    healed = _outcome("1", [row(-90, renting=False), row(-10), row(30, installed=False)], AT, False)
    silent = _outcome("2", [row(-30)], AT, True)

    assert (healed.flagged_before, healed.flagged_after, healed.flags) == (
        False,
        True,
        ("not_installed",),
    )
    assert healed.newly_flagged
    assert (silent.reported_after, silent.flags, silent.newly_flagged) == (False, ("alert",), True)


def test_report_lists_each_suspect_with_its_outcome_and_verdicts(tmp_path: Path) -> None:
    """The report states its limits, so a reader compares precision with the base rate."""
    judge = AnomalyJudge()
    report = AnomalyJudgeReport(
        deployment="laptops",
        generated_at=datetime(2026, 12, 5, 15, tzinfo=UTC),
        source_report="model-compare-x.json",
        verdicts_at=AT,
        window_hours=24,
        scores=judge.score(SUSPECTS, MODELS, OUTCOMES),
        base_rate=judge.base_rate(OUTCOMES, {"1", "2", "3"}),
        suspects=SUSPECTS,
        outcomes=OUTCOMES,
        verdicts={"gemini": {"1": "stuck_report"}, "slow": {}},
    )

    content = json.loads(report.write(tmp_path).read_text(encoding="utf-8"))

    assert content["suspects"][0]["verdicts"] == {"gemini": "stuck_report", "slow": None}
    assert content["suspects"][2]["flagged_before"] is True
    assert "base rate" in content["limitations"]


@pytest.mark.parametrize("report", ["", "../etc/passwd"])
def test_settings_need_a_report_inside_the_results_folder(report: str) -> None:
    """The report is named, not a path, so the judge reads only its own results folder.

    Args:
        report: An invalid JUDGE_REPORT.
    """
    with pytest.raises(ValueError):
        JudgeSettings.from_env({"CASSANDRA_CONTACT_POINTS": "c", "JUDGE_REPORT": report})
    assert (
        JudgeSettings.from_env({"CASSANDRA_CONTACT_POINTS": "c", "JUDGE_REPORT": "m.json"})
    ).window_hours == 24
