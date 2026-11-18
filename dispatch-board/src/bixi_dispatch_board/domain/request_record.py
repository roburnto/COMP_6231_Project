"""The outcome of one database request."""

from dataclasses import dataclass
from datetime import datetime
from typing import Any


@dataclass(frozen=True)
class RequestRecord:
    """One finished request, as written to a request log.

    Attributes:
        time: UTC time the request was sent.
        operation: Short name of what the request did.
        consistency: Consistency level the request used.
        success: Whether the request succeeded.
        latency_ms: Time from sending the request to its result.
        error: Name of the error type if the request failed.
    """

    time: datetime
    operation: str
    consistency: str
    success: bool
    latency_ms: float
    error: str | None = None

    def to_dict(self) -> dict[str, Any]:
        """Convert the record to JSON-compatible values.

        Returns:
            The record, with the time in ISO 8601 format.
        """
        return {
            "time": self.time.isoformat(),
            "operation": self.operation,
            "consistency": self.consistency,
            "success": self.success,
            "latency_ms": round(self.latency_ms, 3),
            "error": self.error,
        }
