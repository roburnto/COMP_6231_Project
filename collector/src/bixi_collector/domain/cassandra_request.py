"""A database request waiting to be sent."""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class CassandraRequest:
    """One prepared statement and the values to bind to it.

    Attributes:
        operation: Short name of what the request does, used in the request log.
        statement: The prepared statement.
        parameters: Values bound to the statement's markers.
        consistency: Name of the consistency level, which is also its execution profile.
    """

    operation: str
    statement: Any
    parameters: Sequence[Any]
    consistency: str
