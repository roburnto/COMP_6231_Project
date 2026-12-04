"""Totals over several replayed days, with their spread, comparing dispatch policies."""

import json
import math
import statistics
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from bixi_dispatch_agents.domain.policy_result import PolicyResult
from bixi_dispatch_agents.domain.replay_report import LIMITATIONS, ReplayReport

# Two-sided 95% critical values of Student's t, by degrees of freedom.
_T95 = {
    1: 12.706, 2: 4.303, 3: 3.182, 4: 2.776, 5: 2.571, 6: 2.447, 7: 2.365, 8: 2.306,
    9: 2.262, 10: 2.228, 11: 2.201, 12: 2.179, 13: 2.160, 14: 2.145, 15: 2.131, 16: 2.120,
    17: 2.110, 18: 2.101, 19: 2.093, 20: 2.086, 25: 2.060, 30: 2.042,
}  # fmt: skip

# Each pair is (policy, reference): the comparison says how much fewer the policy had.
COMPARISONS = (
    ("agents", "greedy"),
    ("agents", "bixi-priority"),
    ("greedy", "bixi-priority"),
    ("central", "agents"),
    ("agents-reviewed", "agents"),
    ("agents-ai-trades", "agents"),
    ("agents-ai-orchestrated", "agents"),
    ("agents-loans", "agents"),
    # Against the rules' loans, so a gain shows the model chose better, not that it had more
    # trucks.
    ("agents-ai-loans", "agents-loans"),
    ("agents-holdback", "agents"),
    # Against the hold-back rule with the same model winner picks, so a gain shows judgment.
    ("agents-ai-bids", "agents-ai-trades-holdback"),
    ("agents-ai-bids", "agents-ai-trades"),
    ("agents-ai-bids", "agents"),
    # Every model role together, as the live nodes run them, against the agents alone.
    ("agents-live", "agents"),
)

METRICS = ("empty_minutes", "full_minutes", "failed_trips", "bikes_moved")


@dataclass(frozen=True)
class ReplaySummary:
    """Each policy's mean and spread over the days, and paired differences between policies.

    Attributes:
        deployment: Where the cluster runs, one device or laptops.
        generated_at: UTC time the summary was written.
        reports: One report per replayed day, in day order.
        reports_written: File name of each day's report, in the same order.
        ai: What the model calls cost and how often the rules answered instead, or None when
            no policy used a model.
        excluded_days: Days read but not scored, each with its forecast sources and why.
        group: Name of the group of windows, such as "nights", or "" without groups.
    """

    deployment: str
    generated_at: datetime
    reports: Sequence[ReplayReport]
    reports_written: Sequence[str]
    ai: Mapping[str, Any] | None = None
    excluded_days: Sequence[Mapping[str, Any]] = ()
    group: str = ""

    def to_dict(self) -> dict[str, Any]:
        """Convert the summary to JSON-compatible values.

        Returns:
            The days, each policy's statistics and the paired comparisons.
        """
        by_policy: dict[str, dict[datetime, PolicyResult]] = {}
        for report in self.reports:
            for result in report.results:
                by_policy.setdefault(result.policy, {})[report.window_start] = result
        first = self.reports[0]
        return {
            "deployment": self.deployment,
            "generated_at": self.generated_at.isoformat(),
            "group": self.group,
            "days": [
                {
                    "window_start": report.window_start.isoformat(),
                    "window_end": report.window_end.isoformat(),
                    "events": report.events,
                    "forecast_sources": dict(report.forecast_sources),
                    "report": name,
                    "policies": {
                        result.policy: {metric: _value(result, metric) for metric in METRICS}
                        for result in report.results
                    },
                }
                for report, name in zip(self.reports, self.reports_written, strict=True)
            ],
            "excluded_days": [dict(day) for day in self.excluded_days],
            "state_at": first.state_at.isoformat(),
            "settings": dict(first.settings),
            "policies": {
                policy: {
                    metric: _stats([_value(r, metric) for r in results.values()])
                    for metric in METRICS
                }
                for policy, results in by_policy.items()
            },
            "comparisons": [
                {
                    "policy": policy,
                    "reference": reference,
                    **{
                        metric: _paired(by_policy[reference], by_policy[policy], metric)
                        for metric in METRICS[:3]
                    },
                }
                for policy, reference in COMPARISONS
                if policy in by_policy and reference in by_policy
            ],
            "ai": None if self.ai is None else dict(self.ai),
            "method": (
                "Every policy replays the same days from the same start state. Means and "
                "standard deviations are over days. A comparison gives the reference's count "
                "minus the policy's on each day, so a positive mean means the policy had fewer, "
                "with a 95% t interval over days and the days it did better and worse. With "
                "few days the interval is wide, and the days are not independent samples of "
                "every possible day of their kind. The model's cost covers the whole run, "
                "every group included."
            ),
            "limitations": LIMITATIONS,
        }

    def write(self, results_dir: Path) -> Path:
        """Write the summary as replay-summary-<group>-<UTC stamp>.json, or without a group.

        Args:
            results_dir: Directory to write to.

        Returns:
            The path written.
        """
        results_dir.mkdir(parents=True, exist_ok=True)
        stamp = self.generated_at.strftime("%Y%m%dT%H%M%SZ")
        prefix = f"replay-summary-{self.group}-" if self.group else "replay-summary-"
        path = results_dir / f"{prefix}{stamp}.json"
        path.write_text(json.dumps(self.to_dict(), indent=2) + "\n", encoding="utf-8")
        return path


def _value(result: PolicyResult, metric: str) -> int:
    """Read one count from a policy's result.

    Args:
        result: The result.
        metric: One of METRICS.

    Returns:
        The count, with failed rentals and returns added as failed trips.
    """
    if metric == "failed_trips":
        return result.failed_rentals + result.failed_returns
    return getattr(result, metric)


def _stats(values: Sequence[float]) -> dict[str, Any]:
    """Mean, standard deviation, minimum and maximum over days.

    Args:
        values: One value per day.

    Returns:
        The statistics, with no standard deviation for a single day.
    """
    return {
        "days": len(values),
        "mean": round(statistics.fmean(values), 1),
        "sd": round(statistics.stdev(values), 1) if len(values) > 1 else None,
        "min": min(values),
        "max": max(values),
    }


def _paired(
    reference: Mapping[datetime, PolicyResult],
    policy: Mapping[datetime, PolicyResult],
    metric: str,
) -> dict[str, Any]:
    """Compare two policies on one count, on the days both ran.

    Args:
        reference: The reference's result, by window start.
        policy: The policy's result, by window start.
        metric: One of METRICS.

    Returns:
        The mean daily difference (reference minus policy, positive when the policy had
        fewer), its 95% interval, the mean share of the reference's count, and the days the
        policy did better, the same and worse.
    """
    pairs = [(reference[day], policy[day]) for day in sorted(reference) if day in policy]
    diffs = [_value(r, metric) - _value(p, metric) for r, p in pairs]
    shares = [
        (_value(r, metric) - _value(p, metric)) / _value(r, metric)
        for r, p in pairs
        if _value(r, metric) > 0
    ]
    mean = statistics.fmean(diffs)
    interval = None
    if len(diffs) > 1:
        half = _t95(len(diffs) - 1) * statistics.stdev(diffs) / math.sqrt(len(diffs))
        interval = [round(mean - half, 1), round(mean + half, 1)]
    return {
        "days": len(pairs),
        "mean_fewer": round(mean, 1),
        "ci95": interval,
        "mean_share_fewer": round(statistics.fmean(shares), 4) if shares else None,
        "better_days": sum(1 for d in diffs if d > 0),
        "same_days": sum(1 for d in diffs if d == 0),
        "worse_days": sum(1 for d in diffs if d < 0),
    }


def _t95(df: int) -> float:
    """Two-sided 95% critical value of Student's t.

    Args:
        df: Degrees of freedom, at least 1.

    Returns:
        The value, from the nearest tabulated degrees of freedom at or below df.
    """
    return _T95[max(k for k in _T95 if k <= df)]
