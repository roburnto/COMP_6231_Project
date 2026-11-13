"""Per-station counters produced by a map task for one reducer."""

from dataclasses import dataclass, field

from bixi_pipeline.services.arrondissement_counts import ArrondissementCounts
from bixi_pipeline.services.hourly_counts import HourlyCounts
from bixi_pipeline.services.pair_flows import PairFlows


@dataclass
class StationAggregates:
    """Counters for the stations routed to one reducer.

    Attributes:
        hourly: Departures and arrivals per station and hour.
        flows: Trips per origin, destination and local weekday and hour.
        arrondissements: Endpoint tallies of each station's arrondissement.
    """

    hourly: HourlyCounts = field(default_factory=dict)
    flows: PairFlows = field(default_factory=dict)
    arrondissements: ArrondissementCounts = field(default_factory=dict)
