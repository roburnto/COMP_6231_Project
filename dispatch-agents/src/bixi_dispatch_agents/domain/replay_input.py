"""Everything one replay reads before it runs."""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime

from bixi_common.domain.demand_forecast import DemandForecast
from bixi_common.domain.station import Station

from bixi_dispatch_agents.domain.station_event import StationEvent


@dataclass(frozen=True)
class ReplayInput:
    """The stations, their starting counts, the trips and the forecasts of one window.

    Attributes:
        start_at: UTC start of the window.
        minutes: Length of the window.
        stations: Every simulated station.
        start: Bikes and docks of each simulated station at the start, by station ID.
        from_snapshot: Stations whose start came from the recorded snapshot. The others
            start at half of their bikes plus docks.
        events: Trip starts and ends in the window, in time order.
        skipped_events: Trip starts and ends at stations that are not simulated.
        forecasts: Forecast per station, by UTC hour.
        forecast_sources: Number of station-hours per source, "model" or "average".
    """

    start_at: datetime
    minutes: int
    stations: tuple[Station, ...]
    start: Mapping[str, tuple[int, int]]
    from_snapshot: frozenset[str]
    events: tuple[StationEvent, ...]
    skipped_events: int
    forecasts: Mapping[datetime, Mapping[str, DemandForecast]]
    forecast_sources: Mapping[str, int]
