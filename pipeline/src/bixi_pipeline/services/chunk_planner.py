"""Splitting trip CSVs into byte ranges."""

import re

from bixi_pipeline.domain.csv_chunk import CsvChunk

_YEAR_IN_NAME = re.compile(r"(20\d{2})")


def year_from_filename(name: str) -> int:
    """Read the trip year from a CSV's file name.

    Args:
        name: The file name.

    Returns:
        The first four-digit year in the name.

    Raises:
        ValueError: If the name has no year.
    """
    match = _YEAR_IN_NAME.search(name)
    if match is None:
        raise ValueError(f"no year in file name: {name}")
    return int(match.group(1))


def plan_chunks(
    path: str,
    size: int,
    chunk_bytes: int,
    year: int,
    write_trips: bool,
    max_chunks: int | None = None,
) -> list[CsvChunk]:
    """Split a file into consecutive byte ranges.

    Args:
        path: Path of the CSV.
        size: Size of the file in bytes.
        chunk_bytes: Size of each range.
        year: Year of the trips in the file.
        write_trips: Whether the chunks write individual trip rows.
        max_chunks: If set, keep only this many chunks, for sample runs.

    Returns:
        Ranges that cover the file without gaps or overlaps.
    """
    chunks = [
        CsvChunk(path, start, min(start + chunk_bytes, size), year, write_trips)
        for start in range(0, size, chunk_bytes)
    ]
    return chunks if max_chunks is None else chunks[:max_chunks]
