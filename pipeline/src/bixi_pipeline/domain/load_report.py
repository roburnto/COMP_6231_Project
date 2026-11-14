"""The summary of a pipeline run."""

from dataclasses import dataclass
from typing import Any

from bixi_pipeline.domain.row_counts import RowCounts


@dataclass(frozen=True)
class LoadReport:
    """Totals for a completed run.

    Attributes:
        by_year: Row counters for each input year.
        hourly_rows: Rows written to station_hourly_counts.
        demand_rows: Rows written to station_hourly_demand.
        flow_rows: Rows written to station_pair_flows.
        arrondissement_stations: Stations given an arrondissement.
        elapsed_seconds: Wall-clock duration of the map and reduce work.
    """

    by_year: dict[int, RowCounts]
    hourly_rows: int
    demand_rows: int
    flow_rows: int
    arrondissement_stations: int
    elapsed_seconds: float

    def to_dict(self) -> dict[str, Any]:
        """Convert the report to JSON-compatible values.

        Returns:
            The report, with a match rate added for each year.
        """
        years = {}
        for year, counts in sorted(self.by_year.items()):
            summary: dict[str, Any] = dict(vars(counts))
            rate = counts.endpoints_matched / counts.endpoints if counts.endpoints else 0.0
            summary["endpoint_match_rate"] = round(rate, 4)
            years[str(year)] = summary
        return {
            "total_rows": sum(counts.rows for counts in self.by_year.values()),
            "years": years,
            "hourly_rows": self.hourly_rows,
            "demand_rows": self.demand_rows,
            "flow_rows": self.flow_rows,
            "arrondissement_stations": self.arrondissement_stations,
            "elapsed_seconds": round(self.elapsed_seconds, 1),
        }
