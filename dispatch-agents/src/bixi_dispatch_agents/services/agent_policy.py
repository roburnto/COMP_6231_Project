"""The agents' planning, run in a replay instead of on live data."""

from collections.abc import Mapping, Sequence
from datetime import datetime

from bixi_common.domain.demand_forecast import DemandForecast
from bixi_common.domain.station import Station
from bixi_common.domain.station_status import StationStatus

from bixi_dispatch_agents.domain.plan_result import PlanResult
from bixi_dispatch_agents.domain.planned_move import PlannedMove
from bixi_dispatch_agents.domain.replay_clock import ReplayClock
from bixi_dispatch_agents.domain.station_balance import BIKES, DOCKS
from bixi_dispatch_agents.services.contract_net import ContractNet
from bixi_dispatch_agents.services.move_planner import MovePlanner
from bixi_dispatch_agents.services.plan_reviewer import PlanReviewer
from bixi_dispatch_agents.services.zone_alerts import ZoneAlerts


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
        for zone, stations in sorted(self._zones.items()):
            planner = MovePlanner(
                self._capacity, free_trucks.get(zone, 0), self._threshold, self._max_move_m
            )
            threshold = None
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
                level, choice = self._alerts.threshold(anomaly, zone_statuses, zone_forecasts, now)
                threshold = None if choice is None else level
                expected[zone] = (zone_statuses, zone_forecasts)
            results[zone] = planner.plan(stations, statuses, forecasts, threshold)
            own = results[zone].moves
            if self._reviewer is not None:
                review = self._reviewer.review(zone, own, self._stations, statuses, forecasts)
                own = tuple(PlanReviewer.apply(own, review))
            own_moves.extend(own)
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
                else:
                    self.stale_trades += 1
        if self._alerts is not None:
            # Every move sent, own or traded, keeps its stations out of the next surge check.
            for zone, (zone_statuses, zone_forecasts) in expected.items():
                self._alerts.expect(zone, zone_statuses, zone_forecasts, traded + own_moves, now)
        return traded + own_moves
