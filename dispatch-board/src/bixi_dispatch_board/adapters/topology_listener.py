"""Hears the Cassandra driver's node up, down, added and removed events."""

from collections.abc import Callable
from typing import Any

from cassandra.policies import HostStateListener


class TopologyListener(HostStateListener):
    """Calls back whenever the driver sees a node change state."""

    def __init__(self, changed: Callable[[], None]) -> None:
        """Keep the callback.

        Args:
            changed: Called on every event. It must return quickly, since it runs on the
                driver's own thread.
        """
        self._changed = changed

    def on_up(self, host: Any) -> None:
        """A node came back.

        Args:
            host: The node.
        """
        self._changed()

    def on_down(self, host: Any) -> None:
        """A node went down.

        Args:
            host: The node.
        """
        self._changed()

    def on_add(self, host: Any) -> None:
        """A node joined.

        Args:
            host: The node.
        """
        self._changed()

    def on_remove(self, host: Any) -> None:
        """A node left.

        Args:
            host: The node.
        """
        self._changed()
