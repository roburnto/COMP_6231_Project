"""Spotting unusual demand in a zone, and letting a model say how early the trucks should act."""

import logging
import threading
from collections.abc import Callable, Mapping, Sequence
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from bixi_common.domain.demand_forecast import DemandForecast
from bixi_common.domain.station import Station
from bixi_common.domain.station_status import StationStatus

from bixi_dispatch_agents.domain.city_event import CityEvent
from bixi_dispatch_agents.domain.model_choice import ModelChoice
from bixi_dispatch_agents.domain.model_option import ModelOption
from bixi_dispatch_agents.domain.planned_move import PlannedMove
from bixi_dispatch_agents.domain.station_balance import BIKES, DOCKS
from bixi_dispatch_agents.domain.zone_advice import ZoneAdvice
from bixi_dispatch_agents.domain.zone_anomaly import EVENT, SURGE, ZoneAnomaly
from bixi_dispatch_agents.domain.zone_snapshot import ZoneSnapshot
from bixi_dispatch_agents.ports.option_asker import OptionAsker
from bixi_dispatch_agents.ports.work_queue import WorkQueue
from bixi_dispatch_agents.services.model_asker import SCORING_GOALS
from bixi_dispatch_agents.services.move_planner import MovePlanner

logger = logging.getLogger(__name__)

MONTREAL = ZoneInfo("America/Montreal")
TASK = "zone_alert"
NORMAL = "normal"
# How much earlier than usual each level acts, as a multiple of the usual risk threshold.
LEVELS = {NORMAL: 1, "early": 2, "very_early": 3}
INSTRUCTIONS = (
    "You advise the dispatch planner of one zone of BIXI, the Montreal bike-share. The "
    "planner sends trucks to stations projected to run out of bikes or docks within the hour, "
    "and acts when fewer than a threshold of bikes or docks are projected. Something unusual "
    "is happening in this zone: a known event nearby, or stations emptying or filling much "
    "faster than the forecast. Choose how early the planner should act. Acting earlier "
    "protects stations near crowds, but spends trucks on stations that may not need them. "
    "Write the reason for a dispatcher, in plain words, as one or two "
    "complete sentences that make sense on their own. The facts give the zone's trucks and "
    "the truck trips it can still make this cycle, and how many stations are at risk of "
    "emptying and of filling at each level. Acting earlier only helps if a truck is free to "
    "act on it, so with no trip to spare an earlier level mostly reorders the same work."
    + SCORING_GOALS
)


class ZoneAlerts:
    """Finds zone anomalies and sets each zone's risk threshold, the same way live and replayed.

    A zone has an anomaly when a listed event is under way nearby, from an hour before it
    starts to an hour after it ends, or when at least a few of its stations are well off what
    the forecast expected since a snapshot taken one surge window earlier, a demand surge.
    Stations a truck move touched recently are left out of the surge check, so the zone's own
    trucks never look like demand. With no anomaly, nothing is asked and the usual threshold
    stands, so ordinary days run the solver alone. With one, the model chooses how early the
    zone acts, at most once an hour per zone whatever the anomaly, off the planning loop:
    until it answers, or when it declines or fails, the usual threshold stands. Trucks never
    wait for it.
    """

    def __init__(
        self,
        events: Sequence[CityEvent],
        asker: OptionAsker | None,
        queue: WorkQueue | None,
        risk_threshold: int,
        surge_bikes: int = 5,
        surge_stations: int = 3,
        surge_window: timedelta = timedelta(minutes=10),
        truck_window: timedelta = timedelta(hours=1),
        lead: timedelta = timedelta(hours=1),
        hold: timedelta = timedelta(hours=1),
        on_decided: Callable[[ZoneAnomaly, ModelChoice | None], None] | None = None,
    ) -> None:
        """Initialize the service.

        Args:
            events: Known events.
            asker: The shared model client, or None to keep the usual threshold.
            queue: Runs the model call off the planning loop, needed with an asker.
            risk_threshold: The usual projected bikes or docks below which a station is at
                risk.
            surge_bikes: Bikes a station must be off the forecast over one surge window.
            surge_stations: Stations that must be that far off for a surge.
            surge_window: Time over which bikes are compared with the forecast, the same live
                and replayed whatever the cycle. A snapshot older than two windows is
                replaced without comparing, such as after a zone changes hands.
            truck_window: How long after a move a station is left out of the surge check,
                as long as the longest route.
            lead: How long before an event starts, and after it ends, it counts.
            hold: How long a zone's level holds before the model is asked again.
            on_decided: Called with each anomaly the model was asked about and its choice,
                or None if it declined or failed, such as to record it live.
        """
        self._events = tuple(events)
        self._asker = asker
        self._queue = queue
        self._threshold = risk_threshold
        self._surge_bikes = surge_bikes
        self._surge_stations = surge_stations
        self._window = surge_window
        self._truck_window = truck_window
        self._lead = lead
        self._hold = hold
        self._lock = threading.Lock()
        self._advice: dict[str, ZoneAdvice] = {}
        self._snapshots: dict[str, ZoneSnapshot] = {}
        self._touched: dict[str, dict[str, datetime]] = {}
        self._on_decided = on_decided
        self.raised: list[ZoneAnomaly] = []

    def detect(
        self,
        zone: str,
        stations: Sequence[Station],
        statuses: Mapping[str, StationStatus],
        now: datetime,
    ) -> ZoneAnomaly | None:
        """Find an event near the zone, or else a surge since the zone's last snapshot.

        Args:
            zone: The zone.
            stations: Its stations.
            statuses: Their state now.
            now: UTC time of the cycle.

        Returns:
            The anomaly, or None on an ordinary cycle.
        """
        located = [s for s in stations if s.latitude is not None]
        for event in self._events:
            if not event.starts_at - self._lead <= now <= event.ends_at + self._lead:
                continue
            centre = Station("event", event.name, None, event.latitude, event.longitude)
            near = [(MovePlanner.distance_m(s, centre), s) for s in located]
            near = [(d, s) for d, s in near if d <= event.radius_m]
            if near:
                distance, station = min(near, key=lambda pair: (pair[0], pair[1].station_id))
                local = event.starts_at.astimezone(MONTREAL).strftime("%Y-%m-%d %H:%M")
                return ZoneAnomaly(
                    zone,
                    EVENT,
                    f"{event.name}, from {local} Montreal time, {distance} m from {station.name}",
                )
        snapshot = self._snapshots.get(zone)
        if snapshot is None or not self._window <= now - snapshot.taken_at <= 2 * self._window:
            return None
        hours = (now - snapshot.taken_at).total_seconds() / 3600
        recent = self._recently_moved(zone, now)
        gaps = sorted(
            (
                (
                    abs(
                        status.bikes_available
                        - snapshot.bikes[station_id]
                        - snapshot.net_per_hour[station_id] * hours
                    ),
                    station_id,
                )
                for station_id, status in statuses.items()
                if station_id in snapshot.bikes and station_id not in recent
            ),
            reverse=True,
        )
        off = [(gap, station_id) for gap, station_id in gaps if gap >= self._surge_bikes]
        if len(off) < self._surge_stations:
            return None
        names = {s.station_id: s.name for s in stations}
        listed = ", ".join(f"{names.get(sid, sid)} ({gap:.0f} bikes)" for gap, sid in off[:5])
        minutes = round(hours * 60)
        return ZoneAnomaly(
            zone,
            SURGE,
            f"{len(off)} stations are at least {self._surge_bikes} bikes off the forecast "
            f"over the last {minutes} minutes: {listed}",
        )

    def threshold(
        self,
        anomaly: ZoneAnomaly | None,
        statuses: Mapping[str, StationStatus],
        forecasts: Mapping[str, DemandForecast],
        now: datetime,
        trucks: int | None = None,
        trips: int | None = None,
        busy: int | None = None,
    ) -> tuple[int, ModelChoice | None]:
        """The risk threshold the zone plans with this cycle.

        Args:
            anomaly: The zone's anomaly this cycle, or None.
            statuses: Its stations' state.
            forecasts: Its stations' forecasts for the hour.
            now: UTC time of the cycle.
            trucks: Trucks the zone has this cycle, or None if unknown.
            trips: Truck trips it can still start this cycle, or None if unknown.
            busy: Its trucks still on a route, or None if not tracked, as live.

        Returns:
            The threshold, and the model's choice behind it, or None for the usual one.
        """
        if anomaly is None or self._asker is None or self._queue is None:
            return self._threshold, None
        with self._lock:
            advice = self._advice.get(anomaly.zone)
            fresh = advice is not None and now - advice.asked_at < self._hold
            if not fresh:
                advice = ZoneAdvice(now)
                self._advice[anomaly.zone] = advice
                self.raised.append(anomaly)
        assert advice is not None
        if not fresh:
            self._submit(anomaly, advice, statuses, forecasts, trucks, trips, busy)
        with self._lock:
            choice = advice.choice
        if choice is None:
            return self._threshold, None
        return self._threshold * LEVELS[choice.option_id], choice

    def expect(
        self,
        zone: str,
        statuses: Mapping[str, StationStatus],
        forecasts: Mapping[str, DemandForecast],
        moves: Sequence[PlannedMove],
        now: datetime,
    ) -> None:
        """Note the moves that touch the zone, and take a new snapshot when one is due.

        Call it after detect in each cycle. A snapshot is due when the zone has none, or its
        last one is at least one surge window old, so detect has just compared with it or
        found it too old.

        Args:
            zone: The zone.
            statuses: Its stations' state this cycle.
            forecasts: Their forecasts for the hour.
            moves: Moves sent this cycle whose bikes may move at its stations, or none live,
                where no truck carries them out.
            now: UTC time of the cycle.
        """
        touched = self._touched.setdefault(zone, {})
        for move in moves:
            for station_id in (move.from_station_id, move.to_station_id):
                if station_id in statuses:
                    touched[station_id] = now
        snapshot = self._snapshots.get(zone)
        if snapshot is not None and now - snapshot.taken_at < self._window:
            return
        net: dict[str, float] = {}
        for station_id in statuses:
            forecast = forecasts.get(station_id)
            net[station_id] = 0.0 if forecast is None else forecast.arrivals - forecast.departures
        self._snapshots[zone] = ZoneSnapshot(
            now, {sid: status.bikes_available for sid, status in statuses.items()}, net
        )

    def _recently_moved(self, zone: str, now: datetime) -> set[str]:
        """Stations whose bikes a truck may have moved since the zone's last snapshot.

        Args:
            zone: The zone.
            now: UTC time of the cycle.

        Returns:
            Stations touched by a move within the truck window plus one surge window.
        """
        touched = self._touched.get(zone, {})
        cutoff = now - self._truck_window - self._window
        for station_id in [sid for sid, at in touched.items() if at < cutoff]:
            del touched[station_id]
        return set(touched)

    def _submit(
        self,
        anomaly: ZoneAnomaly,
        advice: ZoneAdvice,
        statuses: Mapping[str, StationStatus],
        forecasts: Mapping[str, DemandForecast],
        trucks: int | None = None,
        trips: int | None = None,
        busy: int | None = None,
    ) -> None:
        """Ask the model for the zone's level on the queue.

        Args:
            anomaly: The anomaly.
            advice: Where the answer goes.
            statuses: The zone's stations' state.
            forecasts: Their forecasts for the hour.
            trucks: Trucks the zone has this cycle, or None if unknown.
            trips: Truck trips it can still start this cycle, or None if unknown.
            busy: Its trucks still on a route, or None if not tracked.
        """
        asker = self._asker
        assert asker is not None and self._queue is not None
        options = [
            ModelOption(
                level,
                f"Act when fewer than {self._threshold * factor} bikes or docks are projected",
            )
            for level, factor in LEVELS.items()
        ]
        at_risk = {
            factor: sum(
                1
                for station_id, status in statuses.items()
                if _projected_low(status, forecasts.get(station_id), self._threshold * factor)
            )
            for factor in LEVELS.values()
        }
        emptying = {
            factor: sum(
                1
                for station_id, status in statuses.items()
                if _projected_low(
                    status, forecasts.get(station_id), self._threshold * factor, BIKES
                )
            )
            for factor in LEVELS.values()
        }
        facts = {
            "zone": anomaly.zone,
            "kind": anomaly.kind,
            "what": anomaly.detail,
            "stations": len(statuses),
            "stations_at_risk_by_level": {
                level: at_risk[factor] for level, factor in LEVELS.items()
            },
            "stations_emptying_by_level": {
                level: emptying[factor] for level, factor in LEVELS.items()
            },
            "stations_filling_by_level": {
                level: at_risk[factor] - emptying[factor] for level, factor in LEVELS.items()
            },
        }
        if trucks is not None:
            facts["trucks"] = trucks
        if trips is not None:
            facts["truck_trips_this_cycle"] = trips
        if busy is not None:
            facts["trucks_busy"] = busy

        def ask() -> None:
            """Ask the model and keep its answer for this and later cycles."""
            choice = None
            try:
                choice = asker.choose(TASK, INSTRUCTIONS, facts, options)
            finally:
                with self._lock:
                    advice.choice = choice
                    advice.done = True
            if self._on_decided is not None:
                self._on_decided(anomaly, choice)
            if choice is not None:
                logger.info(
                    "%s %s: %s, so %s (%s): %s",
                    anomaly.zone,
                    anomaly.kind,
                    anomaly.detail,
                    choice.option_id,
                    choice.model,
                    choice.reason,
                )

        if not self._queue.submit(TASK, ask):
            with self._lock:
                advice.done = True


def _projected_low(
    status: StationStatus,
    forecast: DemandForecast | None,
    threshold: int,
    kind: str | None = None,
) -> bool:
    """Whether a station is projected below a threshold of bikes or docks within the hour.

    Args:
        status: Its state.
        forecast: Its forecast for the hour, or None.
        threshold: The threshold.
        kind: "bikes" to look only at emptying, "docks" only at filling, or None for both.

    Returns:
        True if it would count as at risk at that threshold.
    """
    if not status.in_service:
        return False
    net = 0.0 if forecast is None else forecast.arrivals - forecast.departures
    empty = status.bikes_available + net < threshold
    full = status.docks_available - net < threshold
    if kind == BIKES:
        return empty
    if kind == DOCKS:
        return full
    return empty or full
