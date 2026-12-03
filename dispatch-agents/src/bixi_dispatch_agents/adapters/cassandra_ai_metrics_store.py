"""Storing AI metrics in agent_ai_metrics."""

from datetime import UTC, date
from typing import Any

from bixi_common.adapters.logged_reader import LoggedReader

from bixi_dispatch_agents.domain.ai_stats import AiStats

LEVELS = ("QUORUM", "ONE")


class CassandraAiMetricsStore:
    """Writes and reads one row per agent in the day's partition, at QUORUM or else ONE."""

    def __init__(self, session: Any, reader: LoggedReader) -> None:
        """Prepare the statements.

        Args:
            session: An open session, with one execution profile per consistency level.
            reader: Sends and logs each request.
        """
        self._reader = reader
        self._insert = session.prepare(
            "INSERT INTO agent_ai_metrics (day, agent, updated_at, model, consistency, calls, "
            "failures, asks, fallbacks, prompt_tokens, completion_tokens, cost_usd, "
            "calls_last_minute, tokens_last_minute, p50_ms, p95_ms, breaker_open, "
            "calls_by_task, fallback_reasons) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"
        )
        self._select = session.prepare(
            "SELECT agent, updated_at, model, calls, failures, asks, fallbacks, prompt_tokens, "
            "completion_tokens, cost_usd, calls_last_minute, tokens_last_minute, p50_ms, "
            "p95_ms, breaker_open, calls_by_task, fallback_reasons "
            "FROM agent_ai_metrics WHERE day = ?"
        )

    def write(self, stats: AiStats) -> str | None:
        """Store an agent's stats, falling back to ONE if QUORUM fails.

        Args:
            stats: The stats.

        Returns:
            The level the row was written at, or None if both failed.
        """
        for level in LEVELS:
            values = (
                stats.day, stats.agent, stats.updated_at, stats.model, level, stats.calls,
                stats.failures, stats.asks, stats.fallbacks, stats.prompt_tokens,
                stats.completion_tokens, stats.cost_usd, stats.calls_last_minute,
                stats.tokens_last_minute, stats.p50_ms, stats.p95_ms, stats.breaker_open,
                dict(stats.calls_by_task), dict(stats.fallback_reasons),
            )  # fmt: skip
            if self._reader.run(self._insert, values, "write_ai_metrics", level) is not None:
                return level
        return None

    def read_day(self, day: date) -> list[AiStats] | None:
        """Read every agent's row for a day, at QUORUM or else ONE.

        Args:
            day: Montreal day.

        Returns:
            The rows, or None if both levels failed.
        """
        for level in LEVELS:
            rows = self._reader.run(self._select, (day,), "read_ai_metrics", level)
            if rows is not None:
                return [_stats(day, row) for row in rows]
        return None


def _stats(day: date, row: Any) -> AiStats:
    """Convert a row to stats.

    Args:
        day: The partition's day.
        row: The row.

    Returns:
        The stats.
    """
    return AiStats(
        agent=row.agent,
        day=day,
        # The driver gives naive UTC timestamps.
        updated_at=row.updated_at.replace(tzinfo=UTC),
        model=row.model,
        calls=row.calls or 0,
        failures=row.failures or 0,
        asks=row.asks or 0,
        fallbacks=row.fallbacks or 0,
        prompt_tokens=row.prompt_tokens or 0,
        completion_tokens=row.completion_tokens or 0,
        cost_usd=row.cost_usd or 0.0,
        calls_last_minute=row.calls_last_minute or 0,
        tokens_last_minute=row.tokens_last_minute or 0,
        p50_ms=row.p50_ms,
        p95_ms=row.p95_ms,
        breaker_open=bool(row.breaker_open),
        calls_by_task=dict(row.calls_by_task or {}),
        fallback_reasons=dict(row.fallback_reasons or {}),
    )
