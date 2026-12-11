"""Lending trucks between zones for an hour, chosen by a model or by rule, claimed once each."""

import dataclasses
import logging
import threading
from collections.abc import Iterable, Mapping, Sequence
from datetime import datetime, timedelta
from typing import Any

from bixi_common.domain.station import Station

from bixi_dispatch_agents.domain.truck_loan import TruckLoan
from bixi_dispatch_agents.domain.zone_need import ZoneNeed
from bixi_dispatch_agents.ports.loan_advisor import LoanAdvisor
from bixi_dispatch_agents.ports.loan_store import LoanStore
from bixi_dispatch_agents.ports.work_queue import WorkQueue

logger = logging.getLogger(__name__)

TASK = "loan"
RULES = "rules"
NONE = "none"
RULE_REASON = (
    "The rules picked zone {lender} because it leaves the fewest stations short ({unserved}) "
    "among the zones within reach."
)
# Zones farther apart than this never lend to each other, since the drive would eat the hour.
MAX_LEND_KM = 20.0
# A zone with stations left short may lend to one with at least this many more left short.
MIN_GAP = 3
# No zone asks with this little of the hour left, since the truck would barely arrive.
MIN_LEFT = timedelta(minutes=10)
# A need older than this is from an earlier plan of the zone and is not trusted.
NEED_MAX_AGE = timedelta(minutes=20)


class TruckLoans:
    """Lets a zone whose trucks cannot serve all its stations borrow a truck for the hour.

    Each zone's holder publishes its need after planning. A zone with stations left unserved
    asks once an hour for a loan, among zones that would keep at least one truck, within
    max_lend_km, and that either serve all their own stations or leave at least min_gap fewer
    stations short than the borrower, since at rush hour every zone is short. An advisor,
    usually a model, picks the lender or none, on the work queue, and the rules pick the lender
    with fewest stations left short, then the nearest, then the one with fewest stations at
    risk, when there is no advisor or it gives no answer. The loan is a
    lightweight transaction on the lender's next free slot for the hour, so two borrowers can
    never take one truck, and it expires when the hour ends. The same class runs live, on
    Cassandra and the model queue, and in the replay, in memory with the work done at once.
    """

    def __init__(
        self,
        store: LoanStore,
        trucks_per_zone: int,
        queue: WorkQueue,
        advisor: LoanAdvisor | None = None,
        centres: Mapping[str, tuple[float, float]] | None = None,
        max_lend_km: float = MAX_LEND_KM,
        min_left: timedelta = MIN_LEFT,
        min_gap: int = MIN_GAP,
    ) -> None:
        """Set the shared table, the fleet and who decides.

        Args:
            store: Shared table of loans and needs.
            trucks_per_zone: Trucks each zone owns.
            queue: Runs the decision off the planning loop, or at once in a replay.
            advisor: Picks a lender, or None to decide by rule alone.
            centres: Latitude and longitude of each zone's centre, for distances.
            max_lend_km: Farthest apart, centre to centre, two zones may be to lend.
            min_left: Time left in the hour at or below which no zone asks for a loan, at least one
                planning cycle, so every loan is used for at least one cycle.
            min_gap: Fewest more stations left short the borrower must have than a lender that
                has some of its own left short.
        """
        self._store = store
        self._trucks = trucks_per_zone
        self._queue = queue
        self._advisor = advisor
        self._centres = dict(centres or {})
        self._max_lend_km = max_lend_km
        self._min_left = min_left
        self._min_gap = min_gap
        self._lock = threading.Lock()
        self._asked: set[tuple[str, datetime]] = set()
        self._decisions: list[dict[str, Any]] = []
        self.loaned = 0

    @staticmethod
    def centres_of(zones: Mapping[str, Iterable[Station]]) -> dict[str, tuple[float, float]]:
        """Average the coordinates of each zone's stations.

        Args:
            zones: Stations of each zone.

        Returns:
            Latitude and longitude of each zone with stations.
        """
        centres = {}
        for zone, stations in zones.items():
            points = [(s.latitude, s.longitude) for s in stations]
            if points:
                centres[zone] = (
                    sum(p[0] for p in points) / len(points),
                    sum(p[1] for p in points) / len(points),
                )
        return centres

    def locate(self, zones: Mapping[str, Iterable[Station]]) -> None:
        """Set each zone's centre from its stations, for distances between zones.

        Args:
            zones: Stations of each zone.
        """
        centres = self.centres_of(zones)
        with self._lock:
            self._centres = centres

    @staticmethod
    def hour_of(now: datetime) -> datetime:
        """The start of the hour a loan made now lasts for.

        Args:
            now: Time of the cycle.

        Returns:
            Its hour.
        """
        return now.replace(minute=0, second=0, microsecond=0)

    @property
    def decisions(self) -> list[dict[str, Any]]:
        """Every decision so far, with its reason and who made it."""
        with self._lock:
            return list(self._decisions)

    def loans(self, now: datetime) -> list[TruckLoan]:
        """The loans that hold this hour.

        Args:
            now: Time of the cycle.

        Returns:
            The loans, or none if the read failed.
        """
        return list(self._store.loans(self.hour_of(now)) or ())

    def trucks(self, zone: str, now: datetime) -> int:
        """Trucks a zone has this hour: its own, less those lent, plus those borrowed.

        Args:
            zone: The zone.
            now: Time of the cycle.

        Returns:
            The count, or the zone's own trucks if the loans cannot be read.
        """
        loans = self.loans(now)
        lent = sum(1 for loan in loans if loan.lender == zone)
        borrowed = sum(1 for loan in loans if loan.borrower == zone)
        return max(1, self._trucks - lent) + borrowed

    def report(self, zone: str, trucks: int, at_risk: int, unserved: int, now: datetime) -> None:
        """Publish a zone's need after its plan.

        Args:
            zone: The zone.
            trucks: Trucks it planned with.
            at_risk: Stations at risk in it.
            unserved: Stations at risk its own moves left short.
            now: Time of the cycle.
        """
        need = ZoneNeed(zone, trucks, at_risk, unserved, now)
        if not self._store.publish(self.hour_of(now), need):
            logger.info("Could not publish the need of zone %s", zone)

    def consider(self, zone: str, now: datetime, situation: str | None = None) -> None:
        """Ask for a truck for a zone that has stations left unserved, once an hour.

        The decision and the claim run on the work queue, and the loan shows from the
        agents' next plan after the claim: the next cycle in the replay, and live as soon as
        the queued claim lands. No zone asks when min_left or less is left in the
        hour, since a loan would end before the truck could work.

        Args:
            zone: The zone that may borrow.
            now: Time of the cycle.
            situation: A known event or demand surge in the zone, or None.
        """
        hour = self.hour_of(now)
        if hour + timedelta(hours=1) - now <= self._min_left:
            return
        with self._lock:
            if (zone, hour) in self._asked:
                return
        needs = self._needs(hour, now)
        loans = self._store.loans(hour)
        if needs is None or loans is None:
            return
        borrower = needs.get(zone)
        if borrower is None or borrower.unserved <= 0:
            return
        # A zone borrows at most once an hour, and a zone that lent a truck does not borrow.
        if any(zone in (loan.borrower, loan.lender) for loan in loans):
            return
        lenders = self._lenders(zone, needs, loans, borrower)
        if not lenders:
            return
        with self._lock:
            self._asked.add((zone, hour))

        def decide() -> None:
            """Pick a lender, or none, and claim its truck."""
            self._decide(borrower, lenders, loans, situation, hour, now)

        if not self._queue.submit(TASK, decide):
            with self._lock:
                self._asked.discard((zone, hour))

    def _needs(self, hour: datetime, now: datetime) -> dict[str, ZoneNeed] | None:
        """Read this hour's recent needs, with each zone's centre.

        Args:
            hour: Start of the hour.
            now: Time of the cycle.

        Returns:
            Needs by zone, or None if the read failed.
        """
        needs = self._store.needs(hour)
        if needs is None:
            return None
        recent = {}
        for need in needs:
            if now - need.reported_at > NEED_MAX_AGE:
                continue
            centre = self._centres.get(need.zone)
            if centre is not None:
                need = dataclasses.replace(need, latitude=centre[0], longitude=centre[1])
            recent[need.zone] = need
        return recent

    def _lenders(
        self,
        zone: str,
        needs: Mapping[str, ZoneNeed],
        loans: Sequence[TruckLoan],
        borrower: ZoneNeed,
    ) -> list[ZoneNeed]:
        """Zones clearly less short than the borrower that would keep at least one truck.

        Args:
            zone: The borrower.
            needs: Recent needs by zone.
            loans: This hour's loans.
            borrower: The borrower's need, for distances.

        Returns:
            Possible lenders within reach, that serve all their own stations or leave at least
            min_gap fewer short than the borrower, by fewest left short, then nearest, then
            fewest stations at risk, then name. A zone with no known centre counts as farthest.
        """
        lenders = []
        for need in needs.values():
            if need.zone == zone:
                continue
            if need.unserved > 0 and borrower.unserved - need.unserved < self._min_gap:
                continue
            if any(loan.borrower == need.zone for loan in loans):
                continue
            lent = sum(1 for loan in loans if loan.lender == need.zone)
            if self._trucks - lent <= 1:
                continue
            distance = need.distance_km(borrower)
            if distance is not None and distance > self._max_lend_km:
                continue
            lenders.append((float("inf") if distance is None else distance, need))
        lenders.sort(key=lambda pair: (pair[1].unserved, pair[0], pair[1].at_risk, pair[1].zone))
        return [need for _, need in lenders]

    def _decide(
        self,
        borrower: ZoneNeed,
        lenders: Sequence[ZoneNeed],
        loans: Sequence[TruckLoan],
        situation: str | None,
        hour: datetime,
        now: datetime,
    ) -> None:
        """Choose a lender, by advisor or rule, and claim one of its trucks.

        Args:
            borrower: The zone short of trucks.
            lenders: Possible lenders, best by rule first.
            loans: This hour's loans when the ask was made.
            situation: A known event or demand surge, or None.
            hour: Start of the hour.
            now: Time of the cycle.
        """
        choice = None
        if self._advisor is not None:
            try:
                choice = self._advisor.advise(borrower, lenders, situation)
            except Exception:
                logger.exception("Loan advisor failed for zone %s", borrower.zone)
        by_zone = {need.zone: need for need in lenders}
        if choice is not None and choice.option_id == NONE:
            self._record(borrower, None, choice.reason, choice.model, now, False)
            return
        if choice is not None and choice.option_id in by_zone:
            lender, reason, model = by_zone[choice.option_id], choice.reason, choice.model
        else:
            lender = lenders[0]
            reason = RULE_REASON.format(lender=lender.zone, unserved=lender.unserved)
            model = RULES
        claimed = self._claim(borrower.zone, lender.zone, loans, reason, model, hour, now)
        self._record(borrower, lender.zone, reason, model, now, claimed)

    def _claim(
        self,
        borrower: str,
        lender: str,
        loans: Sequence[TruckLoan],
        reason: str,
        model: str,
        hour: datetime,
        now: datetime,
    ) -> bool:
        """Claim the lender's next free slot, keeping it at least one truck.

        Args:
            borrower: The zone that borrows.
            lender: The zone that lends.
            loans: This hour's loans when the ask was made.
            reason: Why this lender.
            model: Who chose it.
            hour: Start of the hour.
            now: Time of the cycle.

        Returns:
            Whether a slot was claimed.
        """
        start = sum(1 for loan in loans if loan.lender == lender)
        for slot in range(start, self._trucks - 1):
            loan = TruckLoan(hour, lender, slot, borrower, reason, model, now)
            claimed = self._store.claim(loan)
            if claimed is None:
                return False
            if claimed:
                with self._lock:
                    self.loaned += 1
                return True
        return False

    def _record(
        self,
        borrower: ZoneNeed,
        lender: str | None,
        reason: str,
        model: str,
        now: datetime,
        claimed: bool,
    ) -> None:
        """Keep one decision for the run report.

        Args:
            borrower: The zone that asked.
            lender: The chosen lender, or None if no loan was made.
            reason: Why.
            model: Who decided.
            now: Time of the cycle.
            claimed: Whether the truck was claimed.
        """
        with self._lock:
            self._decisions.append(
                {
                    "at": now.isoformat(),
                    "borrower": borrower.zone,
                    "unserved": borrower.unserved,
                    "lender": lender,
                    "claimed": claimed,
                    "model": model,
                    "reason": reason,
                }
            )
