"""Connection settings passed to Ray tasks."""

from dataclasses import dataclass


@dataclass(frozen=True)
class CassandraConfig:
    """How a task connects to Cassandra.

    Attributes:
        contact_points: Nodes used to discover the cluster.
        local_dc: Name of the data centre.
        keyspace: Keyspace holding the tables.
        concurrency: Requests a reader or writer may have in flight.
    """

    contact_points: tuple[str, ...]
    local_dc: str
    keyspace: str
    concurrency: int
