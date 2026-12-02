"""Interface for publishing a training run's progress while it runs."""

from collections.abc import Mapping
from typing import Protocol


class ProgressReporter(Protocol):
    """Publishes the run's current state, for the demo console."""

    def report(self, fields: Mapping[str, str]) -> None:
        """Publish the whole current state, replacing the previous one, never raising.

        Args:
            fields: The state, such as "stage", "target" and "rounds_done".
        """
        ...
