"""Tests for SuspectClaims against an in-memory lease table."""

from datetime import UTC, date, datetime, timedelta

from bixi_common.domain.station import Station
from bixi_common.domain.station_status import StationStatus

from bixi_dispatch_agents.domain.suspect import Suspect
from bixi_dispatch_agents.services.suspect_claims import SuspectClaims
from memory_leases import MemoryLeases

# 15:00 in Montreal, nine hours before midnight.
NOW = datetime(2026, 11, 13, 20, 0, tzinfo=UTC)
DAY = date(2026, 11, 13)


class Clock:
    """A clock the test moves forward by hand.

    Attributes:
        now: The current time.
    """

    def __init__(self) -> None:
        """Start at a fixed time."""
        self.now = NOW

    def __call__(self) -> datetime:
        """Return the current time.

        Returns:
            The time.
        """
        return self.now


def suspect(station_id: str) -> Suspect:
    """Build a stuck-report suspect.

    Args:
        station_id: The station.

    Returns:
        The suspect.
    """
    station = Station(station_id, f"S{station_id}", "Ville-Marie", 45.5, -73.57)
    status = StationStatus(3, 7, True, True, True, NOW - timedelta(hours=30))
    return Suspect(station, status, "stuck_report", "No report for 30 hours.")


SUSPECTS = [suspect("a"), suspect("b"), suspect("c")]


def test_agents_split_the_suspects_without_overlap() -> None:
    """Each agent takes up to its limit of suspects that no other agent holds, in order."""
    clock = Clock()
    leases = MemoryLeases(clock)
    one = SuspectClaims(leases, "one", 600, clock)
    two = SuspectClaims(leases, "two", 600, clock)

    first = one.claim(DAY, SUSPECTS, limit=2)
    second = two.claim(DAY, SUSPECTS, limit=2)

    assert [s.station.station_id for s in first] == ["a", "b"]
    assert [s.station.station_id for s in second] == ["c"]
    assert leases.rows["suspect:2026-11-13:c"][0] == "two"


def test_a_dead_agents_claim_expires_and_another_agent_takes_it() -> None:
    """A suspect claimed by an agent that never finishes is free again after the TTL."""
    clock = Clock()
    leases = MemoryLeases(clock)
    SuspectClaims(leases, "dead", 600, clock).claim(DAY, SUSPECTS[:1], limit=1)
    survivor = SuspectClaims(leases, "alive", 600, clock)

    assert survivor.claim(DAY, SUSPECTS[:1], limit=1) == []
    clock.now = NOW + timedelta(seconds=601)
    assert [s.station.station_id for s in survivor.claim(DAY, SUSPECTS[:1], limit=1)] == ["a"]


def test_a_finished_suspect_stays_claimed_until_midnight() -> None:
    """Once a verdict is in, no agent investigates the station again that day."""
    clock = Clock()
    leases = MemoryLeases(clock)
    one = SuspectClaims(leases, "one", 600, clock)
    one.claim(DAY, SUSPECTS[:1], limit=1)

    one.finish(DAY, "a")

    _, _, expires = leases.rows["suspect:2026-11-13:a"]
    assert expires == datetime(2026, 11, 14, 5, 0, tzinfo=UTC)
    clock.now = NOW + timedelta(hours=8)
    assert SuspectClaims(leases, "two", 600, clock).claim(DAY, SUSPECTS[:1], limit=1) == []


def test_no_claim_without_quorum() -> None:
    """A claim whose transaction fails is not taken, so no suspect is investigated twice."""
    clock = Clock()
    leases = MemoryLeases(clock)
    leases.down = True

    assert SuspectClaims(leases, "one", 600, clock).claim(DAY, SUSPECTS, limit=3) == []
