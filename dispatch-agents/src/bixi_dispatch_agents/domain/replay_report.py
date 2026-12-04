"""The report of one replay comparing dispatch policies."""

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from bixi_dispatch_agents.domain.policy_result import PolicyResult

LIMITATIONS = (
    "Trips do not record starting counts or truck moves, so every station starts from a "
    "snapshot recorded on another day, or at half capacity where the snapshot has none, and "
    "the replayed counts drift from what riders saw. Trucks drive straight lines at a fixed "
    "speed and spend a fixed handling time per move. A rider who finds a station empty is "
    "counted once and does not try another station, and a rider who finds one full docks "
    "at the nearest free dock."
)


@dataclass(frozen=True)
class ReplayReport:
    """What was replayed, with which settings, and each policy's result.

    Attributes:
        deployment: Where the cluster runs, one device or laptops.
        generated_at: UTC time the report was written.
        window_start: UTC start of the replayed window.
        window_end: UTC end of the replayed window.
        state_at: UTC time of the snapshot the stations start from.
        settings: Dispatch settings shared by every policy.
        stations: Stations simulated.
        from_snapshot: Of those, stations that started from the snapshot.
        events: Trip starts and ends applied.
        skipped_events: Trip starts and ends at stations not simulated.
        forecast_sources: Station-hours of forecast by source.
        results: Each policy's result, with "nothing" first.
        plan_review: Counts of the model's reviews for the "agents-reviewed" policy, or None
            when it did not run.
        trade_advice: Contract-net calls, bids and awards for the "agents-ai-trades" policy,
            with awards by model and by rule, or None when it did not run. Awarded moves
            that ran, found no truck or were skipped as stale are counted in the policy's
            result (traded_moves, dropped_trades, stale_trades).
        bid_advice: Contract-net counts for the "agents-ai-bids" policy, with bids limited by
            the model and by the hold-back rule, or None when it did not run.
        live_advice: For the "agents-live" policy, its model reviews ("plan_review") and its
            contract-net calls, bids and awards by model and by rule ("contract_net"), so a
            spent cost cap shows as reviews, bids and awards falling back to the rules, or None
            when it did not run. Its loans and zone anomalies show who answered in each decision's
            "model".
        group: Name of the group of windows the window belongs to, such as "nights", or ""
            without groups.
    """

    deployment: str
    generated_at: datetime
    window_start: datetime
    window_end: datetime
    state_at: datetime
    settings: Mapping[str, Any]
    stations: int
    from_snapshot: int
    events: int
    skipped_events: int
    forecast_sources: Mapping[str, int]
    results: Sequence[PolicyResult]
    plan_review: Mapping[str, int] | None = None
    trade_advice: Mapping[str, int] | None = None
    bid_advice: Mapping[str, int] | None = None
    live_advice: Mapping[str, Mapping[str, int]] | None = None
    group: str = ""

    def to_dict(self) -> dict[str, Any]:
        """Convert the report to JSON-compatible values.

        Each policy also gets the share of the baseline's empty and full station-minutes and
        failed trips it prevented, compared with doing nothing.

        Returns:
            The report, with times in ISO 8601 format.
        """
        baseline = self.results[0]
        policies = []
        for result in self.results:
            entry = result.to_dict()
            entry["prevented"] = {
                "empty_minutes": _share(baseline.empty_minutes, result.empty_minutes),
                "full_minutes": _share(baseline.full_minutes, result.full_minutes),
                "failed_trips": _share(
                    baseline.failed_rentals + baseline.failed_returns,
                    result.failed_rentals + result.failed_returns,
                ),
            }
            policies.append(entry)
        return {
            "deployment": self.deployment,
            "generated_at": self.generated_at.isoformat(),
            "group": self.group,
            "window_start": self.window_start.isoformat(),
            "window_end": self.window_end.isoformat(),
            "state_at": self.state_at.isoformat(),
            "settings": dict(self.settings),
            "stations": self.stations,
            "stations_from_snapshot": self.from_snapshot,
            "events": self.events,
            "skipped_events": self.skipped_events,
            "forecast_sources": dict(self.forecast_sources),
            "policies": policies,
            "plan_review": None if self.plan_review is None else dict(self.plan_review),
            "trade_advice": None if self.trade_advice is None else dict(self.trade_advice),
            "bid_advice": None if self.bid_advice is None else dict(self.bid_advice),
            "live_advice": None
            if self.live_advice is None
            else {key: dict(value) for key, value in self.live_advice.items()},
            "limitations": LIMITATIONS,
        }

    def write(self, results_dir: Path) -> Path:
        """Write the report as replay-score-<UTC stamp>.json.

        Args:
            results_dir: Directory to write to.

        Returns:
            The path written.
        """
        results_dir.mkdir(parents=True, exist_ok=True)
        path = results_dir / f"replay-score-{self.generated_at.strftime('%Y%m%dT%H%M%SZ')}.json"
        path.write_text(json.dumps(self.to_dict(), indent=2) + "\n", encoding="utf-8")
        return path


def _share(baseline: int, value: int) -> float | None:
    """Share of the baseline that a policy prevented.

    Args:
        baseline: The count when doing nothing.
        value: The policy's count.

    Returns:
        The share from 0 to 1, negative if worse, or None if the baseline is zero.
    """
    return None if baseline == 0 else round((baseline - value) / baseline, 4)
