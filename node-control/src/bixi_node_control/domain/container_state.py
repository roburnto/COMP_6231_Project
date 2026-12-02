"""A container's state as Docker reports it."""

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class ContainerState:
    """Whether a container exists and runs.

    Attributes:
        name: The container's name.
        exists: Whether Docker knows it.
        running: Whether it runs now.
        status: Docker's status, such as "running" or "exited", or "missing".
        exit_code: Its last exit code, or None if it never exited or does not exist.
        started_at: When it last started, as Docker reports it, or None.
        finished_at: When it last stopped, as Docker reports it, or None.
    """

    name: str
    exists: bool
    running: bool
    status: str
    exit_code: int | None = None
    started_at: str | None = None
    finished_at: str | None = None

    @classmethod
    def missing(cls, name: str) -> "ContainerState":
        """Describe a container Docker does not know.

        Args:
            name: The container's name.

        Returns:
            The state.
        """
        return cls(name=name, exists=False, running=False, status="missing")

    def to_dict(self) -> dict[str, Any]:
        """Convert the state to JSON-compatible values.

        Returns:
            The state.
        """
        return {
            "name": self.name,
            "exists": self.exists,
            "running": self.running,
            "status": self.status,
            "exit_code": self.exit_code,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
        }
