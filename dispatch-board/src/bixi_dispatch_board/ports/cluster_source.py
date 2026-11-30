"""Interface for reading the cluster's ring."""

from datetime import date
from typing import Protocol

from bixi_dispatch_board.domain.replica_set import ReplicaSet
from bixi_dispatch_board.domain.ring_host import RingHost


class ClusterSource(Protocol):
    """Reads the token ring as the client sees it."""

    def hosts(self) -> list[RingHost]:
        """Read the nodes in the ring.

        Returns:
            Every known node, with its state and ownership.
        """
        ...

    def replicas(self, station_id: str, day: date) -> ReplicaSet:
        """Find the nodes holding one station-day partition.

        Args:
            station_id: The station.
            day: The local day.

        Returns:
            The partition's token and replicas.
        """
        ...
