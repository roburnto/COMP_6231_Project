"""Tests for RoleLease with an in-memory lease table."""

from datetime import UTC, datetime, timedelta

from bixi_common.domain.lease_row import LeaseRow
from bixi_common.services.role_lease import RoleLease

START = datetime(2026, 11, 27, 12, 0, tzinfo=UTC)


class Clock:
    """A clock moved by hand.

    Attributes:
        now: The current time.
    """

    def __init__(self) -> None:
        """Start at START."""
        self.now = START

    def __call__(self) -> datetime:
        """Return the current time.

        Returns:
            The current time.
        """
        return self.now


class MemoryLeaseStore:
    """Leases in a dictionary, with expiry by the shared clock.

    Attributes:
        rows: Holder and expiry by lease.
        down: Whether every request fails.
    """

    def __init__(self, clock: Clock) -> None:
        """Start with no leases.

        Args:
            clock: The shared clock.
        """
        self._clock = clock
        self.rows: dict[str, tuple[str, datetime, datetime]] = {}
        self.down = False

    def _live(self) -> dict[str, tuple[str, datetime, datetime]]:
        """Drop expired leases.

        Returns:
            The live leases.
        """
        self.rows = {k: v for k, v in self.rows.items() if v[1] > self._clock()}
        return self.rows

    def leases(self) -> list[LeaseRow] | None:
        """Read every live lease.

        Returns:
            The leases, or None when down.
        """
        if self.down:
            return None
        return [LeaseRow(k, v[0], v[2]) for k, v in self._live().items()]

    def heartbeat(self, holder: str, ttl_seconds: int) -> bool | None:
        """Not used by roles.

        Args:
            holder: ID.
            ttl_seconds: TTL.

        Returns:
            True.
        """
        return True

    def claim(self, lease: str, holder: str, ttl_seconds: int) -> bool | None:
        """Take a free lease.

        Args:
            lease: Name.
            holder: ID.
            ttl_seconds: TTL.

        Returns:
            Whether taken, or None when down.
        """
        if self.down:
            return None
        if lease in self._live():
            return False
        now = self._clock()
        self.rows[lease] = (holder, now + timedelta(seconds=ttl_seconds), now)
        return True

    def renew(self, lease: str, holder: str, ttl_seconds: int) -> bool | None:
        """Extend a lease held by the holder.

        Args:
            lease: Name.
            holder: ID.
            ttl_seconds: TTL.

        Returns:
            Whether still held, or None when down.
        """
        if self.down:
            return None
        row = self._live().get(lease)
        if row is None or row[0] != holder:
            return False
        now = self._clock()
        self.rows[lease] = (holder, now + timedelta(seconds=ttl_seconds), now)
        return True

    def release(self, lease: str, holder: str) -> bool | None:
        """Drop a lease held by the holder.

        Args:
            lease: Name.
            holder: ID.

        Returns:
            Whether released.
        """
        if self.rows.get(lease, ("",))[0] == holder:
            del self.rows[lease]
            return True
        return False


def test_only_one_holder_and_failover_after_ttl() -> None:
    """A second process waits on standby, then takes over once the holder stops renewing."""
    clock = Clock()
    store = MemoryLeaseStore(clock)
    first = RoleLease(store, "collector", "node-1", 30, clock)
    second = RoleLease(store, "collector", "node-2", 30, clock)

    assert first.cycle() is True
    assert second.cycle() is False
    clock.now += timedelta(seconds=10)
    assert first.cycle() is True
    assert second.cycle() is False

    # node-1 dies, so its last renewal at +10 s expires at +40 s.
    clock.now += timedelta(seconds=25)
    assert second.cycle() is False
    clock.now += timedelta(seconds=10)
    assert second.cycle() is True
    assert second.takeover_seconds == 35
    assert first.cycle() is False


def test_holder_keeps_the_role_through_a_failed_renewal_until_expiry() -> None:
    """Nobody else can claim before expiry, so a holder keeps working through short outages."""
    clock = Clock()
    store = MemoryLeaseStore(clock)
    lease = RoleLease(store, "collector", "node-1", 30, clock)
    assert lease.cycle() is True

    store.down = True
    clock.now += timedelta(seconds=20)
    assert lease.cycle() is True
    clock.now += timedelta(seconds=15)
    assert lease.cycle() is False
    assert lease.held is False


def test_release_frees_the_role_at_once() -> None:
    """A clean stop hands the role over without waiting for the TTL."""
    clock = Clock()
    store = MemoryLeaseStore(clock)
    first = RoleLease(store, "collector", "node-1", 30, clock)
    second = RoleLease(store, "collector", "node-2", 30, clock)
    assert first.cycle() is True

    first.release()
    assert second.cycle() is True
