"""Leases kept in agent_leases with lightweight transactions."""

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

from bixi_common.adapters.logged_reader import LoggedReader

from bixi_dispatch_agents.domain.lease_row import LeaseRow

# Lightweight transactions commit at QUORUM, with their Paxos round at SERIAL.
LEVEL = "QUORUM"
_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)


class CassandraLeaseStore:
    """Claims with IF NOT EXISTS, renews and releases with IF holder = ?, all with a TTL."""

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
        # Each lease keeps the time it was first claimed, rewritten on renewal so the cell
        # lives as long as the lease.
        self._acquired: dict[str, datetime] = {}
        self._scan = session.prepare(
            "SELECT lease, holder, WRITETIME(holder) AS renewed_us FROM agent_leases"
        )
        self._heartbeat = session.prepare(
            "INSERT INTO agent_leases (lease, holder, acquired_at) VALUES (?, ?, ?) USING TTL ?"
        )
        self._claim = session.prepare(
            "INSERT INTO agent_leases (lease, holder, acquired_at) VALUES (?, ?, ?) "
            "IF NOT EXISTS USING TTL ?"
        )
        self._renew = session.prepare(
            "UPDATE agent_leases USING TTL ? SET holder = ?, acquired_at = ? "
            "WHERE lease = ? IF holder = ?"
        )
        self._release = session.prepare("DELETE FROM agent_leases WHERE lease = ? IF holder = ?")

    def leases(self) -> list[LeaseRow] | None:
        """Read every live lease.

        Returns:
            The leases, or None if the read failed.
        """
        rows = self._reader.run(self._scan, None, "scan_leases", LEVEL)
        if rows is None:
            return None
        return [
            LeaseRow(
                lease=row.lease,
                holder=row.holder,
                renewed_at=None
                if row.renewed_us is None
                else _EPOCH + timedelta(microseconds=row.renewed_us),
            )
            for row in rows
            if row.holder is not None
        ]

    def heartbeat(self, holder: str, ttl_seconds: int) -> bool | None:
        """Mark this agent as alive, with a plain write since only it writes its own mark.

        Args:
            holder: ID of this agent.
            ttl_seconds: Time after which the mark expires.

        Returns:
            True if written, or None if the write failed.
        """
        values = (f"agent:{holder}", holder, self._clock(), ttl_seconds)
        rows = self._reader.run(self._heartbeat, values, "heartbeat", LEVEL)
        return None if rows is None else True

    def claim(self, lease: str, holder: str, ttl_seconds: int) -> bool | None:
        """Take a lease if nobody holds it.

        Args:
            lease: Name of the lease.
            holder: ID of this agent.
            ttl_seconds: Time after which the lease expires unless renewed.

        Returns:
            Whether the lease was taken, or None if the request failed.
        """
        now = self._clock()
        values = (lease, holder, now, ttl_seconds)
        applied = self._applied(self._reader.run(self._claim, values, "claim_lease", LEVEL))
        if applied:
            self._acquired[lease] = now
        return applied

    def renew(self, lease: str, holder: str, ttl_seconds: int) -> bool | None:
        """Extend a lease this agent holds.

        Args:
            lease: Name of the lease.
            holder: ID of this agent.
            ttl_seconds: New time to expiry.

        Returns:
            Whether this agent still held it, or None if the request failed.
        """
        acquired = self._acquired.setdefault(lease, self._clock())
        values = (ttl_seconds, holder, acquired, lease, holder)
        applied = self._applied(self._reader.run(self._renew, values, "renew_lease", LEVEL))
        if applied is False:
            self._acquired.pop(lease, None)
        return applied

    def release(self, lease: str, holder: str) -> bool | None:
        """Give up a lease this agent holds.

        Args:
            lease: Name of the lease.
            holder: ID of this agent.

        Returns:
            Whether it was released, or None if the request failed.
        """
        self._acquired.pop(lease, None)
        rows = self._reader.run(self._release, (lease, holder), "release_lease", LEVEL)
        return self._applied(rows)

    @staticmethod
    def _applied(rows: list[Any] | None) -> bool | None:
        """Read the applied column of a lightweight transaction's result.

        Args:
            rows: The result rows, or None if the request failed.

        Returns:
            Whether the transaction applied, or None if the request failed.
        """
        if rows is None:
            return None
        return bool(rows and rows[0][0])
