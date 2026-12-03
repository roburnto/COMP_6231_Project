"""Port for running model work beside the agent's cycle."""

from collections.abc import Callable
from typing import Protocol


class JobQueue(Protocol):
    """Runs jobs on background workers, so the cycle never waits on a model."""

    def submit(self, task: str, job: Callable[[], None]) -> bool:
        """Queue a job without waiting.

        Args:
            task: Name the job is counted under.
            job: The work.

        Returns:
            Whether it was queued. A full queue drops the job.
        """
        ...
