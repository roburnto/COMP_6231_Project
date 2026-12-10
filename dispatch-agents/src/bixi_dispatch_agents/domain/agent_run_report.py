"""The run report one agent writes when it stops."""

import json
import statistics
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from bixi_dispatch_agents.domain.investigation import Investigation
from bixi_dispatch_agents.domain.takeover import Takeover
from bixi_dispatch_agents.domain.zone_plan import ZonePlan


@dataclass
class AgentRunReport:
    """Totals and latencies over every cycle one agent ran.

    Attributes:
        agent_id: ID of the agent.
        deployment: Where the cluster ran, one device or laptops.
        started_at: UTC time the agent started.
        cycles: Cycles run.
        cycle_ms: Duration of each cycle.
        plan_ms: Time to read and plan each zone, per plan.
        plans: Plans written.
        stale_plans: Plans made from state read at ONE.
        failed_zones: Zones that could not be read at any level, summed over cycles.
        moves: Moves planned.
        bikes_moved: Bikes in every planned move.
        drift: Mean absolute difference, in bikes, between what each cycle expected and what
            the next cycle read, one value per zone and cycle.
        takeovers: Zones claimed from an agent whose lease expired.
        calls: Contract-net calls posted.
        bids: Bids made on other zones' calls.
        bids_by_model: Of those, bids whose offer a model limited.
        bids_by_rules: Of those, bids whose offer the hold-back rule limited.
        awards: Calls this agent awarded.
        awards_by_model: Of those, calls whose winner a model chose.
        awards_by_rules: Of those, calls whose winner the rule chose.
        traded_moves: Awarded moves stored in this agent's zones, as poster or winner.
        traded_bikes: Bikes in those moves.
        anomaly_cycles: Cycles run while holding the anomaly role.
        suspects: Stations the rules picked, over those cycles.
        anomalies_by_model: Anomalies the model reported.
        anomalies_by_rules: Anomalies the rules reported, without a model verdict.
        cleared: Suspects the model judged normal.
        model_unavailable: Suspects decided by rules because no model answered.
        no_verdict: Suspects decided by rules because the model ran out of steps.
        tool_calls: Tool calls the model made.
        tool_errors: Tool calls rejected or failed, each returned to the model as an error.
        model_ms: Latency of each model request.
        verdicts_by_model: Verdicts each model gave, by its label.
        model_ms_by_model: Latency of each request, by the label of the model asked.
        prompt_tokens: Tokens the model read.
        completion_tokens: Tokens the model wrote.
        plan_reviews: Plans the model reviewed with a new answer.
        reviews_reused: Plans whose moves matched the zone's last review, which was reused.
        reviews_failed: Plans no model answered for, so the solver's plan stood.
        reviews_invalid: Answers that did not name every move once, so the plan stood.
        review_dropped_moves: Moves the model dropped, over every review.
        review_store_failures: Reviews whose verdicts could not all be stored.
        reviews_not_queued: Plans not reviewed because the model queue was full.
    """

    agent_id: str
    deployment: str
    started_at: datetime
    cycles: int = 0
    cycle_ms: list[float] = field(default_factory=list)
    plan_ms: list[float] = field(default_factory=list)
    plans: int = 0
    stale_plans: int = 0
    failed_zones: int = 0
    moves: int = 0
    bikes_moved: int = 0
    drift: list[float] = field(default_factory=list)
    takeovers: list[Takeover] = field(default_factory=list)
    calls: int = 0
    bids: int = 0
    bids_by_model: int = 0
    bids_by_rules: int = 0
    awards: int = 0
    awards_by_model: int = 0
    awards_by_rules: int = 0
    traded_moves: int = 0
    traded_bikes: int = 0
    anomaly_cycles: int = 0
    suspects: int = 0
    anomalies_by_model: int = 0
    anomalies_by_rules: int = 0
    cleared: int = 0
    model_unavailable: int = 0
    no_verdict: int = 0
    tool_calls: int = 0
    tool_errors: int = 0
    model_ms: list[float] = field(default_factory=list)
    verdicts_by_model: dict[str, int] = field(default_factory=dict)
    model_ms_by_model: dict[str, list[float]] = field(default_factory=dict)
    prompt_tokens: int = 0
    completion_tokens: int = 0
    plan_reviews: int = 0
    reviews_reused: int = 0
    reviews_failed: int = 0
    reviews_invalid: int = 0
    review_dropped_moves: int = 0
    review_store_failures: int = 0
    reviews_not_queued: int = 0

    def add_investigation(self, investigation: Investigation) -> None:
        """Count one suspect's verdict and what reaching it cost.

        Args:
            investigation: The outcome.
        """
        verdict = investigation.report
        if not verdict.is_anomaly:
            self.cleared += 1
        elif verdict.llm:
            self.anomalies_by_model += 1
        else:
            self.anomalies_by_rules += 1
        self.model_unavailable += investigation.model_unavailable
        self.no_verdict += investigation.no_verdict
        self.tool_calls += investigation.tool_calls
        self.tool_errors += investigation.tool_errors
        self.model_ms.extend(investigation.model_ms)
        for label, latency in investigation.model_requests:
            self.model_ms_by_model.setdefault(label, []).append(latency)
        if verdict.model is not None:
            self.verdicts_by_model[verdict.model] = self.verdicts_by_model.get(verdict.model, 0) + 1
        self.prompt_tokens += investigation.prompt_tokens
        self.completion_tokens += investigation.completion_tokens

    def add_bid(self, offered_by: str | None) -> None:
        """Count one bid this agent made.

        Args:
            offered_by: The model that limited its offer, "rules", or None if nothing did.
        """
        self.bids += 1
        if offered_by == "rules":
            self.bids_by_rules += 1
        elif offered_by is not None:
            self.bids_by_model += 1

    def add_award(self, model: str | None) -> None:
        """Count one call this agent awarded.

        Args:
            model: The model that chose the winner, or None if the rule chose.
        """
        self.awards += 1
        if model is None:
            self.awards_by_rules += 1
        else:
            self.awards_by_model += 1

    def add_trade(self, plan: ZonePlan) -> None:
        """Count an awarded move stored in one of this agent's zones.

        Args:
            plan: The plan holding the awarded move.
        """
        self.traded_moves += len(plan.moves)
        self.traded_bikes += plan.bikes_moved

    def add_plan(self, plan: ZonePlan, latency_ms: float) -> None:
        """Count one zone's plan.

        Args:
            plan: The plan written.
            latency_ms: Time to read the zone and plan it.
        """
        self.plans += 1
        self.stale_plans += plan.stale
        self.moves += len(plan.moves)
        self.bikes_moved += plan.bikes_moved
        self.plan_ms.append(latency_ms)

    def to_dict(self, ended_at: datetime) -> dict[str, Any]:
        """Convert the report to JSON-compatible values.

        Args:
            ended_at: UTC time the agent stopped.

        Returns:
            The report, with latency percentiles in place of the raw lists.
        """
        return {
            "agent_id": self.agent_id,
            "deployment": self.deployment,
            "started_at": self.started_at.isoformat(),
            "ended_at": ended_at.isoformat(),
            "cycles": self.cycles,
            "cycle_ms": self._percentiles(self.cycle_ms),
            "plan_ms": self._percentiles(self.plan_ms),
            "plans": self.plans,
            "stale_plans": self.stale_plans,
            "failed_zones": self.failed_zones,
            "moves": self.moves,
            "bikes_moved": self.bikes_moved,
            "mean_drift_bikes": round(statistics.fmean(self.drift), 3) if self.drift else None,
            "takeovers": [takeover.to_dict() for takeover in self.takeovers],
            "contract_net": {
                "calls": self.calls,
                "bids": self.bids,
                "bids_by_model": self.bids_by_model,
                "bids_by_rules": self.bids_by_rules,
                "awards": self.awards,
                "awards_by_model": self.awards_by_model,
                "awards_by_rules": self.awards_by_rules,
                "traded_moves": self.traded_moves,
                "traded_bikes": self.traded_bikes,
            },
            "anomaly": {
                "cycles": self.anomaly_cycles,
                "suspects": self.suspects,
                "anomalies_by_model": self.anomalies_by_model,
                "anomalies_by_rules": self.anomalies_by_rules,
                "cleared": self.cleared,
                "model_unavailable": self.model_unavailable,
                "no_verdict": self.no_verdict,
                "tool_calls": self.tool_calls,
                "tool_errors": self.tool_errors,
                "model_requests": len(self.model_ms),
                "model_ms": self._percentiles(self.model_ms),
                "by_model": {
                    label: {
                        "verdicts": self.verdicts_by_model.get(label, 0),
                        "requests": len(latencies),
                        "model_ms": self._percentiles(latencies),
                    }
                    for label, latencies in sorted(self.model_ms_by_model.items())
                },
                "prompt_tokens": self.prompt_tokens,
                "completion_tokens": self.completion_tokens,
            },
            "plan_review": {
                "reviewed": self.plan_reviews,
                "reused": self.reviews_reused,
                "failed": self.reviews_failed,
                "invalid": self.reviews_invalid,
                "dropped_moves": self.review_dropped_moves,
                "store_failures": self.review_store_failures,
                "not_queued": self.reviews_not_queued,
            },
        }

    def write(self, results_dir: Path, ended_at: datetime) -> Path:
        """Write the report as one JSON file.

        Args:
            results_dir: Directory for run reports.
            ended_at: UTC time the agent stopped.

        Returns:
            The file written.
        """
        stamp = ended_at.strftime("%Y%m%dT%H%M%SZ")
        path = results_dir / f"agent-run-{self.agent_id}-{stamp}.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(self.to_dict(ended_at), indent=2) + "\n", encoding="utf-8")
        return path

    @staticmethod
    def _percentiles(values: list[float]) -> dict[str, float] | None:
        """Summarize latencies.

        Args:
            values: Latencies in milliseconds.

        Returns:
            p50, p95, p99 and max, or None if there are no values.
        """
        if not values:
            return None
        ordered = sorted(values)

        def pick(share: float) -> float:
            """Return the value at a share of the sorted list, by the nearest rank.

            Args:
                share: Fraction between 0 and 1.

            Returns:
                The value, rounded to microseconds.
            """
            index = min(len(ordered) - 1, max(0, round(share * len(ordered)) - 1))
            return round(ordered[index], 3)

        return {"p50": pick(0.50), "p95": pick(0.95), "p99": pick(0.99), "max": pick(1.0)}
