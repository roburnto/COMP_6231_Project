"""Tests for LeaseManager against an in-memory lease table with expiry."""

from datetime import UTC, datetime, timedelta

from bixi_dispatch_agents.services.lease_manager import LeaseManager
from memory_leases import MemoryLeases

ZONES = ["a", "b", "c", "d"]
START = datetime(2026, 11, 26, 17, 0, tzinfo=UTC)


class Clock:
    """A clock the test moves forward by hand.

    Attributes:
        now: The current time.
    """

    def __init__(self) -> None:
        """Start at a fixed time."""
        self.now = START

    def __call__(self) -> datetime:
        """Return the current time.

        Returns:
            The time.
        """
        return self.now


def test_two_agents_split_the_zones_without_overlap() -> None:
    """Each agent ends up with half the zones, and no zone has two holders."""
    clock = Clock()
    store = MemoryLeases(clock)
    one = LeaseManager(store, "one", ZONES, ttl_seconds=30, clock=clock)
    two = LeaseManager(store, "two", ZONES, ttl_seconds=30, clock=clock)

    one.cycle()
    two.cycle()
    clock.now += timedelta(seconds=10)
    held_one, _ = one.cycle()
    held_two, _ = two.cycle()

    assert len(held_one) == len(held_two) == 2
    assert not set(held_one) & set(held_two)


def test_a_dead_agent_zones_are_taken_over_after_its_ttl() -> None:
    """When one agent stops renewing, the other claims its zones once the leases expire."""
    clock = Clock()
    store = MemoryLeases(clock)
    one = LeaseManager(store, "one", ZONES, ttl_seconds=30, clock=clock)
    two = LeaseManager(store, "two", ZONES, ttl_seconds=30, clock=clock)
    two.cycle()
    one.cycle()
    two.cycle()
    one.cycle()
    lost = set(one.held)
    assert len(lost) == 2
    takeovers = []
    for _ in range(4):
        clock.now += timedelta(seconds=10)
        _, found = two.cycle()
        takeovers.extend(found)

    assert set(two.held) == set(ZONES)
    assert {t.zone for t in takeovers} == lost
    assert all(t.previous_holder == "one" and 30 <= t.seconds <= 40 for t in takeovers)


def test_keeps_zones_through_a_short_outage_and_drops_them_after_expiry() -> None:
    """Failed renewals keep a zone until its lease would have expired, then give it up."""
    clock = Clock()
    store = MemoryLeases(clock)
    one = LeaseManager(store, "one", ZONES, ttl_seconds=30, clock=clock)
    one.cycle()

    store.down = True
    clock.now += timedelta(seconds=20)
    during, _ = one.cycle()
    clock.now += timedelta(seconds=20)
    after, _ = one.cycle()

    assert during == sorted(ZONES)
    assert after == []


def test_a_new_agent_gets_a_share_after_others_release() -> None:
    """Starting another agent makes the first release zones for it to claim."""
    clock = Clock()
    store = MemoryLeases(clock)
    one = LeaseManager(store, "one", ZONES, ttl_seconds=30, clock=clock)
    one.cycle()
    assert len(one.held) == 4

    two = LeaseManager(store, "two", ZONES, ttl_seconds=30, clock=clock)
    two.cycle()
    clock.now += timedelta(seconds=10)
    one.cycle()
    two.cycle()

    assert len(one.held) == len(two.held) == 2
    one.release_all()
    assert one.held == []
    assert all(not k.startswith("zone:") or v[0] == "two" for k, v in store.rows.items())
