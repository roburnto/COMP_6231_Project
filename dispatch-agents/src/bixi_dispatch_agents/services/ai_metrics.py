"""Live counters of one agent's model use."""

import math
import threading
import time
from collections import Counter, deque
from collections.abc import Callable
from datetime import UTC, date, datetime

from bixi_dispatch_agents.domain.ai_stats import AiStats
from bixi_dispatch_agents.services.ai_budget import WINDOW_SECONDS, montreal_today

# Latency percentiles cover this many recent successful requests.
LATENCY_SAMPLES = 200


class AiMetrics:
    """Counts calls, asks, fallbacks, tokens, cost and latency, safely across threads.

    The counters cover one Montreal day and start again at midnight.
    """

    def __init__(
        self,
        agent: str,
        model: str | None,
        clock: Callable[[], float] = time.monotonic,
        today: Callable[[], date] = montreal_today,
    ) -> None:
        """Initialize the counters at zero.

        Args:
            agent: The agent.
            model: Label of the model, or None if none is set.
            clock: Monotonic clock in seconds.
            today: Gives the current Montreal day.
        """
        self._agent = agent
        self._model = model
        self._clock = clock
        self._today = today
        self._lock = threading.Lock()
        self._day = today()
        self._totals: Counter[str] = Counter()
        self._cost = 0.0
        self._by_task: Counter[str] = Counter()
        self._reasons: Counter[str] = Counter()
        self._recent: deque[tuple[float, int]] = deque()
        self._latencies: deque[float] = deque(maxlen=LATENCY_SAMPLES)

    def record_call(
        self,
        task: str,
        prompt_tokens: int,
        completion_tokens: int,
        latency_ms: float,
        cost_usd: float,
        ok: bool,
    ) -> None:
        """Count one request to the model.

        Args:
            task: What the request was for, such as "anomaly" or "plan_review".
            prompt_tokens: Tokens read.
            completion_tokens: Tokens written.
            latency_ms: Time it took.
            cost_usd: What it cost.
            ok: Whether the model answered.
        """
        with self._lock:
            self._roll_day()
            self._totals["calls"] += 1
            self._totals["prompt_tokens"] += prompt_tokens
            self._totals["completion_tokens"] += completion_tokens
            self._cost += cost_usd
            self._by_task[task] += 1
            self._recent.append((self._clock(), prompt_tokens + completion_tokens))
            if ok:
                self._latencies.append(latency_ms)
            else:
                self._totals["failures"] += 1

    def record_outcome(self, task: str, answered: bool, reason: str | None = None) -> None:
        """Count one ask, and whether the model or the rules answered it.

        Args:
            task: What the ask was for.
            answered: Whether the model gave a usable answer.
            reason: Why the rules answered instead, such as "timeout" or "cost_cap".
        """
        with self._lock:
            self._roll_day()
            self._totals["asks"] += 1
            if not answered:
                self._totals["fallbacks"] += 1
                self._reasons[reason or "unknown"] += 1

    def seed(self, stored: AiStats) -> None:
        """Continue today's counters from the stored row after a restart.

        Args:
            stored: This agent's row for today.
        """
        with self._lock:
            self._roll_day()
            if stored.day != self._day:
                return
            for name in ("calls", "failures", "asks", "fallbacks"):
                self._totals[name] += getattr(stored, name)
            self._totals["prompt_tokens"] += stored.prompt_tokens
            self._totals["completion_tokens"] += stored.completion_tokens
            self._cost += stored.cost_usd
            self._by_task.update(stored.calls_by_task)
            self._reasons.update(stored.fallback_reasons)

    def snapshot(self, breaker_open: bool = False) -> AiStats:
        """Give the counters as they are now.

        Args:
            breaker_open: Whether the budget's breaker is open.

        Returns:
            The stats.
        """
        with self._lock:
            self._roll_day()
            now = self._clock()
            while self._recent and self._recent[0][0] <= now - WINDOW_SECONDS:
                self._recent.popleft()
            ordered = sorted(self._latencies)
            return AiStats(
                agent=self._agent,
                day=self._day,
                updated_at=datetime.now(UTC),
                model=self._model,
                calls=self._totals["calls"],
                failures=self._totals["failures"],
                asks=self._totals["asks"],
                fallbacks=self._totals["fallbacks"],
                prompt_tokens=self._totals["prompt_tokens"],
                completion_tokens=self._totals["completion_tokens"],
                cost_usd=self._cost,
                calls_last_minute=len(self._recent),
                tokens_last_minute=sum(tokens for _, tokens in self._recent),
                p50_ms=_rank(ordered, 0.50),
                p95_ms=_rank(ordered, 0.95),
                breaker_open=breaker_open,
                calls_by_task=dict(self._by_task),
                fallback_reasons=dict(self._reasons),
            )

    def _roll_day(self) -> None:
        """Start the counters again at Montreal midnight. The caller holds the lock."""
        today = self._today()
        if today != self._day:
            self._day = today
            self._totals.clear()
            self._cost = 0.0
            self._by_task.clear()
            self._reasons.clear()


def _rank(ordered: list[float], share: float) -> float | None:
    """Pick the value at a share of a sorted list, by the nearest rank.

    Args:
        ordered: Sorted values.
        share: Fraction between 0 and 1.

    Returns:
        The value rounded to 0.1, or None for an empty list.
    """
    if not ordered:
        return None
    return round(ordered[max(0, math.ceil(share * len(ordered)) - 1)], 1)
