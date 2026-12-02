"""What happened when an action was asked for."""

from dataclasses import dataclass
from datetime import datetime
from typing import Any


@dataclass(frozen=True)
class ActionResult:
    """The outcome of one request, also written to the audit log.

    Attributes:
        at: UTC time of the request.
        node_id: The node that ran it.
        action: The action's name.
        ok: Whether it was done.
        message: What was done, or why it was refused or failed.
        forced: Whether the ring guard was overridden.
        seconds: Time the operation took.
    """

    at: datetime
    node_id: str
    action: str
    ok: bool
    message: str
    forced: bool = False
    seconds: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        """Convert the result to JSON-compatible values.

        Returns:
            The result, with the time in ISO 8601 format.
        """
        return {
            "at": self.at.isoformat(),
            "node_id": self.node_id,
            "action": self.action,
            "ok": self.ok,
            "message": self.message,
            "forced": self.forced,
            "seconds": round(self.seconds, 2),
        }
