"""The suspects one anomaly cycle found, with what is needed to investigate them."""

from dataclasses import dataclass
from datetime import date
from typing import TYPE_CHECKING

from bixi_dispatch_agents.domain.suspect import Suspect

if TYPE_CHECKING:
    from bixi_dispatch_agents.services.station_tools import StationTools


@dataclass(frozen=True)
class SensedSuspects:
    """What the rules picked in one cycle, before any claim or investigation.

    Attributes:
        day: Montreal day of the cycle.
        level: Consistency level the state was read at.
        suspects: The suspects, most important first.
        tools: The read-only tools over that state, for the model.
    """

    day: date
    level: str
    suspects: tuple[Suspect, ...]
    tools: "StationTools"
