"""The verdict on one suspect station."""

from dataclasses import dataclass
from datetime import datetime

from bixi_dispatch_agents.domain.suspect import NORMAL


@dataclass(frozen=True)
class AnomalyReport:
    """One row of station_anomalies, or a cleared suspect.

    Attributes:
        station_id: The station.
        kind: One of the suspect kinds, or "normal" if the station looks healthy.
        reason: One sentence of evidence.
        llm: Whether a model gave the verdict, rather than the rules alone.
        detected_at: UTC time of the verdict.
        model: Which model gave it and where it ran, or None for the rules.
    """

    station_id: str
    kind: str
    reason: str
    llm: bool
    detected_at: datetime
    model: str | None = None

    @property
    def is_anomaly(self) -> bool:
        """Whether the verdict is an anomaly to store, rather than a cleared suspect."""
        return self.kind != NORMAL
