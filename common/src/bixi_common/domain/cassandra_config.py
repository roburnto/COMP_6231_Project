"""How to reach the Cassandra cluster."""

from dataclasses import dataclass


@dataclass(frozen=True)
class CassandraConfig:
    """Connection settings shared by every service that talks to Cassandra.

    Attributes:
        contact_points: Nodes used to discover the cluster.
        local_dc: Name of the data centre.
        keyspace: Keyspace holding the tables.
        request_timeout_seconds: Client-side timeout for each request.
    """

    contact_points: tuple[str, ...]
    local_dc: str
    keyspace: str
    request_timeout_seconds: int
