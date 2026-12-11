"""Setting how much of its spare a zone offers other zones, by a model or by rule."""

import logging
import math
import threading
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from bixi_common.domain.station import Station

from bixi_dispatch_agents.domain.city_event import CityEvent
from bixi_dispatch_agents.domain.plan_result import PlanResult
from bixi_dispatch_agents.domain.spare_limit import SpareLimit
from bixi_dispatch_agents.domain.station_balance import StationBalance
from bixi_dispatch_agents.ports.bid_advisor import BidAdvisor
from bixi_dispatch_agents.ports.work_queue import WorkQueue
from bixi_dispatch_agents.services.move_planner import MovePlanner

logger = logging.getLogger(__name__)

TASK = "bid"
RULES = "rules"
RULE_REASON = "The rules offer at most {share}% of the {spare} spare and keep the rest."
MONTREAL = ZoneInfo("America/Montreal")
# Decisions kept for the replay report, so a reason can be quoted without a huge file.
MAX_DECISIONS = 40
# Most spare stations one question covers, so it stays short and cheap.
MAX_ASKED = 8


@dataclass
class _Request:
    """One question about a zone's spares.

    Attributes:
        asked_at: Cycle time the question was sent.
        done: Whether the advisor has finished.
        limits: The advisor's limits by station and kind, or None if it declined.
    """

    asked_at: datetime
    done: bool = False
    limits: dict[tuple[str, str], SpareLimit] | None = None


class BidLimits:
    """Lets the bidding side of contract net decide how much of each spare station to offer.

    Without it a zone offers every bike a station holds above half full after the hour's
    forecast. With it, before a zone bids, an advisor, usually a model, looks at the zone's
    own stations at risk, its truck trips left and known events within the look-ahead near
    each spare station, and sets the most each station may give, with a reason that goes on
    the bid for whoever awards the call. The question covers only the spare stations that can
    reach an open call, nearest first, at most MAX_ASKED of them, so it stays short. It runs on
    the work queue, and while no answer is in, or when the advisor declines, the rule offers a
    fixed share of the spare. A zone is asked at most once per refresh, and a station its last
    answer does not cover gets the rule. The same class runs live, on the model queue, and in
    the replay, with the work done at once.
    """

    def __init__(
        self,
        queue: WorkQueue,
        hold_back_percent: int,
        refresh: timedelta,
        advisor: BidAdvisor | None = None,
        events: Sequence[CityEvent] = (),
        lookahead: timedelta = timedelta(hours=2),
    ) -> None:
        """Set who decides and the rule used without an answer.

        Args:
            queue: Runs the advisor off the planning loop, or at once in a replay.
            hold_back_percent: Share of each spare the rule keeps back, from 0 to 100.
            refresh: Shortest time between two questions about one zone.
            advisor: Sets the limits, or None to use the rule alone.
            events: Known events in the city, such as fireworks nights.
            lookahead: How far ahead an event counts as soon.
        """
        self._queue = queue
        self._hold_back = min(100, max(0, hold_back_percent))
        self._refresh = refresh
        self._advisor = advisor
        self._events = tuple(events)
        self._lookahead = lookahead
        self._lock = threading.Lock()
        self._requests: dict[str, _Request] = {}
        self._decisions: list[dict[str, Any]] = []

    @property
    def decisions(self) -> list[dict[str, Any]]:
        """The first model decisions, with their reasons, up to MAX_DECISIONS."""
        with self._lock:
            return list(self._decisions)

    def by_rule(self, result: PlanResult) -> dict[tuple[str, str], SpareLimit]:
        """Offer a fixed share of each spare.

        Args:
            result: The zone's plan this cycle.

        Returns:
            The rule's limit for each spare station, by station and kind.
        """
        share = 100 - self._hold_back
        return {
            (spare.station_id, spare.kind): SpareLimit(
                spare.station_id,
                spare.kind,
                math.floor(spare.bikes * share / 100),
                RULE_REASON.format(share=share, spare=f"{spare.bikes} {spare.kind}"),
                RULES,
            )
            for spare in result.spares
        }

    def limits(
        self,
        zone: str,
        result: PlanResult,
        stations: Mapping[str, Station],
        now: datetime,
        candidates: Sequence[StationBalance] | None = None,
    ) -> dict[tuple[str, str], SpareLimit]:
        """Return the most the zone offers from each spare station this cycle.

        Never waits for the advisor: until its answer is in, the rule decides.

        Args:
            zone: The bidding zone.
            result: The zone's plan this cycle.
            stations: Every station by ID.
            now: Time of the cycle.
            candidates: The spare stations that can reach an open call, nearest first, which
                the question covers, or None for every spare station.

        Returns:
            A limit for each spare station, by station and kind.
        """
        rule = self.by_rule(result)
        asked = list(result.spares if candidates is None else candidates)[:MAX_ASKED]
        if self._advisor is None or not asked:
            return rule
        with self._lock:
            request = self._requests.get(zone)
            # One question per zone per refresh, however its spares change, to bound the cost.
            fresh = request is not None and now - request.asked_at < self._refresh
            if not fresh:
                request = _Request(now)
                self._requests[zone] = request
        if not fresh:
            self._submit(zone, request, replace(result, spares=tuple(asked)), stations, now)
        with self._lock:
            answered = request.limits if request.done else None
        if answered is None:
            return rule
        # A model limit never offers more than the station has spare this cycle.
        return {
            key: (
                SpareLimit(
                    limit.station_id,
                    limit.kind,
                    min(limit.bikes, self._spare_of(result, key)),
                    limit.reason,
                    limit.model,
                )
                if (limit := answered.get(key)) is not None
                else rule[key]
            )
            for key in rule
        }

    @staticmethod
    def _spare_of(result: PlanResult, key: tuple[str, str]) -> int:
        """The full spare of one station this cycle.

        Args:
            result: The zone's plan this cycle.
            key: Station and kind.

        Returns:
            Its spare bikes or docks, or 0 if it has none.
        """
        return next((s.bikes for s in result.spares if (s.station_id, s.kind) == key), 0)

    def _submit(
        self,
        zone: str,
        request: _Request,
        result: PlanResult,
        stations: Mapping[str, Station],
        now: datetime,
    ) -> None:
        """Send the zone's question to the advisor on the work queue.

        Args:
            zone: The bidding zone.
            request: Where the answer goes.
            result: The zone's plan this cycle.
            stations: Every station by ID.
            now: Time of the cycle.
        """
        advisor = self._advisor
        if advisor is None:
            return
        events = self.events_near(result, stations, now)

        def ask() -> None:
            """Ask the advisor and keep its limits for this and later cycles."""
            limits = None
            try:
                answer = advisor.advise(zone, result, stations, events)
                if answer is not None:
                    limits = {(limit.station_id, limit.kind): limit for limit in answer}
            finally:
                with self._lock:
                    request.limits = limits
                    request.done = True
                    if limits:
                        self._keep(zone, limits.values(), now)

        if not self._queue.submit(TASK, ask):
            with self._lock:
                request.done = True
            logger.info("The model queue is full, so the rule sets zone %s's offers", zone)

    def events_near(
        self, result: PlanResult, stations: Mapping[str, Station], now: datetime
    ) -> dict[str, list[str]]:
        """List the known events soon near each spare station.

        Args:
            result: The zone's plan this cycle.
            stations: Every station by ID.
            now: Time of the cycle.

        Returns:
            One line per event within the look-ahead and its radius, by station ID.
        """
        near: dict[str, list[str]] = {}
        for spare in result.spares:
            station = stations.get(spare.station_id)
            if station is None or station.latitude is None:
                continue
            for event in self._events:
                soon = now <= event.starts_at <= now + self._lookahead
                if not soon and not event.starts_at <= now <= event.ends_at:
                    continue
                centre = Station("event", event.name, None, event.latitude, event.longitude)
                distance = MovePlanner.distance_m(station, centre)
                if distance > event.radius_m:
                    continue
                local = event.starts_at.astimezone(MONTREAL).strftime("%H:%M")
                near.setdefault(spare.station_id, []).append(
                    f"{event.name} from {local} Montreal time, {distance:.0f} m away"
                )
        return near

    def _keep(self, zone: str, limits: Iterable[SpareLimit], now: datetime) -> None:
        """Keep a model's limits for the report, up to MAX_DECISIONS. Holds the lock.

        Args:
            zone: The bidding zone.
            limits: The limits it set.
            now: Time of the cycle.
        """
        for limit in limits:
            if len(self._decisions) >= MAX_DECISIONS:
                return
            self._decisions.append(
                {
                    "at": now.isoformat(),
                    "zone": zone,
                    "station": limit.station_id,
                    "kind": limit.kind,
                    "offer": limit.bikes,
                    "model": limit.model,
                    "reason": limit.reason,
                }
            )
