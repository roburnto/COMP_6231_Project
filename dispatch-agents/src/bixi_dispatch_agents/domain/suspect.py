"""A station the rules flagged for investigation."""

from dataclasses import dataclass

from bixi_common.domain.station import Station
from bixi_common.domain.station_status import StationStatus

STUCK_REPORT = "stuck_report"
NO_ACTIVITY = "no_activity"
ALERT = "alert"
NORMAL = "normal"

# Kinds an investigation may report. "normal" clears a suspect and is not stored.
KINDS = (STUCK_REPORT, NO_ACTIVITY, ALERT, NORMAL)


@dataclass(frozen=True)
class Suspect:
    """One station a rule picked, with the evidence the rule saw.

    Attributes:
        station: The station.
        status: Its latest state.
        rule: Kind of anomaly the rule suspects, one of KINDS other than "normal".
        detail: One sentence on what the rule saw, used as the reason without the model.
    """

    station: Station
    status: StationStatus
    rule: str
    detail: str
