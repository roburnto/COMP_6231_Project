"""The anomaly role: each cycle, pick suspect stations and investigate them."""

import logging
import threading
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

from bixi_common.domain.station import Station
from bixi_common.ports.node_registry import NodeRegistry

from bixi_dispatch_agents.domain.agent_run_report import AgentRunReport
from bixi_dispatch_agents.ports.anomaly_read_error import AnomalyReadError
from bixi_dispatch_agents.ports.anomaly_store import AnomalyStore
from bixi_dispatch_agents.ports.chat_model import ChatModel
from bixi_dispatch_agents.ports.zone_read_error import ZoneReadError
from bixi_dispatch_agents.ports.zone_source import ZoneSource
from bixi_dispatch_agents.services.anomaly_investigator import AnomalyInvestigator
from bixi_dispatch_agents.services.model_announcer import MODEL_CAPABILITY
from bixi_dispatch_agents.services.station_tools import StationTools
from bixi_dispatch_agents.services.suspect_finder import SuspectFinder

logger = logging.getLogger(__name__)

MONTREAL = ZoneInfo("America/Montreal")
LEVELS = ("QUORUM", "ONE")


class AnomalyAgent:
    """Runs while this agent holds the anomaly role, so one agent in the cluster does it."""

    def __init__(
        self,
        store: AnomalyStore,
        source: ZoneSource,
        registry: NodeRegistry,
        finder: SuspectFinder,
        investigator: AnomalyInvestigator,
        model_at: Callable[[str], ChatModel],
        report: AgentRunReport,
        active: threading.Event,
        node_id: str,
        cycle_seconds: int,
        forecast_hour: datetime | None,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        """Initialize the role without reading anything yet.

        Args:
            store: Reads state and stores anomalies.
            source: Reads the stations.
            registry: Lists the nodes and the models they offer.
            finder: The rules that pick suspects.
            investigator: Reaches a verdict on each suspect.
            model_at: Builds a model client for a URL found in the registry.
            report: Collects the run's totals.
            active: Set while this agent holds the anomaly role.
            node_id: This node, whose own model is preferred.
            cycle_seconds: Time between the starts of two cycles.
            forecast_hour: A fixed forecast hour in UTC, or None for the current hour.
            clock: Current UTC time.
        """
        self._store = store
        self._source = source
        self._registry = registry
        self._finder = finder
        self._investigator = investigator
        self._model_at = model_at
        self._report = report
        self._active = active
        self._node_id = node_id
        self._cycle_seconds = cycle_seconds
        self._forecast_hour = forecast_hour
        self._clock = clock
        self._stations: dict[str, Station] = {}
        self._cleared: dict[date, set[str]] = {}

    def run(self, stop: threading.Event) -> None:
        """Run a cycle each interval while holding the role, until stopped.

        Args:
            stop: Set to end the loop.
        """
        while not stop.is_set():
            if self._active.is_set():
                try:
                    self.run_once()
                # One failed cycle must not end the role; the next cycle tries again.
                except Exception:
                    logger.exception("Anomaly cycle failed")
            stop.wait(self._cycle_seconds)

    def run_once(self) -> int:
        """Pick this cycle's suspects, investigate each one, and store the anomalies.

        Returns:
            Anomalies stored.
        """
        now = self._clock()
        today = now.astimezone(MONTREAL).date()
        for level in LEVELS:
            try:
                stations = self._read_stations(level)
                live = self._store.latest(level)
                alerts = self._store.alerts(level)
                skip = self._store.reported(today, level) | self._cleared.get(today, set())
                break
            except (AnomalyReadError, ZoneReadError) as error:
                logger.warning("Anomaly reads failed at %s: %s", level, error)
        else:
            return 0
        self._cleared = {today: self._cleared.get(today, set())}
        # The newest poll is taken as now, so a replayed hour is judged at its own time.
        latest = live.statuses
        reference = live.polled_at or now
        hour = self._forecast_hour or now.replace(minute=0, second=0, microsecond=0)
        forecasts = self._forecasts(self._finder.quiet(latest, reference), hour, level)
        suspects = self._finder.find(stations, latest, forecasts, alerts, reference, skip)
        self._report.anomaly_cycles += 1
        self._report.suspects += len(suspects)
        if not suspects:
            return 0
        model = self._model()
        tools = StationTools(self._store, stations, latest, alerts, reference, hour, level)
        stored = 0
        for suspect in suspects:
            investigation = self._investigator.investigate(suspect, tools, model)
            # Once the model fails, the rest of the cycle is decided by the rules alone.
            if investigation.model_unavailable:
                model = None
            verdict = investigation.report
            if verdict.is_anomaly:
                stored += self._store.write(verdict, level)
            else:
                self._cleared[today].add(verdict.station_id)
            self._report.add_investigation(investigation)
            logger.info(
                "Station %s: %s (%s) %s",
                verdict.station_id,
                verdict.kind,
                "model" if verdict.llm else "rules",
                verdict.reason,
            )
        return stored

    def _read_stations(self, level: str) -> dict[str, Station]:
        """Read the stations once, then reuse them.

        Args:
            level: "QUORUM" or "ONE".

        Returns:
            Every station by ID.
        """
        if not self._stations:
            self._stations = {s.station_id: s for s in self._source.stations(level)}
        return self._stations

    def _forecasts(self, station_ids: list[str], hour: datetime, level: str) -> dict:
        """Read the forecast hour's demand of the quiet stations.

        Args:
            station_ids: The quiet stations.
            hour: UTC start of the forecast hour.
            level: "QUORUM" or "ONE".

        Returns:
            Demand by station ID, empty if the reads failed, so only the other rules run.
        """
        if not station_ids:
            return {}
        try:
            windows = self._store.forecasts(station_ids, hour, hour + timedelta(hours=1), level)
        except AnomalyReadError as error:
            logger.warning("Forecast reads failed: %s", error)
            return {}
        return {station_id: hours[0][1] for station_id, hours in windows.items()}

    def _model(self) -> ChatModel | None:
        """Find a model announced in the registry, preferring this node's own.

        Returns:
            A client for it, or None if no node offers one.
        """
        nodes = self._registry.nodes() or []
        offers = sorted(
            (record.node_id != self._node_id, record.capabilities[MODEL_CAPABILITY])
            for record in nodes
            if MODEL_CAPABILITY in record.capabilities
        )
        return self._model_at(offers[0][1]) if offers else None
