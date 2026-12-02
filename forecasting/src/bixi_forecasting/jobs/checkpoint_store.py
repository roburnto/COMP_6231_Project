"""Holding training checkpoints in memory on the driver's node."""


class CheckpointStore:
    """Keeps the latest model of each target, run as a Ray actor beside the driver.

    Ray Train's own checkpoints need storage that every node can reach, which the
    cluster does not have. This actor lives on the driver's node, so it survives the
    loss of any worker, and a restarted worker group resumes from its latest model.
    """

    def __init__(self) -> None:
        """Start with no checkpoints."""
        self._models: dict[str, tuple[str, int]] = {}
        self._attempts: dict[str, int] = {}
        self._rounds: dict[str, int] = {}
        self._groups = 0
        self._machines = ""

    def save(self, target: str, model: str, rounds: int) -> None:
        """Store a model unless a model with more rounds is already stored.

        Args:
            target: The target the model predicts.
            model: The model in LightGBM's text format.
            rounds: Boosting rounds the model contains.
        """
        stored = self._models.get(target)
        if stored is None or rounds >= stored[1]:
            self._models[target] = (model, rounds)

    def latest(self, target: str) -> tuple[str, int] | None:
        """Read the latest model.

        Args:
            target: The target the model predicts.

        Returns:
            The model text and its rounds, or None before the first checkpoint.
        """
        return self._models.get(target)

    def record_attempt(self, target: str) -> None:
        """Count one start of the worker group.

        Args:
            target: The target being trained.
        """
        self._attempts[target] = self._attempts.get(target, 0) + 1

    def attempts(self, target: str) -> int:
        """Read how often the worker group started.

        Args:
            target: The target being trained.

        Returns:
            The number of starts.
        """
        return self._attempts.get(target, 0)

    def report_rounds(self, target: str, rounds: int) -> None:
        """Note the rounds the training model holds now, for progress display.

        Unlike checkpoints, this follows the model back down after a restart.

        Args:
            target: The target being trained.
            rounds: Rounds the model holds, counting rounds resumed from a checkpoint.
        """
        self._rounds[target] = rounds

    def progress(self, target: str) -> tuple[int, int]:
        """Read the latest rounds and starts, without copying any model.

        Args:
            target: The target being trained.

        Returns:
            The rounds last reported and the number of worker group starts.
        """
        return self._rounds.get(target, 0), self._attempts.get(target, 0)

    def port_slot(self, machines: str) -> int:
        """Number the worker group that holds these machines, for its listen ports.

        Ray picks new random ports for every worker group it starts, so the machines
        string is the same for every worker of one group and differs from the group
        before. The count runs across targets, so the next target also moves on.

        Args:
            machines: The group's "address:port" list from Ray.

        Returns:
            The group's number, counted from 0.
        """
        if machines != self._machines:
            if self._machines:
                self._groups += 1
            self._machines = machines
        return self._groups
