"""The outcome of processing one chunk."""

from dataclasses import dataclass

from bixi_pipeline.domain.row_counts import RowCounts


@dataclass(frozen=True)
class ChunkResult:
    """Counters from one map task.

    Attributes:
        year: Year of the chunk's file.
        counts: Row counters for the chunk.
    """

    year: int
    counts: RowCounts
