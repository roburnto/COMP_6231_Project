"""The stations listed in the newest feed poll."""

from dataclasses import dataclass
from datetime import datetime

from bixi_common.domain.station_status import StationStatus


@dataclass(frozen=True)
class LiveState:
    """Latest state of the stations BIXI still lists.

    A station absent from the feed has been removed, for example for the winter, so it is
    neither busy nor broken and is left out.

    Attributes:
        statuses: Latest state by station ID, for stations still listed.
        polled_at: UTC time of the newest poll, taken as now. None if nothing was polled.
    """

    statuses: dict[str, StationStatus]
    polled_at: datetime | None
