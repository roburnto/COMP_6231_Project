"""One action the demo console may ask a node to run."""

from dataclasses import dataclass
from typing import Any

STOP = "stop"
START = "start"
KILL = "kill"


@dataclass(frozen=True)
class Action:
    """A fixed operation on one of this node's own containers.

    Attributes:
        name: The action's name in requests, such as "cassandra-stop".
        label: The button's text.
        container: The container acted on.
        operation: STOP, START or KILL.
        stops_cassandra: Whether it takes this node's Cassandra down, so the ring guard applies.
        job: Whether it starts a batch job, of which only one may run at a time.
    """

    name: str
    label: str
    container: str
    operation: str
    stops_cassandra: bool = False
    job: bool = False

    def to_dict(self) -> dict[str, Any]:
        """Convert the action to JSON-compatible values.

        Returns:
            The action.
        """
        return {
            "name": self.name,
            "label": self.label,
            "container": self.container,
            "operation": self.operation,
            "stops_cassandra": self.stops_cassandra,
            "job": self.job,
        }
