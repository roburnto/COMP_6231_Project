"""One Ray node as the Ray dashboard lists it."""

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class RayNode:
    """A node that joined the Ray cluster, alive or dead.

    Attributes:
        address: The node's IP address.
        alive: Whether Ray sees it as alive.
        head: Whether it is the head node.
        cpus: CPUs it offers to tasks. The head and job drivers offer none.
    """

    address: str
    alive: bool
    head: bool
    cpus: float

    def to_dict(self) -> dict[str, Any]:
        """Convert the node to JSON-compatible values.

        Returns:
            The node.
        """
        return {"address": self.address, "alive": self.alive, "head": self.head, "cpus": self.cpus}
