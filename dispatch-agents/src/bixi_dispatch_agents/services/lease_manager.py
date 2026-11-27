"""Sharing zones between agents through leases in Cassandra."""

import hashlib
import logging
import math
from collections.abc import Callable, Sequence
from datetime import UTC, datetime, timedelta

from bixi_dispatch_agents.domain.lease_row import LeaseRow
from bixi_dispatch_agents.domain.takeover import Takeover
from bixi_dispatch_agents.ports.lease_store import LeaseStore

logger = logging.getLogger(__name__)

ZONE_PREFIX = "zone:"
AGENT_PREFIX = "agent:"


class LeaseManager:
    """Keeps this agent's fair share of zones, with no coordinator.

    Each cycle the agent marks itself alive, renews the zones it holds, gives up zones beyond
    its fair share when more agents are alive, and claims free zones up to that share. A dead
    agent stops renewing, so its leases expire after one TTL and the others claim them. If a
    renewal cannot reach enough replicas, the agent keeps a zone until its own record of the
    lease's expiry passes, since no other agent can claim it before then either.
    """

    def __init__(
        self,
        store: LeaseStore,
        holder: str,
        zones: Sequence[str],
        ttl_seconds: int,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        """Initialize the manager holding no zones.

        Args:
            store: The lease table.
            holder: ID of this agent.
            zones: Every zone.
            ttl_seconds: Lease lifetime without renewal.
            clock: Current UTC time.
        """
        self._store = store
        self._holder = holder
        self._ttl = ttl_seconds
        self._clock = clock
        # Each agent tries free zones in its own order, so agents starting together rarely
        # compete for the same zone.
        self._zones = sorted(zones, key=lambda zone: self._rank(holder, zone))
        self._expiry: dict[str, datetime] = {}
        self._last_seen: dict[str, LeaseRow] = {}

    @property
    def held(self) -> list[str]:
        """Zones this agent holds, sorted by name."""
        return sorted(self._expiry)

    def cycle(self) -> tuple[list[str], list[Takeover]]:
        """Renew, rebalance and claim once.

        Returns:
            The zones held after the cycle, and any zones taken over from an expired holder.
        """
        now = self._clock()
        self._store.heartbeat(self._holder, self._ttl)
        rows = self._store.leases()
        zone_rows = None if rows is None else self._zone_rows(rows)
        mine = {zone for zone, row in (zone_rows or {}).items() if row.holder == self._holder}
        for zone in sorted(set(self._expiry) | mine):
            self._renew(zone, now)
        if zone_rows is None:
            logger.warning("Could not read leases, so no zones are claimed this cycle")
            return self.held, []
        members = {r.holder for r in rows if r.lease.startswith(AGENT_PREFIX)} | {self._holder}
        share = math.ceil(len(self._zones) / len(members))
        for zone in sorted(self._expiry, key=lambda z: self._rank(self._holder, z), reverse=True):
            if len(self._expiry) <= share:
                break
            # The lease is dropped locally even if the release fails, so it expires unrenewed.
            self._store.release(ZONE_PREFIX + zone, self._holder)
            del self._expiry[zone]
            logger.info(
                "Released %s to share %d zones among %d agents",
                zone,
                len(self._zones),
                len(members),
            )
        takeovers = self._claim_free(zone_rows, share, now)
        self._last_seen.update(zone_rows)
        return self.held, takeovers

    def release_all(self) -> None:
        """Give up every zone, so other agents can claim them without waiting for expiry."""
        for zone in self.held:
            self._store.release(ZONE_PREFIX + zone, self._holder)
        self._expiry.clear()

    def _renew(self, zone: str, now: datetime) -> None:
        """Renew one zone, or drop it if another agent holds it.

        Args:
            zone: The zone.
            now: Time of the cycle.
        """
        renewed = self._store.renew(ZONE_PREFIX + zone, self._holder, self._ttl)
        if renewed:
            self._expiry[zone] = now + timedelta(seconds=self._ttl)
        elif renewed is False:
            self._expiry.pop(zone, None)
            logger.info("Lost %s to another agent", zone)
        elif zone in self._expiry and self._expiry[zone] <= now:
            del self._expiry[zone]
            logger.warning("Dropped %s, since its lease could not be renewed before expiry", zone)

    def _claim_free(
        self, zone_rows: dict[str, LeaseRow], share: int, now: datetime
    ) -> list[Takeover]:
        """Claim zones nobody holds, up to this agent's share.

        Args:
            zone_rows: Live zone leases by zone.
            share: Zones this agent may hold.
            now: Time of the cycle.

        Returns:
            Zones taken over from an agent whose lease expired.
        """
        takeovers: list[Takeover] = []
        for zone in self._zones:
            if len(self._expiry) >= share:
                break
            if zone in zone_rows or zone in self._expiry:
                continue
            if not self._store.claim(ZONE_PREFIX + zone, self._holder, self._ttl):
                continue
            self._expiry[zone] = now + timedelta(seconds=self._ttl)
            previous = self._last_seen.get(zone)
            if previous is not None and previous.holder != self._holder and previous.renewed_at:
                seconds = (now - previous.renewed_at).total_seconds()
                takeovers.append(Takeover(zone, previous.holder, now, seconds))
                logger.info("Took over %s from %s after %.1f s", zone, previous.holder, seconds)
            else:
                logger.info("Claimed %s", zone)
        return takeovers

    @staticmethod
    def _zone_rows(rows: Sequence[LeaseRow]) -> dict[str, LeaseRow]:
        """Pick the zone leases out of every lease.

        Args:
            rows: Every live lease.

        Returns:
            Zone leases by zone name.
        """
        return {
            row.lease.removeprefix(ZONE_PREFIX): row
            for row in rows
            if row.lease.startswith(ZONE_PREFIX)
        }

    @staticmethod
    def _rank(holder: str, zone: str) -> str:
        """Order zones differently for each agent.

        Args:
            holder: ID of the agent.
            zone: The zone.

        Returns:
            A hash that sorts the agent's zones in its own order.
        """
        return hashlib.sha256(f"{holder}/{zone}".encode()).hexdigest()
