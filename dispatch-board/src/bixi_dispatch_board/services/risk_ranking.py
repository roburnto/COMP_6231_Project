"""Ranking stations by how close they are to running out of bikes or docks."""

from bixi_common.domain.demand_forecast import DemandForecast

from bixi_dispatch_board.domain.board_reading import BoardReading
from bixi_dispatch_board.domain.station_risk import StationRisk

_NO_DEMAND = DemandForecast(departures=0.0, arrivals=0.0)


def rank_stations(reading: BoardReading) -> tuple[list[StationRisk], int, int]:
    """Rank in-service stations, most urgent first.

    A station's bikes at the end of the hour are its bikes now plus forecast arrivals minus
    forecast departures, and its docks move the other way. Fullness is judged by docks rather
    than capacity, because disabled docks make capacity unreliable.

    Args:
        reading: Stations, latest state and forecasts from one refresh.

    Returns:
        The ranked stations, the number left out as out of service, and the number left out
        because they have no latest state.
    """
    ranked: list[StationRisk] = []
    out_of_service = 0
    without_status = 0
    for station in reading.stations:
        status = reading.statuses.get(station.station_id)
        if status is None:
            without_status += 1
            continue
        if not status.in_service:
            out_of_service += 1
            continue
        forecast = reading.forecasts.get(station.station_id)
        demand = forecast if forecast is not None else _NO_DEMAND
        net = demand.arrivals - demand.departures
        projected_bikes = status.bikes_available + net
        projected_docks = status.docks_available - net
        ranked.append(
            StationRisk(
                station_id=station.station_id,
                name=station.name,
                arrondissement=station.arrondissement,
                bikes_available=status.bikes_available,
                docks_available=status.docks_available,
                predicted_departures=demand.departures,
                predicted_arrivals=demand.arrivals,
                projected_bikes=projected_bikes,
                projected_docks=projected_docks,
                kind="empty" if projected_bikes <= projected_docks else "full",
                forecast_missing=forecast is None,
                latitude=station.latitude,
                longitude=station.longitude,
            )
        )
    ranked.sort(key=lambda row: (row.score, row.station_id))
    return ranked, out_of_service, without_status
