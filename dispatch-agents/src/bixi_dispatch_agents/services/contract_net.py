"""Trading moves between zones by the contract-net protocol, with no coordinator."""

import logging
import uuid
from collections import Counter
from collections.abc import Mapping, Sequence
from datetime import date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from bixi_common.domain.station import Station

from bixi_dispatch_agents.domain.agent_run_report import AgentRunReport
from bixi_dispatch_agents.domain.plan_result import PlanResult
from bixi_dispatch_agents.domain.planned_move import PlannedMove
from bixi_dispatch_agents.domain.spare_limit import SpareLimit
from bixi_dispatch_agents.domain.station_balance import BIKES, StationBalance
from bixi_dispatch_agents.domain.tender import Tender
from bixi_dispatch_agents.domain.tender_bid import TenderBid
from bixi_dispatch_agents.domain.zone_plan import ZonePlan
from bixi_dispatch_agents.ports.tender_store import TenderStore
from bixi_dispatch_agents.services.bid_limits import BidLimits
from bixi_dispatch_agents.services.move_planner import MovePlanner
from bixi_dispatch_agents.services.trade_awards import TradeAwards

logger = logging.getLogger(__name__)

MONTREAL = ZoneInfo("America/Montreal")
# Stored as the award's model when the nearest-bid rule chose the winner.
RULES = "rules"


class ContractNet:
    """Lets a zone's holder post calls, bid on other zones' calls and award its own.

    Each cycle, for the zones this agent read at QUORUM, it:

    - awards each of its open calls whose bid window has passed, to the bid a model picks
      if one is set and answers in time, and otherwise to the lowest-cost bid
    - adds every awarded move it is part of, as poster or winner, to that zone's plan
    - bids on other zones' open calls from its stations that can still spare bikes or docks,
      up to the share a model or the hold-back rule lets each station offer, if limits are set
    - posts a call for each station at risk that its own moves left short

    A station already named in a live call is not called again until that call expires, and
    bikes promised in live bids are not offered twice.
    """

    def __init__(
        self,
        store: TenderStore,
        report: AgentRunReport,
        truck_capacity: int,
        max_move_m: int,
        calls_per_zone: int,
        bid_window_seconds: int,
        tender_ttl_seconds: int,
        awards: TradeAwards | None = None,
        limits: BidLimits | None = None,
    ) -> None:
        """Initialize the protocol with nothing traded yet.

        Args:
            store: The tender table.
            report: Collects the counts of calls, bids and awards.
            truck_capacity: Bikes one truck carries, which bounds each call and bid.
            max_move_m: Longest move allowed, in metres.
            calls_per_zone: Calls a zone may post each cycle.
            bid_window_seconds: Time a call stays open for bids.
            tender_ttl_seconds: Lifetime of calls, bids and awards.
            awards: Lets a model choose each winner, or None to always use the rule.
            limits: Lets a model, or the hold-back rule, set how much of each spare station
                a zone offers, or None to offer every spare bike.
        """
        self._store = store
        self._report = report
        self._truck_capacity = truck_capacity
        self._max_move_m = max_move_m
        self._calls_per_zone = calls_per_zone
        self._window = timedelta(seconds=bid_window_seconds)
        self._ttl = tender_ttl_seconds
        self._recorded: set[uuid.UUID] = set()
        self._awards = awards
        self._limits = limits

    def cycle(
        self,
        results: Mapping[str, PlanResult],
        stations: Mapping[str, Station],
        now: datetime,
    ) -> list[ZonePlan]:
        """Run one round of the protocol.

        Args:
            results: This cycle's plan for each zone held and read at QUORUM.
            stations: Every station by ID.
            now: Time of the cycle.

        Returns:
            One plan per awarded move not yet stored for one of the zones. Pass each one
            to stored once it is written.
        """
        day = now.astimezone(MONTREAL).date()
        tenders = self._store.tenders(now)
        if tenders is None:
            logger.warning("Could not read tenders, so no moves are traded this cycle")
            return []
        tenders = [self._award(t, results, stations, now) for t in tenders]
        plans = self._awarded_plans(tenders, results, stations)
        self._bid(tenders, results, stations, now)
        self._post(tenders, results, stations, day, now)
        return plans

    def _award(
        self,
        tender: Tender,
        results: Mapping[str, PlanResult],
        stations: Mapping[str, Station],
        now: datetime,
    ) -> Tender:
        """Award one of this agent's calls if its bid window has passed and a winner is chosen.

        Args:
            tender: A live call.
            results: Plans of the zones this agent holds.
            stations: Every station by ID.
            now: Time of the cycle.

        Returns:
            The call, marked as awarded if this agent's award applied.
        """
        if (
            tender.posted_by not in results
            or tender.awarded_to is not None
            or not tender.bids
            or now < tender.posted_at + self._window
        ):
            return tender
        if self._awards is None:
            choice = TradeAwards.by_rule(tender)
        else:
            poster = results[tender.posted_by]
            target = next(
                (
                    s
                    for s in poster.shortages
                    if s.station_id == tender.station_id and s.kind == tender.kind
                ),
                None,
            )
            choice = self._awards.decide(tender, stations, now, target)
            # The model is still choosing, so the call stays open until a later cycle.
            if choice is None:
                return tender
        best = choice.bid
        model = choice.model or RULES
        if not self._store.award(tender, best.bidder, now, self._ttl, choice.reason, model):
            return tender
        self._report.add_award(choice.model)
        logger.info(
            "Awarded %s call for %s to %s from %s, %.0f m, by %s: %s",
            tender.kind,
            tender.station_id,
            best.bidder,
            best.station_id,
            best.cost,
            model,
            choice.reason,
        )
        return Tender(
            day=tender.day,
            tender_id=tender.tender_id,
            posted_by=tender.posted_by,
            kind=tender.kind,
            station_id=tender.station_id,
            bikes=tender.bikes,
            posted_at=tender.posted_at,
            awarded_to=best.bidder,
            awarded_at=now,
            bids=tender.bids,
            award_reason=choice.reason,
            award_model=model,
        )

    def _awarded_plans(
        self,
        tenders: Sequence[Tender],
        results: Mapping[str, PlanResult],
        stations: Mapping[str, Station],
    ) -> list[ZonePlan]:
        """Turn awards involving this agent's zones into plans, once each.

        Both the poster and the winner store the move in their own zone's plans. The move ID
        is fixed by the tender and zone, so an agent taking over a zone rewrites the same row.

        Args:
            tenders: Live calls, with awards made this cycle.
            results: Plans of the zones this agent holds.
            stations: Every station by ID.

        Returns:
            Plans for awards not yet recorded by this agent.
        """
        plans: list[ZonePlan] = []
        for tender in tenders:
            if tender.awarded_to is None or tender.awarded_at is None:
                continue
            bid = next((b for b in tender.bids if b.bidder == tender.awarded_to), None)
            if bid is None:
                continue
            for zone in (tender.posted_by, tender.awarded_to):
                if zone in results and self._move_id(tender, zone) not in self._recorded:
                    plans.append(self._plan(zone, tender, bid, stations))
        return plans

    def stored(self, plan: ZonePlan) -> None:
        """Note that an awarded move was stored, so it is not returned again.

        A move whose write failed is not noted, so the next cycle returns it again.

        Args:
            plan: A plan returned by cycle, once written.
        """
        self._recorded.update(move.move_id for move in plan.moves if move.move_id is not None)

    @staticmethod
    def _move_id(tender: Tender, zone: str) -> uuid.UUID:
        """Fix the ID of an awarded move in one zone's plans.

        Args:
            tender: The awarded call.
            zone: The poster or the winner.

        Returns:
            The same ID for every agent that stores the move for that zone.
        """
        return uuid.uuid5(tender.tender_id, zone)

    @property
    def bid_decisions(self) -> list[dict[str, Any]]:
        """The model's first offer limits, with their reasons, or none without limits."""
        return [] if self._limits is None else self._limits.decisions

    def _bid(
        self,
        tenders: Sequence[Tender],
        results: Mapping[str, PlanResult],
        stations: Mapping[str, Station],
        now: datetime,
    ) -> None:
        """Bid on other zones' open calls from stations that can still spare bikes or docks.

        A call takes bids until it is awarded, so a bidder whose cycle falls just after the
        window still counts if the poster has not awarded yet.

        Args:
            tenders: Live calls.
            results: Plans of the zones this agent holds.
            stations: Every station by ID.
            now: Time of the cycle.
        """
        limits = self._ask_limits(tenders, results, stations, now)
        promised = Counter[tuple[str, str]]()
        for tender in tenders:
            for bid in tender.bids:
                if bid.bidder in results and tender.awarded_to in (None, bid.bidder):
                    promised[(bid.station_id, tender.kind)] += bid.bikes
        for tender in tenders:
            if tender.awarded_to is not None:
                continue
            target = stations.get(tender.station_id)
            if target is None or target.latitude is None:
                continue
            bidders = {b.bidder for b in tender.bids}
            for zone in sorted(results):
                if zone == tender.posted_by or zone in bidders:
                    continue
                bid = self._best_offer(
                    zone, results[zone], tender, target, stations, promised, limits.get(zone)
                )
                if bid is None:
                    continue
                if self._store.bid(tender, bid, self._ttl):
                    promised[(bid.station_id, tender.kind)] += bid.bikes
                    self._report.add_bid(bid.offered_by)

    def _ask_limits(
        self,
        tenders: Sequence[Tender],
        results: Mapping[str, PlanResult],
        stations: Mapping[str, Station],
        now: datetime,
    ) -> dict[str, dict[tuple[str, str], SpareLimit]]:
        """Get each zone's offer limits, asking only about spares that can reach an open call.

        Args:
            tenders: Live calls.
            results: Plans of the zones this agent holds.
            stations: Every station by ID.
            now: Time of the cycle.

        Returns:
            Limits by zone, for zones with a spare station in reach of an open call.
        """
        if self._limits is None:
            return {}
        reach: dict[str, dict[tuple[str, str], tuple[float, StationBalance]]] = {}
        for tender in tenders:
            target = stations.get(tender.station_id)
            if tender.awarded_to is not None or target is None or target.latitude is None:
                continue
            bidders = {b.bidder for b in tender.bids}
            for zone, result in results.items():
                if zone == tender.posted_by or zone in bidders:
                    continue
                for spare in result.spares:
                    station = stations.get(spare.station_id)
                    if spare.kind != tender.kind or station is None or station.latitude is None:
                        continue
                    distance = MovePlanner.distance_m(station, target)
                    key = (spare.station_id, spare.kind)
                    best = reach.setdefault(zone, {}).get(key)
                    if distance <= self._max_move_m and (best is None or distance < best[0]):
                        reach[zone][key] = (distance, spare)
        return {
            zone: self._limits.limits(
                zone,
                results[zone],
                stations,
                now,
                [spare for _, spare in sorted(found.values(), key=lambda f: f[0])],
            )
            for zone, found in sorted(reach.items())
            if found
        }

    def _best_offer(
        self,
        zone: str,
        result: PlanResult,
        tender: Tender,
        target: Station,
        stations: Mapping[str, Station],
        promised: Counter[tuple[str, str]],
        limits: Mapping[tuple[str, str], SpareLimit] | None = None,
    ) -> TenderBid | None:
        """Pick the zone's nearest station that can answer a call.

        Args:
            zone: The bidding zone.
            result: The zone's plan this cycle.
            tender: The call.
            target: The call's station.
            stations: Every station by ID.
            promised: Bikes already offered from each station, by station and kind.
            limits: The most each spare station offers, by station and kind, or None to offer
                every spare bike.

        Returns:
            The bid, or None if no station is within reach with anything to spare.
        """
        offers: list[TenderBid] = []
        for spare in result.spares:
            if spare.kind != tender.kind:
                continue
            limit = None if limits is None else limits.get((spare.station_id, spare.kind))
            offerable = spare.bikes if limit is None else min(spare.bikes, limit.bikes)
            left = offerable - promised[(spare.station_id, spare.kind)]
            station = stations.get(spare.station_id)
            if left <= 0 or station is None or station.latitude is None:
                continue
            distance = MovePlanner.distance_m(station, target)
            if distance <= self._max_move_m:
                bikes = min(left, tender.bikes, self._truck_capacity)
                # The bid carries its zone's spare trips and its station's state, so whoever
                # awards the call can weigh them without reading the bidder's zone.
                offers.append(
                    TenderBid(
                        zone,
                        spare.station_id,
                        bikes,
                        float(distance),
                        result.spare_trips,
                        spare.bikes_now,
                        spare.docks_now,
                        spare.net_hour,
                        None if limit is None else limit.reason,
                        None if limit is None else limit.model,
                    )
                )
        return min(offers, key=lambda b: (b.cost, -b.bikes, b.station_id), default=None)

    def _post(
        self,
        tenders: Sequence[Tender],
        results: Mapping[str, PlanResult],
        stations: Mapping[str, Station],
        day: date,
        now: datetime,
    ) -> None:
        """Post calls for stations at risk that each zone's own moves left short.

        Args:
            tenders: Live calls.
            results: Plans of the zones this agent holds.
            stations: Every station by ID.
            day: Montreal day to file the calls under.
            now: Time of the cycle.
        """
        named = {tender.station_id for tender in tenders}
        for zone in sorted(results):
            posted = 0
            for shortage in results[zone].shortages:
                if posted >= self._calls_per_zone:
                    break
                station = stations.get(shortage.station_id)
                if shortage.station_id in named or station is None or station.latitude is None:
                    continue
                tender = Tender(
                    day=day,
                    tender_id=uuid.uuid4(),
                    posted_by=zone,
                    kind=shortage.kind,
                    station_id=shortage.station_id,
                    bikes=min(shortage.bikes, self._truck_capacity),
                    posted_at=now,
                )
                if self._store.post(tender, self._ttl):
                    named.add(shortage.station_id)
                    posted += 1
                    self._report.calls += 1
                    logger.info(
                        "%s called for %d %s at %s", zone, tender.bikes, tender.kind, station.name
                    )

    @staticmethod
    def _plan(
        zone: str, tender: Tender, bid: TenderBid, stations: Mapping[str, Station]
    ) -> ZonePlan:
        """Describe an awarded move as a plan of one zone.

        Args:
            zone: The zone whose plan holds the move, the poster or the winner.
            tender: The awarded call.
            bid: The winning bid.
            stations: Every station by ID.

        Returns:
            A plan with the one move, timed at the award.
        """
        if tender.kind == BIKES:
            origin, destination = bid.station_id, tender.station_id
        else:
            origin, destination = tender.station_id, bid.station_id
        station = stations.get(tender.station_id)
        name = tender.station_id if station is None else station.name
        reason = (
            f"Contract net: {name} in {tender.posted_by} is short of {tender.kind}, "
            f"and {bid.bidder} won the call at {bid.cost:.0f} m"
        )
        if tender.award_model not in (None, RULES) and tender.award_reason:
            reason += f". {tender.award_model} chose it: {tender.award_reason}"

        move = PlannedMove(
            from_station_id=origin,
            to_station_id=destination,
            bikes=bid.bikes,
            distance_m=round(bid.cost),
            reason=reason,
            move_id=ContractNet._move_id(tender, zone),
        )
        return ZonePlan(
            zone=zone,
            planned_at=tender.awarded_at,
            consistency="QUORUM",
            stale=False,
            moves=(move,),
            at_risk=0,
        )
