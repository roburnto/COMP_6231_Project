"""A work queue that runs each piece of work at once, for replays."""

from collections.abc import Callable


class InlineQueue:
    """Runs submitted work on the caller's thread before returning.

    A replay has no planning loop to protect, and needs the model's answer in the same cycle
    so that its result does not depend on how fast the model answered.
    """

    def submit(self, task: str, fn: Callable[[], None]) -> bool:
        """Run one piece of work now.

        Args:
            task: Name of the kind of work, such as "trade".
            fn: The work.

        Returns:
            Always True, since the work ran.
        """
        fn()
        return True
