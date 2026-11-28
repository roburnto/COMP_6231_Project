"""One live row of agent_leases."""

from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True)
class LeaseRow:
    """A lease and who holds it.

    Attributes:
        lease: Name of the lease: "zone:<name>" for a zone, "role:<name>" for a single-holder
            role, or "agent:<id>" for a live agent.
        holder: ID of the process holding it.
        renewed_at: UTC time of the last write to the lease, from WRITETIME.
    """

    lease: str
    holder: str
    renewed_at: datetime | None
