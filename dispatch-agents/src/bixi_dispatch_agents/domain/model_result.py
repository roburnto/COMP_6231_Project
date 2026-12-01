"""How one model did on the suspects of a comparison."""

import math
from dataclasses import dataclass, field
from typing import Any

from bixi_dispatch_agents.domain.investigation import Investigation


@dataclass
class ModelResult:
    """One model's investigations of the same suspects as the other models.

    Attributes:
        label: The model, as its provider and name.
        investigations: One per suspect, in the suspects' order.
        failed: Whether the model stopped answering, so later suspects were not asked.
    """

    label: str
    investigations: list[Investigation] = field(default_factory=list)
    failed: bool = False

    def kinds(self) -> list[str | None]:
        """Give the model's verdict on each suspect.

        Returns:
            The kind decided by the model, or None where the rules decided instead.
        """
        return [
            i.report.kind if i.report.llm and not (i.model_unavailable or i.no_verdict) else None
            for i in self.investigations
        ]

    def to_dict(self) -> dict[str, Any]:
        """Summarize the model's accuracy-free measures: speed, cost and reliability.

        Returns:
            Counts, latency percentiles in milliseconds, tokens and each verdict.
        """
        latencies = sorted(ms for i in self.investigations for _, ms in i.model_requests)
        kinds = self.kinds()
        decided = [k for k in kinds if k is not None]
        suspects = len(self.investigations)
        prompt = sum(i.prompt_tokens for i in self.investigations)
        completion = sum(i.completion_tokens for i in self.investigations)
        return {
            "model": self.label,
            "suspects": suspects,
            "decided_by_model": len(decided),
            "anomalies": sum(1 for k in decided if k != "normal"),
            "cleared": sum(1 for k in decided if k == "normal"),
            "fell_back_to_rules": suspects - len(decided),
            "stopped_answering": self.failed,
            "requests": len(latencies),
            "tool_calls": sum(i.tool_calls for i in self.investigations),
            "tool_errors": sum(i.tool_errors for i in self.investigations),
            "latency_ms": None
            if not latencies
            else {
                "p50": round(_rank(latencies, 0.50), 1),
                "p95": round(_rank(latencies, 0.95), 1),
                "max": round(latencies[-1], 1),
            },
            "seconds_per_suspect": None
            if not suspects
            else round(sum(latencies) / 1000 / suspects, 2),
            "prompt_tokens": prompt,
            "completion_tokens": completion,
            "tokens_per_suspect": None if not suspects else round((prompt + completion) / suspects),
            "verdicts": [
                {
                    "station_id": i.report.station_id,
                    "kind": kind,
                    "reason": i.report.reason if kind is not None else None,
                }
                for i, kind in zip(self.investigations, kinds, strict=True)
            ],
        }


def _rank(ordered: list[float], share: float) -> float:
    """Pick the value at a share of a sorted list, by the nearest rank.

    Args:
        ordered: Sorted values.
        share: Fraction between 0 and 1.

    Returns:
        The value.
    """
    return ordered[max(0, math.ceil(share * len(ordered)) - 1)]
