"""Error raised when a replay cannot read its inputs."""


class ReplayReadError(Exception):
    """Some of a replay's inputs could not be read, so its score would be wrong."""
