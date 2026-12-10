"""Limits on how much an agent may use the model."""

import logging
import threading
import time
from collections import deque
from collections.abc import Callable
from datetime import date, datetime
from zoneinfo import ZoneInfo

MONTREAL = ZoneInfo("America/Montreal")
_LOG = logging.getLogger(__name__)
WINDOW_SECONDS = 60


def montreal_today() -> date:
    """Give today's date in Montreal.

    Returns:
        The date.
    """
    return datetime.now(MONTREAL).date()


class AiBudget:
    """A per-minute token budget, daily cost caps and a breaker for repeated failures.

    The agent's own cost cap and the cluster's both reset at Montreal midnight. After
    failures_to_trip failures in a row the breaker opens for cooldown_seconds, and then lets
    one request through: a success closes it, and a failure opens it again.
    """

    def __init__(
        self,
        tokens_per_minute: int,
        cost_cap_usd: float,
        cluster_cost_cap_usd: float,
        failures_to_trip: int,
        cooldown_seconds: float,
        clock: Callable[[], float] = time.monotonic,
        today: Callable[[], date] = montreal_today,
    ) -> None:
        """Initialize the budget with nothing spent.

        Args:
            tokens_per_minute: Most tokens this agent may use in any 60 seconds.
            cost_cap_usd: Most this agent may spend per day, in US dollars.
            cluster_cost_cap_usd: Most every agent together may spend per day.
            failures_to_trip: Failures in a row that open the breaker.
            cooldown_seconds: How long the breaker stays open.
            clock: Monotonic clock in seconds.
            today: Gives the current Montreal day.
        """
        self._tokens_per_minute = tokens_per_minute
        self._cost_cap = cost_cap_usd
        self._cluster_cost_cap = cluster_cost_cap_usd
        self._failures_to_trip = failures_to_trip
        self._cooldown = cooldown_seconds
        self._clock = clock
        self._today = today
        self._lock = threading.Lock()
        self._recent: deque[tuple[float, int]] = deque()
        self._day = today()
        self._cost = 0.0
        self._others_cost = 0.0
        self._failures = 0
        self._open_until: float | None = None
        self._last_block: str | None = None

    def blocked(self) -> str | None:
        """Say whether a request may be sent now.

        Returns:
            None if it may, or the guardrail that stops it: "breaker_open", "cost_cap",
            "cluster_cost_cap" or "tokens_per_minute".
        """
        with self._lock:
            reason = self._check()
            if reason != self._last_block:
                # Logged once per change, so the rules taking over is never silent.
                if reason is None:
                    _LOG.info("Model requests allowed again after %s", self._last_block)
                else:
                    _LOG.warning(
                        "Model requests blocked by %s (spent %.2f, cluster %.2f, caps %.2f, %.2f)",
                        reason,
                        self._cost,
                        self._cost + self._others_cost,
                        self._cost_cap,
                        self._cluster_cost_cap,
                    )
                self._last_block = reason
            return reason

    def _check(self) -> str | None:
        """Find the guardrail that stops a request now, with the lock held.

        Returns:
            None, or the guardrail's name.
        """
        now = self._clock()
        self._roll_day()
        self._trim(now)
        if self._open_until is not None and now < self._open_until:
            return "breaker_open"
        if self._cost >= self._cost_cap:
            return "cost_cap"
        if self._cost + self._others_cost >= self._cluster_cost_cap:
            return "cluster_cost_cap"
        if sum(tokens for _, tokens in self._recent) >= self._tokens_per_minute:
            return "tokens_per_minute"
        return None

    def record(self, tokens: int, cost_usd: float, ok: bool) -> None:
        """Count one finished request.

        Args:
            tokens: Tokens it used.
            cost_usd: What it cost.
            ok: Whether it gave a usable answer.
        """
        with self._lock:
            now = self._clock()
            self._roll_day()
            if tokens:
                self._recent.append((now, tokens))
            self._cost += cost_usd
            if ok:
                self._failures = 0
                self._open_until = None
                return
            self._failures += 1
            if self._failures >= self._failures_to_trip:
                self._open_until = now + self._cooldown

    def seed(self, cost_usd: float) -> None:
        """Restore what this agent spent earlier today, so a restart keeps the cap.

        Args:
            cost_usd: Today's earlier cost, as stored.
        """
        with self._lock:
            self._roll_day()
            self._cost = max(self._cost, cost_usd)

    def set_others_cost(self, cost_usd: float) -> None:
        """Set what the other agents have spent today, as last read from the cluster.

        Args:
            cost_usd: Their total cost today.
        """
        with self._lock:
            self._others_cost = cost_usd

    @property
    def breaker_open(self) -> bool:
        """Whether the breaker is open now."""
        with self._lock:
            return self._open_until is not None and self._clock() < self._open_until

    def _roll_day(self) -> None:
        """Start the cost caps again at Montreal midnight. The caller holds the lock."""
        today = self._today()
        if today != self._day:
            self._day = today
            self._cost = 0.0
            self._others_cost = 0.0

    def _trim(self, now: float) -> None:
        """Forget token use older than a minute. The caller holds the lock.

        Args:
            now: The current monotonic time.
        """
        while self._recent and self._recent[0][0] <= now - WINDOW_SECONDS:
            self._recent.popleft()
