"""Saving the model every few boosting rounds."""

from collections.abc import Callable

from lightgbm.callback import CallbackEnv


class CheckpointCallback:
    """A LightGBM callback that passes the model to a save function."""

    def __init__(self, save: Callable[[str, int], None], every: int) -> None:
        """Initialize the callback.

        Args:
            save: Receives the model text and the rounds it contains.
            every: Rounds between checkpoints.

        Raises:
            ValueError: If every is not positive.
        """
        if every <= 0:
            raise ValueError("checkpoints need a positive interval")
        self._save = save
        self._every = every

    def __call__(self, env: CallbackEnv) -> None:
        """Save after every interval of rounds, except the last, which the caller saves.

        Args:
            env: LightGBM's state after one round.
        """
        rounds = env.iteration + 1
        if rounds % self._every == 0 and rounds < env.end_iteration:
            self._save(env.model.model_to_string(), rounds)
