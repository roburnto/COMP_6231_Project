"""Interface for the table where every node advertises its roles and capabilities."""

from collections.abc import Mapping
from typing import Protocol

from bixi_common.domain.node_record import NodeRecord


class NodeRegistry(Protocol):
    """Lets each role process announce itself, and anyone discover the live nodes.

    Every method returns None when the request itself failed.
    """

    def announce(
        self, node_id: str, role: str, capabilities: Mapping[str, str], ttl_seconds: int
    ) -> bool | None:
        """Add a role and its capabilities to a node's entry, expiring unless announced again.

        Args:
            node_id: ID of the node the process runs on.
            role: Name of the role.
            capabilities: What the role offers others, possibly empty.
            ttl_seconds: Time after which the role and capabilities disappear.

        Returns:
            True if written, or None if the write failed.
        """
        ...

    def nodes(self) -> list[NodeRecord] | None:
        """Read every live node.

        Returns:
            The nodes, or None if the read failed.
        """
        ...
