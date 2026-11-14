"""Tests for the run report."""

from bixi_pipeline.domain.load_report import LoadReport
from bixi_pipeline.domain.row_counts import RowCounts


def test_report_includes_flows_and_arrondissements() -> None:
    """The report shows flow rows written and stations given an arrondissement."""
    report = LoadReport(
        by_year={2026: RowCounts(rows=2, endpoints=4, endpoints_matched=3)},
        hourly_rows=1,
        demand_rows=2,
        flow_rows=3,
        arrondissement_stations=4,
        elapsed_seconds=1.25,
    ).to_dict()

    assert (report["flow_rows"], report["arrondissement_stations"]) == (3, 4)
    assert report["years"]["2026"]["endpoint_match_rate"] == 0.75
