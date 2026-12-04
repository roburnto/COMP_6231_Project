"""The agents' planning, run in a replay instead of on live data."""

from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import Any

from bixi_common.domain.demand_forecast import DemandForecast
from bixi_common.domain.station import Station
from bixi_common.domain.station_status import StationStatus

from bixi_dispatch_agents.domain.plan_result import PlanResult
from bixi_dispatch_agents.domain.planned_move import PlannedMove
from bixi_dispatch_agents.domain.replay_clock import ReplayClock
from bixi_dispatch_agents.domain.station_balance import BIKES, DOCKS
from bixi_dispatch_agents.domain.truck_loan import TruckLoan
from bixi_dispatch_agents.services.contract_net import ContractNet
from bixi_dispatch_agents.services.move_planner import MovePlanner
from bixi_dispatch_agents.services.plan_reviewer import PlanReviewer
from bixi_dispatch_agents.services.truck_loans import TruckLoans
from bixi_dispatch_agents.services.zone_alerts import ZoneAlerts

# Decisions of each kind kept for the report, so a reason can be quoted without a huge file.
MAX_DECISIONS = 40
# How contract net marks a trade whose winner a model chose, after the model's label.
MODEL_CHOSE = " chose it: "


class AgentPolicy:
    """Plans each zone with the agents' min-cost flow, then trades by contract net.

    Each cycle, every zone is planned as a zone agent plans it, with the forecast for the hour
    and the zone's free trucks as its budget. The leftover shortages and spares go through
    the same contract net, here on an in-memory tender table at the replay's time. With a
    reviewer, a model then keeps, drops or reorders each zone's own moves before they run.

    Awarded moves come first, so the zones' trucks run them before their own moves. A zone
    plans its own moves for every free truck, and an award arrives cycles after its bid, so
    listed last an award would rarely find a free truck. This order is the replay's own
    modelling choice: the live agents store awards beside each zone's full plan, unordered.
    An award whose call station is no longer short after its zone's own moves this cycle is
    stale and skipped, and counted in stale_trades.

    With loans, each zone publishes its need after planning, and a zone with stations left
    unserved may borrow a truck for the hour, as the live agents do. The simulator moves the
    lent truck to the borrower from the next cycle.

    Every model decision, with its reason, is kept in decisions for the report, up to
    MAX_DECISIONS of each kind.

    Attributes:
        name: "agents", "agents-reviewed" with a reviewer, or the name given.
        stale_trades: Awarded moves skipped because their call station was no longer short.
    """

    name = "agents"

    def __init__(
        self,
        zones: Mapping[str, Sequence[Station]],
        forecasts: Mapping[datetime, Mapping[str, DemandForecast]],
        contract_net: ContractNet,
        clock: ReplayClock,
        truck_capacity: int,
        risk_threshold: int,
        max_move_m: int,
        reviewer: PlanReviewer | None = None,
        name: str | None = None,
        alerts: ZoneAlerts | None = None,
        loans: TruckLoans | None = None,
        moves_per_truck: int = 1,
        trucks_per_zone: int | None = None,
    ) -> None:
        """Initialize the policy.

        Args:
            zones: Stations of each zone.
            forecasts: Forecast per station, by UTC hour.
            contract_net: The protocol, on a tender table that reads the clock.
            clock: The replay's time, advanced at each cycle.
            truck_capacity: Bikes one truck carries.
            risk_threshold: Projected bikes or docks below which a station is at risk.
            max_move_m: Longest move allowed, in metres.
            reviewer: Has a model review each zone's own moves, or None for the solver alone.
            name: Name in the report, such as "agents-ai-trades" when the contract net lets
                a model pick winners, or None for the default.
            alerts: Finds events and demand surges and lets a model set how early a zone acts,
                as the live agents do, or None for the usual threshold.
            loans: Lets zones lend trucks to each other for an hour, or None for no loans.
            moves_per_truck: Moves a truck may chain, to turn free trips into free trucks.
            trucks_per_zone: Trucks each zone owns, so the model can be told how many are
                busy, or None if not known.
        """
        self._zones = {zone: tuple(stations) for zone, stations in zones.items()}
        self._stations = {s.station_id: s for stations in zones.values() for s in stations}
        self._forecasts = forecasts
        self._net = contract_net
        self._clock = clock
        self._capacity = truck_capacity
        self._threshold = risk_threshold
        self._max_move_m = max_move_m
        self._reviewer = reviewer
        if reviewer is not None:
            self.name = "agents-reviewed"
        if name is not None:
            self.name = name
        self.stale_trades = 0
        self._alerts = alerts
        self._loans = loans
        self._moves_per_truck = max(1, moves_per_truck)
        self._trucks_per_zone = trucks_per_zone
        self._decisions: dict[str, list[dict[str, Any]]] = {"review": [], "trade": [], "alert": []}

    def plan(
        self,
        now: datetime,
        statuses: Mapping[str, StationStatus],
        free_trucks: Mapping[str, int],
    ) -> list[PlannedMove]:
        """Choose this cycle's moves.

        Args:
            now: UTC time of the cycle.
            statuses: Each station's counts.
            free_trucks: Trucks not on a move, by zone.

        Returns:
            The moves awarded between zones, once each, then each zone's own moves.
        """
        self._clock.now = now
        hour = now.replace(minute=0, second=0, microsecond=0)
        forecasts = self._forecasts.get(hour, {})
        results: dict[str, PlanResult] = {}
        own_moves: list[PlannedMove] = []
        expected: dict[str, tuple[dict[str, StationStatus], dict[str, DemandForecast]]] = {}
        situations: dict[str, str] = {}
        for zone, stations in sorted(self._zones.items()):
            trips = free_trucks.get(zone, 0)
            free = -(-trips // self._moves_per_truck)
            # The zone's fleet after loans, of which the trucks not free are on a route.
            trucks = self._trucks_per_zone
            if self._loans is not None and trucks is not None:
                trucks = self._loans.trucks(zone, now)
            busy = None if trucks is None else max(0, trucks - free)
            planner = MovePlanner(self._capacity, trips, self._threshold, self._max_move_m)
            threshold = None
            anomaly = None
            if self._alerts is not None:
                zone_statuses = {
                    s.station_id: statuses[s.station_id]
                    for s in stations
                    if s.station_id in statuses
                }
                zone_forecasts = {
                    s.station_id: forecasts[s.station_id]
                    for s in stations
                    if s.station_id in forecasts
                }
                anomaly = self._alerts.detect(zone, stations, zone_statuses, now)
                level, choice = self._alerts.threshold(
                    anomaly, zone_statuses, zone_forecasts, now, trucks, trips, busy
                )
                threshold = None if choice is None else level
                if choice is not None and anomaly is not None:
                    self._keep(
                        "alert",
                        {
                            "at": now.isoformat(),
                            "zone": zone,
                            "anomaly": anomaly.kind,
                            "detail": anomaly.detail,
                            "threshold": level,
                            "model": choice.model,
                            "reason": choice.reason,
                        },
                    )
                expected[zone] = (zone_statuses, zone_forecasts)
            results[zone] = planner.plan(stations, statuses, forecasts, threshold)
            own = results[zone].moves
            if self._reviewer is not None:
                review = self._reviewer.review(
                    zone, own, self._stations, statuses, forecasts, trips
                )
                if review is not None and not review.reused and review.model != "rules":
                    for verdict in review.moves:
                        move = own[verdict.index] if 0 <= verdict.index < len(own) else None
                        self._keep(
                            "review",
                            {
                                "at": now.isoformat(),
                                "zone": zone,
                                "from": None if move is None else move.from_station_id,
                                "to": None if move is None else move.to_station_id,
                                "verdict": verdict.verdict,
                                "model": review.model,
                                "reason": verdict.reason,
                            },
                        )
                own = tuple(PlanReviewer.apply(own, review))
            own_moves.extend(own)
            if self._loans is not None and stations:
                unserved = len({s.station_id for s in results[zone].shortages})
                fleet = free if trucks is None else trucks
                self._loans.report(zone, fleet, results[zone].at_risk, unserved, now)
            if anomaly is not None:
                situations[zone] = f"{anomaly.kind}: {anomaly.detail}"
        short = {(s.kind, s.station_id) for r in results.values() for s in r.shortages}
        traded: list[PlannedMove] = []
        seen: set[tuple[str, str]] = set()
        for plan in self._net.cycle(results, self._stations, now):
            self._net.stored(plan)
            # The poster and the winner each get the awarded move, so it is kept once.
            for move in plan.moves:
                key = (move.from_station_id, move.to_station_id)
                if key in seen:
                    continue
                seen.add(key)
                # A bikes call names the destination, and a docks call the origin.
                if (BIKES, move.to_station_id) in short or (DOCKS, move.from_station_id) in short:
                    traded.append(move)
                    self._keep(
                        "trade",
                        {
                            "at": now.isoformat(),
                            "from": move.from_station_id,
                            "to": move.to_station_id,
                            "bikes": move.bikes,
                            "model": self._chooser(move.reason),
                            "reason": move.reason,
                        },
                    )
                else:
                    self.stale_trades += 1
        if self._alerts is not None:
            # Every move sent, own or traded, keeps its stations out of the next surge check.
            for zone, (zone_statuses, zone_forecasts) in expected.items():
                self._alerts.expect(zone, zone_statuses, zone_forecasts, traded + own_moves, now)
        if self._loans is not None:
            for zone in sorted(self._zones):
                self._loans.consider(zone, now, situations.get(zone))
        return traded + own_moves

    def loans_now(self, now: datetime) -> Sequence[TruckLoan]:
        """The truck loans that hold at a time, for the simulator to move trucks.

        Args:
            now: UTC time of the cycle.

        Returns:
            The loans, or none without loans.
        """
        return () if self._loans is None else self._loans.loans(now)

    @property
    def truck_loans(self) -> int:
        """Loans claimed so far."""
        return 0 if self._loans is None else self._loans.loaned

    def decisions(self) -> dict[str, list[dict[str, Any]]]:
        """Decisions with reasons: reviews, alerts and offers by a model, every trade and loan.

        Returns:
            Lists by kind (review, trade, alert, loan, bid), each at most MAX_DECISIONS long, with
            empty kinds left out.
        """
        kept = {kind: list(items) for kind, items in self._decisions.items() if items}
        if self._loans is not None and self._loans.decisions:
            kept["loan"] = self._loans.decisions[:MAX_DECISIONS]
        if self._net.bid_decisions:
            kept["bid"] = self._net.bid_decisions[:MAX_DECISIONS]
        return kept

    @staticmethod
    def _chooser(reason: str) -> str:
        """Who picked a traded move's winner, from the reason contract net stored.

        Args:
            reason: The move's reason, which names the model when one chose the winner.

        Returns:
            The model's label, or "rules".
        """
        if MODEL_CHOSE not in reason:
            return "rules"
        return reason.split(MODEL_CHOSE, 1)[0].rsplit(". ", 1)[-1]

    def _keep(self, kind: str, decision: dict[str, Any]) -> None:
        """Keep one decision for the report, up to MAX_DECISIONS of its kind.

        Args:
            kind: The kind of decision.
            decision: What was decided, and why.
        """
        items = self._decisions[kind]
        if len(items) < MAX_DECISIONS:
            items.append(decision)
