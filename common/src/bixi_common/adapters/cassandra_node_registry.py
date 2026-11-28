"""Node announcements kept in node_registry."""

from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from typing import Any

from bixi_common.adapters.logged_reader import LoggedReader
from bixi_common.domain.node_record import NodeRecord

LEVEL = "QUORUM"


class CassandraNodeRegistry:
    """Adds each role to its node's row with a TTL, so a stopped role drops out on its own.

    Each element of the roles set and capabilities map carries its own TTL, so the roles of one
    node, announced by separate containers, expire independently.
    """

    def __init__(
        self,
        session: Any,
        reader: LoggedReader,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        """Prepare the statements.

        Args:
            session: An open session, with one execution profile per consistency level.
            reader: Sends and logs each request.
            clock: Current UTC time.
        """
        self._reader = reader
        self._clock = clock
        self._announce = session.prepare(
            "UPDATE node_registry USING TTL ? SET roles = roles + ?, "
            "capabilities = capabilities + ?, seen_at = ? WHERE node_id = ?"
        )
        self._scan = session.prepare(
            "SELECT node_id, roles, capabilities, seen_at FROM node_registry"
        )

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
        values = (ttl_seconds, {role}, dict(capabilities), self._clock(), node_id)
        rows = self._reader.run(self._announce, values, "announce_role", LEVEL)
        return None if rows is None else True

    def nodes(self) -> list[NodeRecord] | None:
        """Read every live node.

        Returns:
            The nodes with at least one live role, or None if the read failed.
        """
        rows = self._reader.run(self._scan, None, "scan_nodes", LEVEL)
        if rows is None:
            return None
        return [
            NodeRecord(
                node_id=row.node_id,
                roles=frozenset(row.roles or ()),
                capabilities=dict(row.capabilities or {}),
                seen_at=None if row.seen_at is None else row.seen_at.replace(tzinfo=UTC),
            )
            for row in rows
            if row.roles
        ]
