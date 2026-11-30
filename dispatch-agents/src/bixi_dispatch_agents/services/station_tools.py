"""The read-only tools the local model calls while investigating a station."""

from collections.abc import Mapping, Sequence
from datetime import datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from bixi_common.domain.station import Station
from bixi_common.domain.station_status import StationStatus

from bixi_dispatch_agents.domain.suspect import KINDS
from bixi_dispatch_agents.domain.system_alert import SystemAlert
from bixi_dispatch_agents.ports.anomaly_store import AnomalyStore
from bixi_dispatch_agents.services.move_planner import MovePlanner

MONTREAL = ZoneInfo("America/Montreal")
REPORT_TOOL = "report_anomaly"
NEARBY_M = 500
NEIGHBOURS = 5
HISTORY_ROWS = 20
FORECAST_HOURS = 3

_STATION = {"type": "string", "description": "Station ID", "minLength": 1}


def _tool(name: str, description: str, properties: Mapping[str, Any], required: list[str]):
    """Build one tool definition in the chat API's function format.

    Args:
        name: Tool name.
        description: What the tool returns, for the model.
        properties: JSON schemas of the arguments.
        required: Names of required arguments.

    Returns:
        The definition.
    """
    return {
        "type": "function",
        "function": {
            "name": name,
            "description": description,
            "parameters": {
                "type": "object",
                "properties": dict(properties),
                "required": required,
            },
        },
    }


DEFINITIONS = (
    _tool(
        "get_status_history",
        "Reported changes of a station's bikes and docks, newest first.",
        {
            "station_id": _STATION,
            "hours": {"type": "integer", "minimum": 1, "maximum": 48, "description": "Hours back"},
        },
        ["station_id"],
    ),
    _tool(
        "get_forecast",
        "Forecast departures and arrivals for the next hours, and the usual average for "
        "this weekday and hour.",
        {"station_id": _STATION},
        ["station_id"],
    ),
    _tool("get_alerts", "Alerts BIXI currently publishes, such as station closures.", {}, []),
    _tool(
        "get_neighbours",
        "Stations within 500 m, and the stations most trips go to from this one at this hour, "
        "with their current state.",
        {"station_id": _STATION},
        ["station_id"],
    ),
    _tool(
        REPORT_TOOL,
        "Finish with a verdict. Use kind normal if the station looks healthy and only quiet.",
        {
            "kind": {"type": "string", "enum": list(KINDS)},
            "reason": {"type": "string", "minLength": 1, "description": "One sentence of evidence"},
        },
        ["kind", "reason"],
    ),
)


class StationTools:
    """Runs the read-only tools against one cycle's view of the cluster."""

    def __init__(
        self,
        store: AnomalyStore,
        stations: Mapping[str, Station],
        latest: Mapping[str, StationStatus],
        alerts: Sequence[SystemAlert],
        reference: datetime,
        forecast_hour: datetime,
        consistency: str,
    ) -> None:
        """Hold the cycle's state.

        Args:
            store: Reads history, forecasts and flows.
            stations: Every station by ID.
            latest: Every station's latest state by ID.
            alerts: The current alerts.
            reference: The newest report time, taken as now.
            forecast_hour: UTC start of the forecast hour.
            consistency: Level to read at.
        """
        self._store = store
        self._stations = stations
        self._latest = latest
        self._alerts = alerts
        self._reference = reference
        self._forecast_hour = forecast_hour
        self._consistency = consistency

    def run(self, name: str, arguments: Mapping[str, Any]) -> dict[str, Any]:
        """Run one read-only tool with checked arguments.

        Args:
            name: Tool name, other than report_anomaly.
            arguments: Arguments that passed the schema check.

        Returns:
            The tool's result as JSON-compatible values.

        Raises:
            ValueError: If the station is unknown.
            AnomalyReadError: If a read failed.
        """
        if name == "get_alerts":
            return {"alerts": [a.to_dict() for a in self._alerts if a.active_at(self._reference)]}
        station_id = arguments["station_id"]
        if station_id not in self._stations:
            raise ValueError(f"unknown station {station_id!r}")
        if name == "get_status_history":
            return self._history(station_id, int(arguments.get("hours", 6)))
        if name == "get_forecast":
            return self._forecast(station_id)
        return self._neighbours(station_id)

    def summary(self, station_id: str) -> dict[str, Any]:
        """Describe a station's current state, as the tools and the first message show it.

        Args:
            station_id: The station.

        Returns:
            Its name, bikes, docks, service flags and minutes since its last report.
        """
        station = self._stations[station_id]
        status = self._latest.get(station_id)
        if status is None:
            return {
                "station_id": station_id,
                "name": station.name,
                "state": "not listed in the live feed, so removed",
            }
        return {
            "station_id": station_id,
            "name": station.name,
            "bikes": status.bikes_available,
            "docks": status.docks_available,
            "installed": status.is_installed,
            "renting": status.is_renting,
            "returning": status.is_returning,
            "minutes_since_report": self._minutes(status.reported_at),
        }

    def _history(self, station_id: str, hours: int) -> dict[str, Any]:
        """Read a station's recent changes.

        Args:
            station_id: The station.
            hours: Hours back from the reference time.

        Returns:
            The number of changes and the newest of them.
        """
        changes = self._store.history(
            station_id,
            self._reference - timedelta(hours=hours),
            self._reference,
            self._consistency,
        )
        return {
            "hours": hours,
            "changes": len(changes),
            "newest": [
                {
                    "reported_at": s.reported_at.isoformat() if s.reported_at else None,
                    "bikes": s.bikes_available,
                    "docks": s.docks_available,
                    "in_service": s.in_service,
                }
                for s in changes[:HISTORY_ROWS]
            ],
        }

    def _forecast(self, station_id: str) -> dict[str, Any]:
        """Read a station's forecast and its usual demand.

        Args:
            station_id: The station.

        Returns:
            The forecast hours and the weekday-and-hour average.
        """
        end = self._forecast_hour + timedelta(hours=FORECAST_HOURS)
        hours = self._store.forecasts(
            [station_id], self._forecast_hour, end, self._consistency
        ).get(station_id, [])
        local = self._reference.astimezone(MONTREAL)
        average = self._store.average(station_id, local.weekday(), local.hour, self._consistency)
        return {
            "forecast": [
                {
                    "hour": hour.isoformat(),
                    "departures": round(f.departures, 2),
                    "arrivals": round(f.arrivals, 2),
                }
                for hour, f in hours
            ],
            "weekday_hour_average": None
            if average is None
            else {
                "departures": round(average.departures, 2),
                "arrivals": round(average.arrivals, 2),
            },
        }

    def _neighbours(self, station_id: str) -> dict[str, Any]:
        """List nearby stations and the stations trips usually go to.

        Args:
            station_id: The station.

        Returns:
            Up to five of each, with their current state.
        """
        origin = self._stations[station_id]
        located = origin.latitude is not None and origin.longitude is not None
        distances = sorted(
            (MovePlanner.distance_m(origin, other), other.station_id)
            for other in self._stations.values()
            if located
            and other.station_id != station_id
            and other.latitude is not None
            and other.longitude is not None
        )
        nearby = [
            {**self.summary(other_id), "distance_m": metres}
            for metres, other_id in distances[:NEIGHBOURS]
            if metres <= NEARBY_M
        ]
        local = self._reference.astimezone(MONTREAL)
        flows = self._store.flows(station_id, local.weekday(), local.hour, self._consistency)
        linked = [
            {**self.summary(other_id), "avg_trips_per_hour": round(trips, 2)}
            for other_id, trips in sorted(flows, key=lambda flow: -flow[1])
            if other_id in self._stations and other_id != station_id
        ][:NEIGHBOURS]
        return {"nearby": nearby, "linked_by_trips": linked}

    def _minutes(self, moment: datetime | None) -> int | None:
        """Minutes from a time to the reference time.

        Args:
            moment: A UTC time, or None.

        Returns:
            Whole minutes, or None.
        """
        if moment is None:
            return None
        return int((self._reference - moment).total_seconds() // 60)
