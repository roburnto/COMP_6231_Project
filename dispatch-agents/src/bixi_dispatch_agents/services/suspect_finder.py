"""Rules that pick a few stations a cycle that look broken rather than busy."""

from collections.abc import Collection, Mapping, Sequence
from datetime import datetime, timedelta

from bixi_common.domain.demand_forecast import DemandForecast
from bixi_common.domain.station import Station
from bixi_common.domain.station_status import StationStatus

from bixi_dispatch_agents.domain.suspect import ALERT, NO_ACTIVITY, STUCK_REPORT, Suspect
from bixi_dispatch_agents.domain.system_alert import SystemAlert


class SuspectFinder:
    """Flags stations named in an alert, stuck reporting, or silent while busy.

    Stations that report themselves as not installed are already known to be out of
    service, so they are never suspects.
    """

    def __init__(
        self, stuck_hours: int, quiet_hours: int, busy_trips: int, max_suspects: int
    ) -> None:
        """Set the thresholds.

        Args:
            stuck_hours: Hours without a report after which a station counts as stuck.
            quiet_hours: Hours without a report after which a busy station is suspect.
            busy_trips: Forecast departures plus arrivals in the hour that count as busy.
            max_suspects: Most suspects returned per cycle.
        """
        self._stuck = timedelta(hours=stuck_hours)
        self._quiet = timedelta(hours=quiet_hours)
        self._busy_trips = busy_trips
        self._max = max_suspects

    def quiet(self, latest: Mapping[str, StationStatus], reference: datetime) -> list[str]:
        """List the stations silent long enough that their forecast decides.

        Args:
            latest: Every station's latest state.
            reference: The time taken as now.

        Returns:
            Station IDs whose last report is old, but not old enough to count as stuck.
        """
        return [
            station_id
            for station_id, status in latest.items()
            if status.is_installed
            and status.is_renting
            and status.reported_at is not None
            and self._quiet <= reference - status.reported_at < self._stuck
        ]

    def find(
        self,
        stations: Mapping[str, Station],
        latest: Mapping[str, StationStatus],
        forecasts: Mapping[str, DemandForecast],
        alerts: Sequence[SystemAlert],
        reference: datetime,
        skip: Collection[str],
    ) -> list[Suspect]:
        """Pick this cycle's suspects, most serious first.

        Args:
            stations: Every station by ID.
            latest: Every station's latest state.
            forecasts: The forecast hour's demand of the quiet stations.
            alerts: The current alerts.
            reference: The time taken as now.
            skip: Stations already reported or cleared today.

        Returns:
            Alert suspects, then stuck stations oldest first, then silent busy stations
            busiest first, up to the limit.
        """
        alerted: dict[str, SystemAlert] = {}
        for alert in alerts:
            if alert.active_at(reference):
                for station_id in alert.station_ids:
                    alerted.setdefault(station_id, alert)
        ranked: list[tuple[int, float, Suspect]] = []
        for station_id, status in latest.items():
            station = stations.get(station_id)
            if station is None or station_id in skip or not status.is_installed:
                continue
            ranked.extend(
                self._judge(station, status, forecasts.get(station_id), alerted, reference)
            )
        ranked.sort(key=lambda item: (item[0], item[1]))
        chosen: list[Suspect] = []
        for _, _, suspect in ranked:
            if all(s.station.station_id != suspect.station.station_id for s in chosen):
                chosen.append(suspect)
            if len(chosen) == self._max:
                break
        return chosen

    def _judge(
        self,
        station: Station,
        status: StationStatus,
        forecast: DemandForecast | None,
        alerted: Mapping[str, SystemAlert],
        reference: datetime,
    ) -> list[tuple[int, float, Suspect]]:
        """Apply every rule to one station.

        Args:
            station: The station.
            status: Its latest state.
            forecast: Its forecast for the hour, if read.
            alerted: The active alert naming each station.
            reference: The time taken as now.

        Returns:
            One ranked suspect per rule that fired, as (rule order, sort value, suspect).
        """
        found = []
        alert = alerted.get(station.station_id)
        if alert is not None:
            detail = f"Named in active alert {alert.alert_id} ({alert.type}: {alert.summary})."
            found.append((0, 0.0, Suspect(station, status, ALERT, detail)))
        if status.reported_at is None:
            detail = "Its last_reported time is implausible, near the 1970 epoch."
            found.append((1, float("-inf"), Suspect(station, status, STUCK_REPORT, detail)))
            return found
        age = reference - status.reported_at
        hours = age.total_seconds() / 3600
        if age >= self._stuck:
            detail = f"No report for {hours:.0f} h."
            found.append((1, -hours, Suspect(station, status, STUCK_REPORT, detail)))
        elif forecast is not None and status.is_renting and age >= self._quiet:
            trips = forecast.departures + forecast.arrivals
            if trips >= self._busy_trips:
                detail = f"No report for {hours:.1f} h while {trips:.1f} trips are forecast."
                found.append((2, -trips, Suspect(station, status, NO_ACTIVITY, detail)))
        return found
