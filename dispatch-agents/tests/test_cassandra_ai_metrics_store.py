"""Tests for CassandraAiMetricsStore and AiMetricsPublisher with a fake reader."""

from datetime import UTC, date, datetime
from types import SimpleNamespace
from typing import Any

from bixi_dispatch_agents.adapters.cassandra_ai_metrics_store import CassandraAiMetricsStore
from bixi_dispatch_agents.domain.ai_stats import AiStats
from bixi_dispatch_agents.services.ai_budget import AiBudget
from bixi_dispatch_agents.services.ai_metrics import AiMetrics
from bixi_dispatch_agents.services.ai_metrics_publisher import AiMetricsPublisher

DAY = date(2026, 12, 3)


class FakeSession:
    """Prepares a statement as its CQL text."""

    def prepare(self, cql: str) -> str:
        """Return the CQL."""
        return cql


class FakeReader:
    """Keeps written rows by agent, and fails at chosen levels."""

    def __init__(self) -> None:
        """Start with no rows and every level working."""
        self.failing: set[str] = set()
        self.rows: dict[str, SimpleNamespace] = {}
        self.levels: list[str] = []

    def run(self, statement: str, values: Any, operation: str, consistency: str) -> Any:
        """Store an insert or answer a select."""
        self.levels.append(f"{operation}@{consistency}")
        if consistency in self.failing:
            return None
        if statement.startswith("INSERT"):
            names = statement.split("(", 1)[1].split(")", 1)[0].split(", ")
            row = dict(zip(names, values, strict=True))
            row["updated_at"] = row["updated_at"].replace(tzinfo=None)
            self.rows[row["agent"]] = SimpleNamespace(**row)
            return []
        return list(self.rows.values())


def stats(agent: str, cost: float) -> AiStats:
    """Build a row's stats."""
    return AiStats(
        agent, DAY, datetime(2026, 12, 3, 12, tzinfo=UTC), "m", calls=4, asks=2, fallbacks=1,
        cost_usd=cost, calls_by_task={"anomaly": 4}, fallback_reasons={"timeout": 1},
    )  # fmt: skip


def test_writes_at_quorum_or_else_one_and_reads_back() -> None:
    """QUORUM first, ONE when it fails, and the level is stored with the row."""
    reader = FakeReader()
    store = CassandraAiMetricsStore(FakeSession(), reader)

    assert store.write(stats("node-1", 0.1)) == "QUORUM"
    reader.failing = {"QUORUM"}
    assert store.write(stats("node-2", 0.2)) == "ONE"
    rows = store.read_day(DAY)
    reader.failing = {"QUORUM", "ONE"}

    assert reader.rows["node-2"].consistency == "ONE"
    assert rows is not None and [(r.agent, r.cost_usd) for r in rows] == [
        ("node-1", 0.1),
        ("node-2", 0.2),
    ]
    assert rows[0].fallback_reasons == {"timeout": 1}
    assert store.write(stats("node-3", 0.3)) is None and store.read_day(DAY) is None


def test_publisher_restores_its_row_and_shares_the_cluster_spend() -> None:
    """A restart continues the day's counters and cap, and others' spend counts too."""
    reader = FakeReader()
    store = CassandraAiMetricsStore(FakeSession(), reader)
    store.write(stats("node-1", 0.4))
    store.write(stats("node-2", 0.7))
    metrics = AiMetrics("node-1", "m", today=lambda: DAY)
    budget = AiBudget(1000, 0.5, 1.0, 3, 60, today=lambda: DAY)
    publisher = AiMetricsPublisher("node-1", store, metrics, budget, 10)

    publisher.restore()
    assert metrics.snapshot().calls == 4 and budget.blocked() is None
    assert publisher.publish() == "QUORUM"

    # 0.4 of our own plus 0.7 of node-2's passes the 1.0 cluster cap.
    assert budget.blocked() == "cluster_cost_cap"
    assert reader.rows["node-1"].calls == 4
