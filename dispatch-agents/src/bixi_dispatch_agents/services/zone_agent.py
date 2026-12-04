"""One agent's cycle: keep its zones, plan each one, then trade with other zones."""

import logging
import statistics
import threading
import time
import uuid
from collections.abc import Callable, Mapping
from dataclasses import replace
from datetime import UTC, datetime

from bixi_common.domain.station import Station

from bixi_dispatch_agents.domain.agent_run_report import AgentRunReport
from bixi_dispatch_agents.domain.plan_result import PlanResult
from bixi_dispatch_agents.domain.zone_map import ZoneMap
from bixi_dispatch_agents.domain.zone_plan import ZonePlan
from bixi_dispatch_agents.domain.zone_reading import ZoneReading
from bixi_dispatch_agents.ports.job_queue import JobQueue
from bixi_dispatch_agents.ports.plan_sink import PlanSink
from bixi_dispatch_agents.ports.zone_read_error import ZoneReadError
from bixi_dispatch_agents.ports.zone_source import ZoneSource
from bixi_dispatch_agents.services.contract_net import ContractNet
from bixi_dispatch_agents.services.lease_manager import LeaseManager
from bixi_dispatch_agents.services.move_planner import MovePlanner
from bixi_dispatch_agents.services.plan_reviewer import PlanReviewer
from bixi_dispatch_agents.services.truck_loans import TruckLoans
from bixi_dispatch_agents.services.truck_router import TruckRouter
from bixi_dispatch_agents.services.zone_alerts import ZoneAlerts

logger = logging.getLogger(__name__)

# Seconds between two reads of the station list.
STATION_RELOAD_SECONDS = 3600

LEVELS = ("QUORUM", "ONE")


class ZoneAgent:
    """Plans the zones this agent leases, reading at QUORUM or at ONE with a stale marker."""

    def __init__(
        self,
        source: ZoneSource,
        leases: LeaseManager,
        planner: MovePlanner,
        sink: PlanSink,
        contract_net: ContractNet,
        zone_map: ZoneMap,
        report: AgentRunReport,
        cycle_seconds: int,
        forecast_hour: datetime | None,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        timer: Callable[[], float] = time.perf_counter,
        reviewer: PlanReviewer | None = None,
        queue: JobQueue | None = None,
        router: TruckRouter | None = None,
        trucks: int = 0,
        alerts: ZoneAlerts | None = None,
        loans: TruckLoans | None = None,
    ) -> None:
        """Initialize the agent without reading anything yet.

        Args:
            source: Where stations and live state are read from.
            leases: Decides which zones this agent plans.
            planner: Plans each zone's moves.
            sink: Stores the plans.
            contract_net: Trades what a zone cannot solve with other zones.
            zone_map: Groups stations into zones.
            report: Collects the run's totals.
            cycle_seconds: Time between the starts of two cycles.
            forecast_hour: A fixed forecast hour in UTC, or None for the current hour.
            clock: Current UTC time.
            timer: Monotonic clock in seconds, used to measure latency.
            reviewer: Has a model review each stored plan, or None for the solver alone.
            queue: Runs the reviews beside the cycle, needed with a reviewer.
            router: Turns each zone's moves into truck routes, as in the replay, or None to
                store the planner's moves as they are.
            trucks: Trucks each zone has, for the router.
            alerts: Finds events and demand surges, and lets the model set how early a zone
                acts, as in the replay, or None for the usual threshold.
            loans: Lets a zone with stations left unserved borrow a truck from another zone
                for the hour, as in the replay, or None to keep each zone's own trucks.
        """
        self._source = source
        self._leases = leases
        self._planner = planner
        self._sink = sink
        self._zone_map = zone_map
        self._report = report
        self._cycle_seconds = cycle_seconds
        self._forecast_hour = forecast_hour
        self._clock = clock
        self._timer = timer
        self._contract_net = contract_net
        self._reviewer = reviewer
        self._queue = queue
        self._router = router
        self._trucks = trucks
        self._alerts = alerts
        self._loans = loans
        self._zones: dict[str, tuple[Station, ...]] = {}
        self._stations: dict[str, Station] = {}
        self._zones_loaded_at: float | None = None
        self._expected: dict[str, dict[str, float]] = {}

    def run_once(self) -> list[ZonePlan]:
        """Run one cycle.

        Returns:
            The plans made this cycle, one per zone that could be read, then one per awarded
            move newly seen for a zone.
        """
        started = self._timer()
        now = self._clock()
        held, takeovers = self._leases.cycle()
        self._report.takeovers.extend(takeovers)
        for zone in set(self._expected) - set(held):
            del self._expected[zone]
        plans: list[ZonePlan] = []
        if held and self._load_zones():
            hour = self._forecast_hour or now.replace(minute=0, second=0, microsecond=0)
            # Only zones read at QUORUM trade, since a stale state could promise bikes twice.
            fresh: dict[str, PlanResult] = {}
            for zone in held:
                planned = self._plan_zone(zone, now, hour)
                if planned is not None:
                    plans.append(planned[0])
                    if not planned[0].stale:
                        fresh[zone] = planned[1]
            if fresh:
                plans.extend(self._trade(fresh, now))
        self._report.cycles += 1
        self._report.cycle_ms.append((self._timer() - started) * 1000)
        return plans

    def run(self, stop: threading.Event) -> None:
        """Run cycles until asked to stop.

        Args:
            stop: Set to end the loop.
        """
        while not stop.is_set():
            started = self._timer()
            try:
                self.run_once()
            # The agent must keep its leases, so an unexpected fault is logged and retried.
            except Exception:
                logger.exception("Agent cycle failed")
            stop.wait(max(0.0, self._cycle_seconds - (self._timer() - started)))

    def _trade(self, results: Mapping[str, PlanResult], now: datetime) -> list[ZonePlan]:
        """Run contract net for the fresh zones and store each awarded move.

        Args:
            results: This cycle's plan for each zone read at QUORUM.
            now: Time of the cycle.

        Returns:
            Plans holding the awarded moves newly seen this cycle.
        """
        trades = self._contract_net.cycle(results, self._stations, now)
        for trade in trades:
            if self._sink.write(trade):
                self._contract_net.stored(trade)
                self._report.add_trade(trade)
            else:
                logger.warning("Could not store an awarded move for %s, retrying", trade.zone)
        return trades

    def _plan_zone(
        self, zone: str, now: datetime, hour: datetime
    ) -> tuple[ZonePlan, PlanResult] | None:
        """Read, plan and store one zone.

        Args:
            zone: The zone.
            now: Time of the cycle.
            hour: UTC start of the forecast hour.

        Returns:
            The plan with the planner's result, or None if the zone could not be read at any
            level.
        """
        started = self._timer()
        stations = self._zones.get(zone, ())
        read = self._read(stations, hour)
        if read is None:
            self._report.failed_zones += 1
            return None
        reading, consistency = read
        self._check_drift(zone, reading)
        per_truck = 1 if self._router is None else self._router.moves_per_truck
        trucks = self._trucks
        planner = self._planner
        if self._loans is not None and trucks > 0:
            # Lent trucks leave the zone and borrowed ones join it until the hour ends.
            trucks = self._loans.trucks(zone, now)
            planner = planner.with_trips(trucks * per_truck)
        trips = trucks * per_truck if trucks > 0 else None
        threshold = None
        anomaly = None
        if self._alerts is not None:
            anomaly = self._alerts.detect(zone, stations, reading.statuses, now)
            level, choice = self._alerts.threshold(
                anomaly, reading.statuses, reading.forecasts, now, trucks or None, trips
            )
            threshold = None if choice is None else level
        result = planner.plan(stations, reading.statuses, reading.forecasts, threshold)
        if self._router is not None:
            fleet = [(truck, None) for truck in range(trucks)]
            routes, _ = self._router.route(result.moves, fleet, self._stations)
            result = replace(result, moves=tuple(TruckRouter.label(routes)))
        if self._alerts is not None:
            # No truck carries the moves out live, so none is left out of the surge check.
            self._alerts.expect(zone, reading.statuses, reading.forecasts, (), now)
        # Each move gets its ID before it is stored, so the review can update the same row.
        plan = ZonePlan(
            zone=zone,
            planned_at=now,
            consistency=consistency,
            stale=consistency != "QUORUM",
            moves=tuple(replace(m, move_id=m.move_id or uuid.uuid4()) for m in result.moves),
            at_risk=result.at_risk,
        )
        if plan.moves:
            if self._sink.write(plan):
                self._queue_review(plan, reading, trips)
            else:
                logger.warning("Could not store every move of the %s plan", zone)
        # Only a zone read at QUORUM asks for a loan, as only those trade.
        if self._loans is not None and trucks > 0 and consistency == "QUORUM":
            unserved = len({s.station_id for s in result.shortages})
            self._loans.report(zone, trucks, result.at_risk, unserved, now)
            situation = None if anomaly is None else f"{anomaly.kind}: {anomaly.detail}"
            self._loans.consider(zone, now, situation)
        self._expected[zone] = self._expectation(reading)
        self._report.add_plan(plan, (self._timer() - started) * 1000)
        logger.info(
            "%s at %s%s: %d at risk, %d moves, %d bikes",
            zone,
            consistency,
            " (stale)" if plan.stale else "",
            plan.at_risk,
            len(plan.moves),
            plan.bikes_moved,
        )
        return plan, result

    def _queue_review(self, plan: ZonePlan, reading: ZoneReading, trips: int | None = None) -> None:
        """Hand a stored plan to the model for review, without waiting for it.

        Args:
            plan: The stored plan.
            reading: The state it was planned from.
            trips: Truck trips the zone has this cycle, or None if unknown.
        """
        reviewer, queue = self._reviewer, self._queue
        if reviewer is None or queue is None:
            return
        stations = self._stations

        def review() -> None:
            """Review the plan and store the verdicts on its rows."""
            reviewer.review_and_store(
                plan, stations, reading.statuses, reading.forecasts, trips=trips
            )

        if not queue.submit("plan_review", review):
            self._report.reviews_not_queued += 1

    def _read(
        self, stations: tuple[Station, ...], hour: datetime
    ) -> tuple[ZoneReading, str] | None:
        """Read a zone at QUORUM, or at ONE if a QUORUM read fails.

        Args:
            stations: The zone's stations.
            hour: UTC start of the forecast hour.

        Returns:
            The reading and its level, or None if every level failed.
        """
        for consistency in LEVELS:
            try:
                return self._source.read(stations, consistency, hour), consistency
            except ZoneReadError as error:
                logger.warning("Zone read at %s failed: %s", consistency, error)
        return None

    def _load_zones(self) -> bool:
        """Read the stations and group them into zones, again every hour.

        A station table read while still empty, or a station list that changes with the
        season, would otherwise leave the agent planning the old zones for good.

        Returns:
            Whether the zones are known.
        """
        fresh = (
            self._zones_loaded_at is not None
            and self._timer() - self._zones_loaded_at < STATION_RELOAD_SECONDS
        )
        if self._stations and fresh:
            return True
        for consistency in LEVELS:
            try:
                stations = self._source.stations(consistency)
            except ZoneReadError as error:
                logger.warning("Stations scan at %s failed: %s", consistency, error)
                continue
            self._zones = self._zone_map.assign(stations)
            if self._loans is not None:
                self._loans.locate(self._zones)
            self._stations = {station.station_id: station for station in stations}
            self._zones_loaded_at = self._timer()
            if not stations:
                logger.warning("No stations to plan yet, reading them again next cycle")
            return True
        # A failed reread keeps planning the zones already known.
        return bool(self._zones)

    def _expectation(self, reading: ZoneReading) -> dict[str, float]:
        """Predict each station's bikes at the next cycle from its forecast.

        No truck carries out the moves, so the expectation leaves them out.

        Args:
            reading: The zone's state this cycle.

        Returns:
            Expected bikes by station ID.
        """
        share = self._cycle_seconds / 3600
        expected: dict[str, float] = {}
        for station_id, status in reading.statuses.items():
            forecast = reading.forecasts.get(station_id)
            net = 0.0 if forecast is None else forecast.arrivals - forecast.departures
            expected[station_id] = status.bikes_available + net * share
        return expected

    def _check_drift(self, zone: str, reading: ZoneReading) -> None:
        """Compare this cycle's state with what the last cycle expected.

        Args:
            zone: The zone.
            reading: The zone's state this cycle.
        """
        expected: Mapping[str, float] = self._expected.get(zone, {})
        gaps = [
            abs(status.bikes_available - expected[station_id])
            for station_id, status in reading.statuses.items()
            if station_id in expected
        ]
        if gaps:
            self._report.drift.append(statistics.fmean(gaps))
