"""Publishing an agent's AI metrics and sharing the cluster's spend."""

import logging
import threading

from bixi_dispatch_agents.ports.ai_metrics_store import AiMetricsStore
from bixi_dispatch_agents.services.ai_budget import AiBudget
from bixi_dispatch_agents.services.ai_metrics import AiMetrics

logger = logging.getLogger(__name__)


class AiMetricsPublisher:
    """Writes this agent's row on a timer, and reads the others' spend for the cluster cap.

    On start it restores today's earlier counters and spend from this agent's own row, so a
    restarted container keeps its cost cap and its totals.
    """

    def __init__(
        self,
        agent: str,
        store: AiMetricsStore,
        metrics: AiMetrics,
        budget: AiBudget,
        interval_seconds: float,
    ) -> None:
        """Initialize the publisher.

        Args:
            agent: This agent.
            store: Where the rows are kept.
            metrics: This agent's counters.
            budget: This agent's limits, given the cluster's spend.
            interval_seconds: Time between writes.
        """
        self._agent = agent
        self._store = store
        self._metrics = metrics
        self._budget = budget
        self._interval = interval_seconds

    def restore(self) -> None:
        """Continue from this agent's stored row for today, if there is one."""
        day = self._metrics.snapshot().day
        rows = self._store.read_day(day)
        own = next((r for r in rows or [] if r.agent == self._agent), None)
        if own is not None:
            self._metrics.seed(own)
            self._budget.seed(own.cost_usd)
            logger.info("Restored today's AI metrics: %d calls, $%.4f", own.calls, own.cost_usd)

    def publish(self) -> str | None:
        """Write this agent's row, then read everyone's spend.

        Returns:
            The level the row was written at, or None if the write failed.
        """
        stats = self._metrics.snapshot(self._budget.breaker_open)
        level = self._store.write(stats)
        rows = self._store.read_day(stats.day)
        if rows is not None:
            self._budget.set_others_cost(sum(r.cost_usd for r in rows if r.agent != self._agent))
        return level

    def start(self, stop: threading.Event) -> None:
        """Restore, then publish on a daemon thread until stop is set.

        Args:
            stop: Set to stop publishing.
        """
        self.restore()

        def loop() -> None:
            """Publish every interval, and once more on the way out."""
            while not stop.wait(self._interval):
                self.publish()
            self.publish()

        threading.Thread(target=loop, name="ai-metrics", daemon=True).start()
