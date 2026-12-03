"""Model work kept off the planning path, on its own threads."""

import logging
import queue
import threading
from collections.abc import Callable

from bixi_dispatch_agents.services.ai_metrics import AiMetrics

logger = logging.getLogger(__name__)

POLL_SECONDS = 1.0


class AiQueue:
    """Runs model jobs on worker threads, so planning and trucks never wait on the model.

    Submitting never blocks: a full queue drops the job and counts a "queue_full" fallback,
    and the rules' result stands.
    """

    def __init__(self, metrics: AiMetrics, workers: int = 2, size: int = 32) -> None:
        """Initialize the queue without starting its threads.

        Args:
            metrics: Shared counters of this agent.
            workers: Jobs run at once.
            size: Jobs waiting at most.
        """
        self._metrics = metrics
        self._workers = workers
        self._jobs: queue.Queue[tuple[str, Callable[[], None]]] = queue.Queue(maxsize=size)

    def start(self, stop: threading.Event) -> None:
        """Start the worker threads, which end once stop is set.

        Args:
            stop: Set to stop the workers.
        """
        for index in range(self._workers):
            threading.Thread(
                target=self._work, args=(stop,), name=f"ai-{index}", daemon=True
            ).start()

    def submit(self, task: str, job: Callable[[], None]) -> bool:
        """Queue a job without waiting.

        Args:
            task: What the job is for, counted if it is dropped.
            job: The work, which calls the model and stores its result.

        Returns:
            Whether the job was queued.
        """
        try:
            self._jobs.put_nowait((task, job))
        except queue.Full:
            self._metrics.record_outcome(task, False, "queue_full")
            return False
        return True

    def pending(self) -> int:
        """Count the jobs waiting.

        Returns:
            The number of queued jobs not yet started.
        """
        return self._jobs.qsize()

    def run_pending(self) -> None:
        """Run every waiting job on the calling thread, for tests and the replay."""
        while True:
            try:
                task, job = self._jobs.get_nowait()
            except queue.Empty:
                return
            self._run(task, job)

    def _work(self, stop: threading.Event) -> None:
        """Run jobs until stopped.

        Args:
            stop: Set to stop.
        """
        while not stop.is_set():
            try:
                task, job = self._jobs.get(timeout=POLL_SECONDS)
            except queue.Empty:
                continue
            self._run(task, job)

    @staticmethod
    def _run(task: str, job: Callable[[], None]) -> None:
        """Run one job, so one failing job never stops a worker.

        Args:
            task: What the job is for.
            job: The work.
        """
        try:
            job()
        # A job's own bug must not end the worker, and the rules' result already stands.
        except Exception:
            logger.exception("AI job for %s failed", task)
