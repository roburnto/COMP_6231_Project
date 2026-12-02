"""Reporting the boosting rounds done every few rounds."""

from collections.abc import Callable

from lightgbm.callback import CallbackEnv


class ProgressCallback:
    """A LightGBM callback that passes the rounds done to a report function."""

    def __init__(self, report: Callable[[int], None], every: int) -> None:
        """Initialize the callback.

        Args:
            report: Receives the rounds the model holds, counting rounds resumed from a
                checkpoint. It must not block, since it runs inside training.
            every: Rounds between reports.

        Raises:
            ValueError: If every is not positive.
        """
        if every <= 0:
            raise ValueError("progress needs a positive interval")
        self._report = report
        self._every = every

    def __call__(self, env: CallbackEnv) -> None:
        """Report after every interval of rounds and after the last round.

        Args:
            env: LightGBM's state after one round.
        """
        rounds = env.iteration + 1
        if rounds % self._every == 0 or rounds == env.end_iteration:
            self._report(rounds)
