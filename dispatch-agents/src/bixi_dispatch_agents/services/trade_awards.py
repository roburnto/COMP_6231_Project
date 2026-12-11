"""Deciding contract-net winners with a model, off the planning loop, and by rule otherwise."""

import logging
import threading
import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta

from bixi_common.domain.station import Station

from bixi_dispatch_agents.domain.award_choice import AwardChoice
from bixi_dispatch_agents.domain.station_balance import StationBalance
from bixi_dispatch_agents.domain.tender import Tender
from bixi_dispatch_agents.domain.tender_bid import TenderBid
from bixi_dispatch_agents.ports.trade_advisor import TradeAdvisor
from bixi_dispatch_agents.ports.work_queue import WorkQueue

logger = logging.getLogger(__name__)

TASK = "trade"
RULE_REASON = "The rules picked the nearest bid, which is {cost:.0f} m away."


@dataclass
class _Request:
    """One call sent to the advisor.

    Attributes:
        asked_at: Cycle time the call was sent.
        done: Whether the advisor has finished.
        choice: The advisor's choice, or None if it declined or has not finished.
    """

    asked_at: datetime
    done: bool = False
    choice: AwardChoice | None = None


class TradeAwards:
    """Lets an advisor, usually a model, choose each call's winner without slowing planning.

    The first time a call is ready to award, it is sent to the advisor on the work queue and
    stays open, unless the queue ran the advisor at once. A later cycle awards it to the
    advisor's pick, if that bid is still there. If the advisor declines, the queue is full, or
    no answer comes within the wait, the rule picks the nearest bid. The award itself stays a
    lightweight transaction either way.
    """

    def __init__(self, advisor: TradeAdvisor, queue: WorkQueue, wait: timedelta) -> None:
        """Set the advisor, the queue and how long a call may wait for an answer.

        Args:
            advisor: Chooses a winner, and may block.
            queue: Runs the advisor off the planning loop.
            wait: Longest time a call waits for the advisor before the rule decides.
        """
        self._advisor = advisor
        self._queue = queue
        self._wait = wait
        self._lock = threading.Lock()
        self._requests: dict[uuid.UUID, _Request] = {}

    @staticmethod
    def by_rule(tender: Tender) -> AwardChoice:
        """Pick the nearest bid, then the most bikes, then the bidder's name.

        Args:
            tender: A call with at least one bid.

        Returns:
            The rule's choice.
        """
        best = min(tender.bids, key=lambda b: (b.cost, -b.bikes, b.bidder))
        return AwardChoice(best, RULE_REASON.format(cost=best.cost))

    def decide(
        self,
        tender: Tender,
        stations: Mapping[str, Station],
        now: datetime,
        target: StationBalance | None = None,
    ) -> AwardChoice | None:
        """Return the call's winner, or None to keep it open while the advisor thinks.

        Args:
            tender: A call ready to award, with at least one bid.
            stations: Every station by ID.
            now: Time of the cycle.
            target: What the call's station still lacks, with its state, from the poster's
                plan this cycle, or None if not known.

        Returns:
            The advisor's choice once it answered with a bid still on the call, the rule's
            choice if it declined, was refused or took too long, or None to wait.
        """
        with self._lock:
            self._forget_old(now)
            request = self._requests.get(tender.tender_id)
            if request is None:
                request = _Request(now)
                self._requests[tender.tender_id] = request
                submitted = True
            else:
                submitted = False
        if submitted:
            snapshot = tender

            def ask() -> None:
                """Ask the advisor and keep its answer for the next cycle."""
                choice = None
                try:
                    choice = self._advisor.advise(snapshot, stations, target)
                finally:
                    with self._lock:
                        request.choice = choice
                        request.done = True

            if not self._queue.submit(TASK, ask):
                with self._lock:
                    self._requests.pop(tender.tender_id, None)
                return self.by_rule(tender)
            with self._lock:
                answered = request.done
            # A queue that runs the work at once, as in a replay, has the answer already.
            if not answered:
                return None
        with self._lock:
            done, choice = request.done, request.choice
        if done or now - request.asked_at >= self._wait:
            with self._lock:
                self._requests.pop(tender.tender_id, None)
            # A bidder may have rewritten its bid since, so the pick takes the current one.
            bid = None if choice is None else self._bid_of(tender, choice.bid.bidder)
            if choice is not None and bid is not None:
                return AwardChoice(bid, choice.reason, choice.model)
            if not done:
                logger.info(
                    "No model answer for call %s in time, so the rule decides", tender.tender_id
                )
            return self.by_rule(tender)
        return None

    @staticmethod
    def _bid_of(tender: Tender, bidder: str) -> TenderBid | None:
        """Find a zone's current bid on a call.

        Args:
            tender: The call.
            bidder: The zone.

        Returns:
            The bid, or None if the zone has no bid on it.
        """
        return next((b for b in tender.bids if b.bidder == bidder), None)

    def _forget_old(self, now: datetime) -> None:
        """Drop requests for calls that were awarded elsewhere or expired.

        Args:
            now: Time of the cycle.
        """
        old = [k for k, r in self._requests.items() if now - r.asked_at > 10 * self._wait]
        for key in old:
            del self._requests[key]
