"""Interface for recording every action asked for."""

from typing import Protocol

from bixi_node_control.domain.action_result import ActionResult


class AuditLog(Protocol):
    """Keeps one entry per request, done or refused."""

    def record(self, result: ActionResult) -> None:
        """Append one entry, never raising.

        Args:
            result: The outcome.
        """
        ...
