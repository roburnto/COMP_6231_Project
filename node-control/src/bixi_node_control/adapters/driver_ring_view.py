"""The ring counted from the Cassandra driver's cluster metadata."""

from typing import Any


class DriverRingView:
    """Counts nodes up from the driver's view, with no request to Cassandra."""

    def __init__(self, session: Any) -> None:
        """Keep the driver's metadata.

        Args:
            session: An open session.
        """
        self._metadata = session.cluster.metadata

    def counts(self) -> tuple[int, int]:
        """Count the nodes.

        Returns:
            The nodes up and the nodes in the ring.
        """
        hosts = list(self._metadata.all_hosts())
        return sum(1 for host in hosts if host.is_up), len(hosts)
