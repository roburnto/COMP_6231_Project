"""The Agent View's content after one refresh."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import datetime
from typing import Any


@dataclass(frozen=True)
class AgentSnapshot:
    """Who holds what among the agents, and what they traded and planned.

    Attributes:
        generated_at: UTC time of the refresh.
        consistency: Level the rows were read at, or None if nothing could be read.
        stale: Whether the rows may be out of date, because they were read at ONE or are old.
        agents: Live agents from their heartbeats, each with "agent" and "ttl".
        zones: Zone leases, each with "zone", "holder" and "ttl" in seconds.
        roles: Single-holder role leases, each with "role", "holder" and "ttl".
        suspects: Suspect claims, each with "station_id", "holder", "ttl" and "state", which
            is "investigating" while the claim is short and "done" once kept until midnight.
        tenders: Contract-net calls of the last 20 minutes, newest first, with bids and award.
        plans: The latest plan of each held zone, with its moves.
        anomalies: Today's newest anomaly verdicts, with the model that decided, or None if
            they could not be read.
        ai: Each agent's model use today and the totals, from agent_ai_metrics, or None if
            they could not be read.
        error: Why the latest refresh could not read fresh rows, if it could not.
        tenders_error: Why the trades are missing while the rest was read, if they are.
    """

    generated_at: datetime
    consistency: str | None
    stale: bool
    agents: Sequence[Mapping[str, Any]]
    zones: Sequence[Mapping[str, Any]]
    roles: Sequence[Mapping[str, Any]]
    suspects: Sequence[Mapping[str, Any]]
    tenders: Sequence[Mapping[str, Any]]
    plans: Sequence[Mapping[str, Any]]
    anomalies: Sequence[Mapping[str, Any]] | None = None
    ai: Mapping[str, Any] | None = None
    error: str | None = None
    tenders_error: str | None = None

    def marked_stale(self, error: str) -> "AgentSnapshot":
        """Keep these rows after a failed refresh, marked as stale.

        Args:
            error: Why the refresh failed.

        Returns:
            A copy with the stale marker and the error.
        """
        return replace(self, stale=True, error=error)

    def to_dict(self) -> dict[str, Any]:
        """Convert the snapshot to JSON-compatible values.

        Returns:
            The snapshot, with the time in ISO 8601 format.
        """
        return {
            "generated_at": self.generated_at.isoformat(),
            "consistency": self.consistency,
            "stale": self.stale,
            "error": self.error,
            "agents": list(self.agents),
            "zones": list(self.zones),
            "roles": list(self.roles),
            "suspects": list(self.suspects),
            "tenders": list(self.tenders),
            "tenders_error": self.tenders_error,
            "plans": list(self.plans),
            "anomalies": None if self.anomalies is None else list(self.anomalies),
            "ai": None if self.ai is None else dict(self.ai),
        }

    def ai_dict(self) -> dict[str, Any]:
        """Give only the AI metrics, with the refresh's time and level.

        Returns:
            The metrics, under "ai", beside the snapshot's time, level and stale marker.
        """
        return {
            "generated_at": self.generated_at.isoformat(),
            "consistency": self.consistency,
            "stale": self.stale,
            "error": self.error,
            "ai": None if self.ai is None else dict(self.ai),
        }
