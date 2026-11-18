"""Everything the board reads in one refresh."""

from collections.abc import Mapping
from dataclasses import dataclass

from bixi_dispatch_board.domain.demand_forecast import DemandForecast
from bixi_dispatch_board.domain.station import Station
from bixi_dispatch_board.domain.station_status import StationStatus


@dataclass(frozen=True)
class BoardReading:
    """The rows read for one refresh, all at one consistency level.

    Attributes:
        stations: Every station in the stations table.
        statuses: Latest state by station ID, for stations that have one.
        forecasts: Forecast for the board's hour by station ID, for stations that have one.
        requests: Database requests the reading took.
    """

    stations: tuple[Station, ...]
    statuses: Mapping[str, StationStatus]
    forecasts: Mapping[str, DemandForecast]
    requests: int
