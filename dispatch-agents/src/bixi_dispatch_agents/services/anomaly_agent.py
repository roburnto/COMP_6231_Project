"""The anomaly role: each cycle, pick suspect stations and investigate them."""

import logging
import threading
from collections.abc import Callable, Sequence
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

from bixi_common.domain.station import Station
from bixi_common.ports.node_registry import NodeRegistry

from bixi_dispatch_agents.domain.agent_run_report import AgentRunReport
from bixi_dispatch_agents.domain.model_offer import HOSTED, LOCAL, OLLAMA_API, ModelOffer
from bixi_dispatch_agents.domain.sensed_suspects import SensedSuspects
from bixi_dispatch_agents.ports.anomaly_read_error import AnomalyReadError
from bixi_dispatch_agents.ports.anomaly_store import AnomalyStore
from bixi_dispatch_agents.ports.chat_model import ChatModel
from bixi_dispatch_agents.ports.zone_read_error import ZoneReadError
from bixi_dispatch_agents.ports.zone_source import ZoneSource
from bixi_dispatch_agents.services.anomaly_investigator import AnomalyInvestigator
from bixi_dispatch_agents.services.model_announcer import (
    API_CAPABILITY,
    MODEL_CAPABILITY,
    NAME_CAPABILITY,
)
from bixi_dispatch_agents.services.station_tools import StationTools
from bixi_dispatch_agents.services.suspect_claims import SuspectClaims
from bixi_dispatch_agents.services.suspect_finder import SuspectFinder

logger = logging.getLogger(__name__)

MONTREAL = ZoneInfo("America/Montreal")
LEVELS = ("QUORUM", "ONE")


class AnomalyAgent:
    """Investigates suspect stations while active, sharing them with the other agents.

    With claims, every agent runs this and investigates only the suspects it claims, so the
    work is spread over the cluster and a dead agent's suspects pass to the others. Without
    claims, it investigates every suspect it finds, for a single agent.
    """

    def __init__(
        self,
        store: AnomalyStore,
        source: ZoneSource,
        registry: NodeRegistry,
        finder: SuspectFinder,
        investigator: AnomalyInvestigator,
        model_for: Callable[[ModelOffer], ChatModel],
        report: AgentRunReport,
        active: threading.Event,
        node_id: str,
        cycle_seconds: int,
        forecast_hour: datetime | None,
        hosted: ModelOffer | None = None,
        order: Sequence[str] = (LOCAL, HOSTED),
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        claims: SuspectClaims | None = None,
        claims_per_cycle: int = 3,
    ) -> None:
        """Initialize the role without reading anything yet.

        Args:
            store: Reads state and stores anomalies.
            source: Reads the stations.
            registry: Lists the nodes and the models they offer.
            finder: The rules that pick suspects.
            investigator: Reaches a verdict on each suspect.
            model_for: Builds a client for a model offer.
            report: Collects the run's totals.
            active: Set while this agent does anomaly work.
            node_id: This node, whose own model is preferred.
            cycle_seconds: Time between the starts of two cycles.
            forecast_hour: A fixed forecast hour in UTC, or None for the current hour.
            hosted: This node's hosted model, or None. Its key never leaves this node.
            order: Which kind of model to try first, "local" or "hosted".
            clock: Current UTC time.
            claims: Shares suspects with the other agents, or None to take every suspect.
            claims_per_cycle: Most suspects this agent claims each cycle, with claims.
        """
        self._claims = claims
        self._claims_per_cycle = claims_per_cycle
        self._store = store
        self._source = source
        self._registry = registry
        self._finder = finder
        self._investigator = investigator
        self._model_for = model_for
        self._report = report
        self._active = active
        self._node_id = node_id
        self._cycle_seconds = cycle_seconds
        self._forecast_hour = forecast_hour
        self._hosted = hosted
        self._order = tuple(order)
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

    def sense(self, skip_done: bool = True) -> SensedSuspects | None:
        """Read the state and let the rules pick suspects, without claiming or investigating.

        Args:
            skip_done: Whether to leave out stations already reported or cleared today. A
                comparison of models keeps them, so it can be repeated on the same state.

        Returns:
            The suspects with the tools to investigate them, or None if the reads failed at
            every level.
        """
        now = self._clock()
        today = now.astimezone(MONTREAL).date()
        for level in LEVELS:
            try:
                stations = self._read_stations(level)
                live = self._store.latest(level)
                alerts = self._store.alerts(level)
                skip: set[str] = set()
                if skip_done:
                    skip = self._store.reported(today, level) | self._cleared.get(today, set())
                break
            except (AnomalyReadError, ZoneReadError) as error:
                logger.warning("Anomaly reads failed at %s: %s", level, error)
        else:
            return None
        # The newest poll is taken as now, so a replayed hour is judged at its own time.
        latest = live.statuses
        reference = live.polled_at or now
        hour = self._forecast_hour or now.replace(minute=0, second=0, microsecond=0)
        forecasts = self._forecasts(self._finder.quiet(latest, reference), hour, level)
        suspects = self._finder.find(stations, latest, forecasts, alerts, reference, skip)
        tools = StationTools(self._store, stations, latest, alerts, reference, hour, level)
        return SensedSuspects(today, level, tuple(suspects), tools)

    def run_once(self) -> int:
        """Pick this cycle's suspects, investigate each one, and store the anomalies.

        Returns:
            Anomalies stored.
        """
        sensed = self.sense()
        if sensed is None:
            return 0
        today, level, tools = sensed.day, sensed.level, sensed.tools
        self._cleared = {today: self._cleared.get(today, set())}
        suspects = list(sensed.suspects)
        if self._claims is not None:
            suspects = self._claims.claim(today, suspects, self._claims_per_cycle)
        self._report.anomaly_cycles += 1
        self._report.suspects += len(suspects)
        if not suspects:
            return 0
        models = [(offer.label, self._model_for(offer)) for offer in self.candidates()]
        stored = 0
        for suspect in suspects:
            investigation = self._investigator.investigate(suspect, tools, models)
            # A model that failed is not asked again this cycle, so later suspects go straight on.
            models = [m for m in models if m[0] not in investigation.failed_models]
            verdict = investigation.report
            if verdict.is_anomaly:
                stored += self._store.write(verdict, level)
            else:
                self._cleared[today].add(verdict.station_id)
            if self._claims is not None:
                self._claims.finish(today, verdict.station_id)
            self._report.add_investigation(investigation)
            logger.info(
                "Station %s: %s (%s) %s",
                verdict.station_id,
                verdict.kind,
                verdict.model or "rules",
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

    def candidates(self) -> list[ModelOffer]:
        """List the models to try, best first.

        Local models are those announced in the registry, this node's own first. The hosted
        model is this node's own setting. The order of the two kinds follows the setting.

        Returns:
            The offers, empty if there is no model at all.
        """
        local = sorted(
            (
                ModelOffer(
                    LOCAL,
                    record.node_id,
                    record.capabilities.get(API_CAPABILITY, OLLAMA_API),
                    record.capabilities[MODEL_CAPABILITY],
                    record.capabilities[NAME_CAPABILITY],
                )
                for record in self._registry.nodes() or []
                if record.capabilities.get(MODEL_CAPABILITY)
                and record.capabilities.get(NAME_CAPABILITY)
            ),
            key=lambda offer: (offer.source != self._node_id, offer.source),
        )
        by_kind = {LOCAL: local, HOSTED: [self._hosted] if self._hosted else []}
        return [offer for kind in self._order for offer in by_kind[kind]]
