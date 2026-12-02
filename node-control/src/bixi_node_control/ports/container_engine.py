"""Interface for acting on this node's containers."""

from typing import Protocol

from bixi_node_control.domain.container_state import ContainerState


class ContainerEngine(Protocol):
    """Reads, starts, stops and kills containers by name.

    Every method raises OSError if Docker cannot be reached, and RuntimeError if Docker
    refuses the request.
    """

    def state(self, name: str) -> ContainerState:
        """Read a container's state.

        Args:
            name: The container's name.

        Returns:
            Its state, which says it is missing if Docker does not know it.
        """
        ...

    def start(self, name: str) -> None:
        """Start a container, doing nothing if it runs already.

        Args:
            name: The container's name.
        """
        ...

    def stop(self, name: str, timeout_seconds: int) -> None:
        """Stop a container gracefully, doing nothing if it is stopped already.

        Args:
            name: The container's name.
            timeout_seconds: Time allowed before Docker kills it.
        """
        ...

    def exec(self, name: str, command: list[str], timeout_seconds: int) -> tuple[int, str]:
        """Run a command inside a running container and wait for it.

        Args:
            name: The container's name.
            command: The command and its arguments.
            timeout_seconds: Time allowed.

        Returns:
            The exit code and the end of its output.
        """
        ...

    def kill(self, name: str) -> None:
        """Kill a running container at once, as a crash would.

        Args:
            name: The container's name.
        """
        ...
