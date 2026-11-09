"""A byte range of a trip CSV."""

from dataclasses import dataclass


@dataclass(frozen=True)
class CsvChunk:
    """One unit of map work.

    Attributes:
        path: Path of the CSV, the same on every worker.
        start: Offset of the first byte in the range.
        end: Offset just past the last byte in the range.
        year: Year of the trips in the file.
        write_trips: Whether this chunk writes individual trip rows.
    """

    path: str
    start: int
    end: int
    year: int
    write_trips: bool
