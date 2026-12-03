"""Port for running slow work off the agent's planning loop."""

from collections.abc import Callable
from typing import Protocol


class WorkQueue(Protocol):
    """Runs submitted work on another thread, refusing it when full."""

    def submit(self, task: str, fn: Callable[[], None]) -> bool:
        """Queue one piece of work without waiting for it.

        Args:
            task: Name of the kind of work, such as "trade".
            fn: The work.

        Returns:
            Whether it was accepted.
        """
        ...
