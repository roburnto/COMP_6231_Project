"""Tests for chunk planning and chunk reading."""

from pathlib import Path

import pytest

from bixi_pipeline.adapters.csv_chunk_reader import read_chunk_lines, read_header
from bixi_pipeline.services.chunk_planner import plan_chunks, year_from_filename


def _write_csv(path: Path, rows: list[str]) -> None:
    """Write a header and rows to a CSV file."""
    path.write_bytes(("HEADER\n" + "\n".join(rows) + "\n").encode("utf-8"))


def test_chunks_cover_the_file_without_gaps() -> None:
    """Consecutive ranges meet exactly and end at the file size."""
    chunks = plan_chunks("f.csv", 25, 10, 2026, False)

    assert [(c.start, c.end) for c in chunks] == [(0, 10), (10, 20), (20, 25)]


def test_max_chunks_limits_a_sample_run() -> None:
    """Only the requested number of chunks is kept."""
    assert len(plan_chunks("f.csv", 100, 10, 2026, False, max_chunks=3)) == 3


@pytest.mark.parametrize("chunk_bytes", [1, 2, 3, 5, 7, 11, 16, 64, 1000])
def test_every_line_is_read_exactly_once(tmp_path: Path, chunk_bytes: int) -> None:
    """Any chunk size yields every data line once, and never the header."""
    path = tmp_path / "trips.csv"
    rows = [f"row-{i}-" + "x" * (i % 7) for i in range(50)]
    _write_csv(path, rows)
    chunks = plan_chunks(str(path), path.stat().st_size, chunk_bytes, 2026, False)

    read = [line for chunk in chunks for line in read_chunk_lines(chunk)]

    assert read == rows


def test_read_header_removes_a_byte_order_mark(tmp_path: Path) -> None:
    """A byte order mark is not treated as part of the first column."""
    path = tmp_path / "trips.csv"
    path.write_bytes("﻿A,B\r\n1,2\r\n".encode())

    assert read_header(str(path)) == "A,B"


def test_year_is_read_from_the_file_name() -> None:
    """The year comes from BIXI's naming pattern."""
    assert year_from_filename("DonneesOuvertes2025_0102.csv") == 2025


def test_a_name_without_a_year_is_rejected() -> None:
    """A file name with no year is an error."""
    with pytest.raises(ValueError):
        year_from_filename("trips.csv")
