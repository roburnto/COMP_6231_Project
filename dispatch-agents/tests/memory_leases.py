"""In-memory stand-in for agent_leases, shared by the lease tests."""

from collections.abc import Callable
from datetime import datetime, timedelta

from bixi_common.domain.lease_row import LeaseRow


class MemoryLeases:
    """Behaves like agent_leases with TTLs and conditional writes.

    Attributes:
        rows: Lease name to (holder, written at, expires at).
        down: Whether every request fails, as when too few replicas are up.
    """

    def __init__(self, clock: Callable[[], datetime]) -> None:
        """Initialize an empty table.

        Args:
            clock: Shared time source.
        """
        self._clock = clock
        self.rows: dict[str, tuple[str, datetime, datetime]] = {}
        self.down = False

    def _live(self) -> dict[str, tuple[str, datetime, datetime]]:
        """Drop expired rows.

        Returns:
            The rows that have not expired.
        """
        now = self._clock()
        self.rows = {k: v for k, v in self.rows.items() if v[2] > now}
        return self.rows

    def leases(self) -> list[LeaseRow] | None:
        """Return every live lease.

        Returns:
            The leases, or None when down.
        """
        if self.down:
            return None
        return [LeaseRow(k, h, w) for k, (h, w, _) in self._live().items()]

    def heartbeat(self, holder: str, ttl_seconds: int) -> bool | None:
        """Write an agent's mark.

        Args:
            holder: The agent.
            ttl_seconds: Lifetime of the mark.

        Returns:
            True, or None when down.
        """
        if self.down:
            return None
        now = self._clock()
        self.rows[f"agent:{holder}"] = (holder, now, now + timedelta(seconds=ttl_seconds))
        return True

    def claim(self, lease: str, holder: str, ttl_seconds: int) -> bool | None:
        """Insert if absent.

        Args:
            lease: The lease.
            holder: The agent.
            ttl_seconds: Lifetime of the lease.

        Returns:
            Whether it applied, or None when down.
        """
        if self.down:
            return None
        if lease in self._live():
            return False
        now = self._clock()
        self.rows[lease] = (holder, now, now + timedelta(seconds=ttl_seconds))
        return True

    def renew(self, lease: str, holder: str, ttl_seconds: int) -> bool | None:
        """Update if held by the agent.

        Args:
            lease: The lease.
            holder: The agent.
            ttl_seconds: New lifetime.

        Returns:
            Whether it applied, or None when down.
        """
        if self.down:
            return None
        row = self._live().get(lease)
        if row is None or row[0] != holder:
            return False
        now = self._clock()
        self.rows[lease] = (holder, now, now + timedelta(seconds=ttl_seconds))
        return True

    def release(self, lease: str, holder: str) -> bool | None:
        """Delete if held by the agent.

        Args:
            lease: The lease.
            holder: The agent.

        Returns:
            Whether it applied, or None when down.
        """
        if self.down:
            return None
        row = self._live().get(lease)
        if row is None or row[0] != holder:
            return False
        del self.rows[lease]
        return True
