"""Tests for serving the street map in the byte ranges the map library asks for."""

import http.client
import threading
from collections.abc import Iterator
from pathlib import Path

import pytest

from bixi_dispatch_board.adapters.board_http_server import BoardHttpServer
from bixi_dispatch_board.adapters.static_assets import StaticAssets
from bixi_dispatch_board.services.snapshot_hub import SnapshotHub

CONTENT = bytes(range(256)) * 4


def _serve(basemap: Path | None) -> BoardHttpServer:
    """Start a board server with only a street map.

    Args:
        basemap: The map file, or None.

    Returns:
        The running server.
    """
    server = BoardHttpServer(
        ("127.0.0.1", 0), None, b"", None, None, b"", None, b"", None, b"",
        StaticAssets({}), SnapshotHub(), basemap,
    )  # fmt: skip
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


@pytest.fixture
def board(tmp_path: Path) -> Iterator[http.client.HTTPConnection]:
    """Serve a 1 KiB map file.

    Yields:
        A connection to the server.
    """
    path = tmp_path / "montreal.pmtiles"
    path.write_bytes(CONTENT)
    server = _serve(path)
    yield http.client.HTTPConnection(*server.server_address, timeout=5)
    server.shutdown()
    server.server_close()


def _get(
    connection: http.client.HTTPConnection, headers: dict[str, str]
) -> tuple[int, dict, bytes]:
    """Fetch the map.

    Args:
        connection: The connection.
        headers: Request headers.

    Returns:
        The status, headers and body.
    """
    connection.request("GET", "/basemap.pmtiles", headers=headers)
    response = connection.getresponse()
    return response.status, dict(response.getheaders()), response.read()


def test_a_range_request_gets_only_those_bytes(board: http.client.HTTPConnection) -> None:
    """The map library reads the file in pieces, each answered with 206 and its range."""
    status, headers, body = _get(board, {"Range": "bytes=10-19"})
    assert status == 206 and body == CONTENT[10:20]
    assert headers["Content-Range"] == "bytes 10-19/1024"

    status, headers, body = _get(board, {"Range": "bytes=1000-"})
    assert status == 206 and body == CONTENT[1000:]

    status, headers, body = _get(board, {})
    assert status == 200 and body == CONTENT and headers["Accept-Ranges"] == "bytes"

    status, headers, _ = _get(board, {"Range": "bytes=2000-2010"})
    assert status == 416 and headers["Content-Range"] == "bytes */1024"


def test_no_map_file_answers_404(tmp_path: Path) -> None:
    """A board built without the street map says so, and the page shows stations only."""
    for basemap in (None, tmp_path / "missing.pmtiles"):
        server = _serve(basemap)
        connection = http.client.HTTPConnection(*server.server_address, timeout=5)
        connection.request("GET", "/basemap.pmtiles")
        assert connection.getresponse().status == 404
        server.shutdown()
        server.server_close()
