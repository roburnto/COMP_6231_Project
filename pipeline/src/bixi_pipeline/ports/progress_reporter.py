"""Interface for publishing a run's progress while it runs."""

from typing import Protocol


class ProgressReporter(Protocol):
    """Publishes how many chunks have finished, for the Cluster View."""

    def report(self, done: int, total: int) -> None:
        """Publish the current progress, never raising.

        Args:
            done: Chunks finished.
            total: Chunks in the run.
        """
        ...
