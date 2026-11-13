"""Reading lines from byte ranges of a CSV."""

from collections.abc import Iterator

from bixi_pipeline.domain.csv_chunk import CsvChunk

_READ_BUFFER_BYTES = 1_048_576


def read_header(path: str) -> str:
    """Read a CSV's header line.

    Args:
        path: Path of the CSV.

    Returns:
        The header, without a byte order mark or line ending.
    """
    with open(path, encoding="utf-8-sig", newline="") as handle:
        return handle.readline().rstrip("\r\n")


def read_chunk_lines(chunk: CsvChunk) -> Iterator[str]:
    """Yield the data lines that begin inside a chunk.

    A line belongs to the chunk holding its first byte, so adjacent chunks
    never lose or repeat a line.

    Args:
        chunk: The byte range to read.

    Yields:
        Each non-empty line, without its line ending.
    """
    with open(chunk.path, "rb", buffering=_READ_BUFFER_BYTES) as handle:
        # Reading from the byte before the range finds the first line that starts inside it.
        handle.seek(max(chunk.start - 1, 0))
        handle.readline()
        while handle.tell() < chunk.end:
            raw = handle.readline()
            if not raw:
                return
            line = raw.decode("utf-8").rstrip("\r\n")
            if line:
                yield line
