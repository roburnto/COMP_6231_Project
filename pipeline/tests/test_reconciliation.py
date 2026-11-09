"""Tests for reconciliation."""

import pytest

from bixi_pipeline.domain.chunk_result import ChunkResult
from bixi_pipeline.domain.row_counts import RowCounts
from bixi_pipeline.services.reconciliation import reconcile
from bixi_pipeline.services.reconciliation_error import ReconciliationError


def test_results_are_added_up_per_year() -> None:
    """Chunks from the same year are combined."""
    results = [
        ChunkResult(2025, RowCounts(rows=2, both_matched=2)),
        ChunkResult(2025, RowCounts(rows=1, malformed=1)),
        ChunkResult(2026, RowCounts(rows=1, neither_matched=1)),
    ]

    by_year = reconcile(results)

    assert by_year[2025].rows == 3
    assert by_year[2026].rows == 1


def test_unaccounted_rows_fail_the_run() -> None:
    """A row without an outcome stops the run."""
    with pytest.raises(ReconciliationError):
        reconcile([ChunkResult(2026, RowCounts(rows=2, both_matched=1))])
