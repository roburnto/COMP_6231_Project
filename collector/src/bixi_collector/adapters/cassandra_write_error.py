"""Error raised when some writes of a snapshot fail."""


class CassandraWriteError(Exception):
    """Raised when at least one write for a snapshot did not succeed."""
