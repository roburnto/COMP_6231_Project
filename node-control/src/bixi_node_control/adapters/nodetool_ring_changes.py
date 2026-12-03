"""The ring's changes read from nodetool status inside a Cassandra container."""

import re

from bixi_node_control.ports.container_engine import ContainerEngine

# nodetool status starts each node's line with its status (U or D) and state (N, J, L or M).
CHANGING = re.compile(r"^[UD][JLM]\s", re.MULTILINE)
TIMEOUT_SECONDS = 30


class NodetoolRingChanges:
    """Runs nodetool status in a container and looks for a node in the J, L or M state."""

    def __init__(self, engine: ContainerEngine) -> None:
        """Keep the engine that runs commands in containers.

        Args:
            engine: Runs nodetool.
        """
        self._engine = engine

    def changing(self, container: str) -> bool:
        """Check for a node joining, leaving or moving.

        Args:
            container: A running Cassandra container on this machine to ask.

        Returns:
            Whether any node is joining, leaving or moving. False if nodetool can't answer,
            so a failed check never blocks the console.
        """
        try:
            code, output = self._engine.exec(container, ["nodetool", "status"], TIMEOUT_SECONDS)
        # A slow or missing nodetool must not take the guard down with it.
        except (OSError, RuntimeError):
            return False
        return code == 0 and CHANGING.search(output) is not None
