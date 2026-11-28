"""Holding one single-holder role through a lease, with failover to another node."""

import logging
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

from bixi_common.domain.lease_row import LeaseRow
from bixi_common.ports.lease_store import LeaseStore

logger = logging.getLogger(__name__)

ROLE_PREFIX = "role:"


class RoleLease:
    """Claims, renews and gives up the lease of one role, such as the collector.

    Exactly one process holds a role at a time. The holder renews every cycle, and if it dies
    its lease expires after one TTL, so another process claims the role. If a renewal cannot
    reach enough replicas, the holder keeps the role until its own record of the expiry passes,
    since no other process can claim it before then either.
    """

    def __init__(
        self,
        store: LeaseStore,
        role: str,
        holder: str,
        ttl_seconds: int,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        """Initialize the lease, not yet held.

        Args:
            store: The lease table.
            role: Name of the role.
            holder: ID of this process.
            ttl_seconds: Lease lifetime without renewal.
            clock: Current UTC time.
        """
        self._store = store
        self._lease = ROLE_PREFIX + role
        self._role = role
        self._holder = holder
        self._ttl = ttl_seconds
        self._clock = clock
        self._expiry: datetime | None = None
        self._last_seen: LeaseRow | None = None
        self.takeover_seconds: float | None = None

    @property
    def held(self) -> bool:
        """Whether this process holds the role."""
        return self._expiry is not None

    def cycle(self) -> bool:
        """Renew the role if held, otherwise try to claim it.

        Returns:
            Whether this process holds the role after the cycle.
        """
        now = self._clock()
        if self._expiry is not None:
            return self._renew(now)
        rows = self._store.leases()
        if rows is None:
            return False
        current = next((row for row in rows if row.lease == self._lease), None)
        if current is not None:
            self._last_seen = current
            return False
        if not self._store.claim(self._lease, self._holder, self._ttl):
            return False
        self._expiry = now + timedelta(seconds=self._ttl)
        previous = self._last_seen
        if previous is not None and previous.holder != self._holder and previous.renewed_at:
            self.takeover_seconds = (now - previous.renewed_at).total_seconds()
            logger.info(
                "Took over role %s from %s after %.1f s",
                self._role,
                previous.holder,
                self.takeover_seconds,
            )
        else:
            logger.info("Claimed role %s", self._role)
        return True

    def release(self) -> None:
        """Give up the role, so another process can claim it without waiting for expiry."""
        if self._expiry is not None:
            self._store.release(self._lease, self._holder)
            self._expiry = None

    def _renew(self, now: datetime) -> bool:
        """Renew the held role.

        Args:
            now: Time of the cycle.

        Returns:
            Whether the role is still held.
        """
        renewed = self._store.renew(self._lease, self._holder, self._ttl)
        if renewed:
            self._expiry = now + timedelta(seconds=self._ttl)
            return True
        if renewed is False:
            logger.info("Lost role %s to another holder", self._role)
            self._expiry = None
            return False
        if self._expiry is not None and self._expiry <= now:
            logger.warning("Dropped role %s, since it could not be renewed in time", self._role)
            self._expiry = None
            return False
        return True
