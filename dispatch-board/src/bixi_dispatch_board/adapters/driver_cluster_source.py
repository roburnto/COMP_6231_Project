"""The token ring read from the Cassandra driver's cluster metadata."""

from collections import Counter
from datetime import date
from typing import Any

from bixi_dispatch_board.domain.replica_set import ReplicaSet
from bixi_dispatch_board.domain.ring_host import RingHost
from bixi_dispatch_board.services.ring_ownership import effective_ownership


class DriverClusterSource:
    """Reads hosts, tokens and replicas from the driver, with no request to Cassandra.

    The driver keeps this metadata current from Cassandra's topology and status events, so it
    shows a node going down, coming back or joining without running nodetool.
    """

    def __init__(self, session: Any, keyspace: str) -> None:
        """Prepare the statement whose partition key gives a station-day's routing key.

        Args:
            session: An open session.
            keyspace: Keyspace whose replication decides the replicas.
        """
        self._metadata = session.cluster.metadata
        self._keyspace = keyspace
        self._history = session.prepare(
            "SELECT reported_at FROM station_status_history WHERE station_id = ? AND day = ?"
        )

    def hosts(self) -> list[RingHost]:
        """Read the nodes in the ring.

        Returns:
            Every known node, with its state and effective ownership, ordered by address.
        """
        token_map = self._metadata.token_map
        tokens: Counter[str] = Counter()
        ownership: dict[str, float] = {}
        if token_map is not None and token_map.ring:
            ring = list(token_map.ring)
            for token in ring:
                tokens[str(token_map.token_to_host_owner[token].address)] += 1
            ownership = effective_ownership(
                [token.value for token in ring],
                [
                    {str(host.address) for host in token_map.get_replicas(self._keyspace, token)}
                    for token in ring
                ],
            )
        hosts = [
            RingHost(
                address=str(host.address),
                datacenter=host.datacenter,
                rack=host.rack,
                up=host.is_up,
                tokens=tokens.get(str(host.address), 0),
                ownership=ownership.get(str(host.address), 0.0) if ownership else None,
            )
            for host in self._metadata.all_hosts()
        ]
        return sorted(hosts, key=lambda host: host.address)

    def replicas(self, station_id: str, day: date) -> ReplicaSet:
        """Find the nodes holding one station-day partition.

        Args:
            station_id: The station.
            day: The local day.

        Returns:
            The partition's token and replicas, as nodetool getendpoints gives them.
        """
        key = self._history.bind((station_id, day)).routing_key
        token = self._metadata.token_map.token_class.from_key(key)
        hosts = self._metadata.get_replicas(self._keyspace, key)
        return ReplicaSet(
            station_id=station_id,
            day=day,
            token=token.value,
            replicas=tuple(str(host.address) for host in hosts),
        )
