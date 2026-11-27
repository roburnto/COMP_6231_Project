"""The live state and forecasts read for one zone."""

from collections.abc import Mapping
from dataclasses import dataclass

from bixi_common.domain.demand_forecast import DemandForecast
from bixi_common.domain.station_status import StationStatus


@dataclass(frozen=True)
class ZoneReading:
    """Rows read for one zone's stations, all at one consistency level.

    Attributes:
        statuses: Latest state by station ID, for stations that have one.
        forecasts: Forecast for the hour by station ID, for stations that have one.
        requests: Database requests the reading took.
    """

    statuses: Mapping[str, StationStatus]
    forecasts: Mapping[str, DemandForecast]
    requests: int
