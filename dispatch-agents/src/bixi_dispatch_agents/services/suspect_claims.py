"""Sharing suspect stations between agents, one lease per suspect."""

import logging
from collections.abc import Callable, Sequence
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from bixi_common.ports.lease_store import LeaseStore

from bixi_dispatch_agents.domain.suspect import Suspect

logger = logging.getLogger(__name__)

MONTREAL = ZoneInfo("America/Montreal")


class SuspectClaims:
    """Lets every agent take a share of the suspects, so investigations run in parallel.

    Each agent claims a suspect with a lightweight transaction on the lease
    "suspect:<day>:<station>", so no two agents investigate the same station at once. A
    claim lasts the working TTL, so if its agent dies mid-investigation the suspect is free
    again for another agent. Once a verdict is in, the lease is kept until Montreal midnight,
    so no agent investigates that station again the same day.
    """

    def __init__(
        self,
        store: LeaseStore,
        holder: str,
        working_ttl_seconds: int,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        """Initialize the claims.

        Args:
            store: The lease table.
            holder: ID of this agent.
            working_ttl_seconds: How long a claim lasts while the suspect is investigated.
            clock: Current UTC time.
        """
        self._store = store
        self._holder = holder
        self._working_ttl = working_ttl_seconds
        self._clock = clock

    @staticmethod
    def lease_name(day: date, station_id: str) -> str:
        """Name the lease of one suspect.

        Args:
            day: Montreal day of the investigation.
            station_id: The suspect station.

        Returns:
            The lease name.
        """
        return f"suspect:{day.isoformat()}:{station_id}"

    def claim(self, day: date, suspects: Sequence[Suspect], limit: int) -> list[Suspect]:
        """Claim up to a number of suspects that no other agent holds, in order.

        A claim whose transaction fails, for lack of quorum, is not taken, so a suspect is
        never investigated twice at once.

        Args:
            day: Montreal day of the investigation.
            suspects: Candidates, most important first.
            limit: Most suspects to claim.

        Returns:
            The suspects this agent now holds.
        """
        claimed: list[Suspect] = []
        for suspect in suspects:
            if len(claimed) >= limit:
                break
            lease = self.lease_name(day, suspect.station.station_id)
            if self._store.claim(lease, self._holder, self._working_ttl):
                claimed.append(suspect)
        return claimed

    def finish(self, day: date, station_id: str) -> None:
        """Keep a finished suspect's lease until midnight, so it is not investigated again.

        Args:
            day: Montreal day of the investigation.
            station_id: The suspect station.
        """
        midnight = datetime.combine(day + timedelta(days=1), time.min, MONTREAL)
        ttl = max(1, int((midnight - self._clock()).total_seconds()))
        if not self._store.renew(self.lease_name(day, station_id), self._holder, ttl):
            logger.warning("Could not keep the finished claim on %s", station_id)
