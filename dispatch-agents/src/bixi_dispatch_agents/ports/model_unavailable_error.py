"""Error raised when the local model cannot answer."""


class ModelUnavailableError(Exception):
    """The model could not be reached, timed out or returned something unusable."""
