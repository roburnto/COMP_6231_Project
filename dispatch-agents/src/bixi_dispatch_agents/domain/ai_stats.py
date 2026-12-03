"""One agent's AI use for one Montreal day, as stored and shown on the board."""

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any


@dataclass(frozen=True)
class AiStats:
    """Counters, latency and cost of one agent's model calls on one day.

    A call is one request to the model. An ask is one question from the agent's code, such as
    a plan review, which takes one or more calls, or none if a guardrail blocks it. A fallback
    is an ask that ended with the rules deciding instead.

    Attributes:
        agent: The agent.
        day: Montreal day the counters cover.
        updated_at: UTC time of the snapshot.
        model: The model's label, or None if no model is set.
        calls: Model requests made.
        failures: Requests that failed, timed out or were refused.
        asks: Questions asked through the guardrails.
        fallbacks: Asks the rules answered instead.
        prompt_tokens: Tokens the model read.
        completion_tokens: Tokens the model wrote.
        cost_usd: What the requests cost, as the provider reported or estimated from prices.
        calls_last_minute: Requests in the last 60 seconds.
        tokens_last_minute: Tokens in the last 60 seconds.
        p50_ms: Median latency of recent successful requests, or None.
        p95_ms: 95th percentile latency of recent successful requests, or None.
        breaker_open: Whether repeated failures have paused the model for now.
        calls_by_task: Requests per task, such as "anomaly" or "plan_review".
        fallback_reasons: Fallbacks per reason, such as "timeout" or "cost_cap".
    """

    agent: str
    day: date
    updated_at: datetime
    model: str | None
    calls: int = 0
    failures: int = 0
    asks: int = 0
    fallbacks: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    cost_usd: float = 0.0
    calls_last_minute: int = 0
    tokens_last_minute: int = 0
    p50_ms: float | None = None
    p95_ms: float | None = None
    breaker_open: bool = False
    calls_by_task: Mapping[str, int] = field(default_factory=dict)
    fallback_reasons: Mapping[str, int] = field(default_factory=dict)

    @property
    def fallback_rate(self) -> float | None:
        """Share of asks the rules answered, or None before the first ask."""
        return None if not self.asks else self.fallbacks / self.asks

    def to_dict(self) -> dict[str, Any]:
        """Convert the stats to JSON-compatible values.

        Returns:
            The stats, with times in ISO 8601 format and the fallback rate.
        """
        return {
            "agent": self.agent,
            "day": self.day.isoformat(),
            "updated_at": self.updated_at.isoformat(),
            "model": self.model,
            "calls": self.calls,
            "failures": self.failures,
            "asks": self.asks,
            "fallbacks": self.fallbacks,
            "fallback_rate": None if self.fallback_rate is None else round(self.fallback_rate, 3),
            "prompt_tokens": self.prompt_tokens,
            "completion_tokens": self.completion_tokens,
            "cost_usd": round(self.cost_usd, 6),
            "calls_last_minute": self.calls_last_minute,
            "tokens_last_minute": self.tokens_last_minute,
            "p50_ms": self.p50_ms,
            "p95_ms": self.p95_ms,
            "breaker_open": self.breaker_open,
            "calls_by_task": dict(self.calls_by_task),
            "fallback_reasons": dict(self.fallback_reasons),
        }
