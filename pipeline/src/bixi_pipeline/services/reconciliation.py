"""Checking that every input row is accounted for."""

from collections.abc import Iterable

from bixi_pipeline.domain.chunk_result import ChunkResult
from bixi_pipeline.domain.row_counts import RowCounts
from bixi_pipeline.services.reconciliation_error import ReconciliationError


def reconcile(results: Iterable[ChunkResult]) -> dict[int, RowCounts]:
    """Add up chunk results and verify them.

    Args:
        results: The result of every map task.

    Returns:
        Combined counters for each year.

    Raises:
        ReconciliationError: If a year's rows do not all have one outcome.
    """
    by_year: dict[int, RowCounts] = {}
    for result in results:
        by_year.setdefault(result.year, RowCounts()).add(result.counts)
    for year, counts in by_year.items():
        if counts.accounted != counts.rows:
            raise ReconciliationError(
                f"{year}: {counts.rows} rows read but {counts.accounted} accounted for"
            )
    return by_year
