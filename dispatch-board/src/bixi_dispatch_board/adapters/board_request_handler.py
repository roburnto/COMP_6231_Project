"""Answers requests for the board and Cluster View pages and their data."""

import json
import logging
import re
from datetime import date
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler
from typing import Any
from urllib.parse import parse_qs, unquote, urlsplit

logger = logging.getLogger(__name__)

# One byte range, the only kind the map library asks for.
RANGE = re.compile(r"bytes=(?P<start>\d+)-(?P<end>\d*)")

# A quiet stream sends a comment this often.
STREAM_PING_SECONDS = 15


class BoardRequestHandler(BaseHTTPRequestHandler):
    """Serves the board, the Cluster View, the Agent View and the demo console.

    The pages are at "/", "/cluster", "/agents" and "/demo". "/api/board", "/api/cluster"
    and "/api/agents" give each page's latest snapshot, "/api/ray" the Ray cluster's nodes,
    and "/api/cluster/replicas" the replicas of the station-day named by its "station_id" and
    "day" query parameters. "/assets/<name>" serves the stylesheet, script and fonts the pages
    load, which ship in the image, so the pages work with no internet. "/api/events" streams
    each new snapshot to a page as Server-Sent Events, named by topic, as soon as it exists.
    """

    def do_GET(self) -> None:  # noqa: N802
        """Answer a GET request."""
        url = urlsplit(self.path)
        if url.path == "/":
            self._send(HTTPStatus.OK, "text/html; charset=utf-8", self.server.page)
        elif url.path == "/cluster":
            self._send(HTTPStatus.OK, "text/html; charset=utf-8", self.server.cluster_page)
        elif url.path == "/agents":
            self._send(HTTPStatus.OK, "text/html; charset=utf-8", self.server.agents_page)
        elif url.path == "/demo":
            self._send(HTTPStatus.OK, "text/html; charset=utf-8", self.server.demo_page)
        elif url.path == "/api/board":
            self._send_snapshot(self.server.refresher.snapshot())
        elif url.path == "/api/cluster":
            self._send_snapshot(self.server.cluster_refresher.snapshot())
        elif url.path == "/api/agents":
            self._send_snapshot(self.server.agent_refresher.snapshot())
        elif url.path == "/api/ray":
            self._send_snapshot(self.server.ray_refresher.snapshot())
        elif url.path == "/api/stations":
            self._send_json(HTTPStatus.OK, self.server.refresher.stations())
        elif url.path == "/api/cluster/replicas":
            self._send_replicas(parse_qs(url.query))
        elif url.path == "/api/events":
            self._stream(parse_qs(url.query))
        elif url.path.startswith("/assets/"):
            self._send_asset(unquote(url.path.removeprefix("/assets/")))
        elif url.path == "/basemap.pmtiles":
            self._send_basemap()
        else:
            self._send(HTTPStatus.NOT_FOUND, "text/plain; charset=utf-8", b"Not found\n")

    def log_message(self, format: str, *args: object) -> None:
        """Silence the default per-request access log, since the pages poll every few seconds.

        Args:
            format: The message format.
            *args: Values for the format.
        """

    def _send_snapshot(self, snapshot: Any) -> None:
        """Send a refresher's latest snapshot, or 503 before its first refresh.

        Args:
            snapshot: The snapshot, with a to_dict method, or None.
        """
        if snapshot is None:
            self._send_json(
                HTTPStatus.SERVICE_UNAVAILABLE, {"error": "The first refresh has not finished yet."}
            )
        else:
            self._send_json(HTTPStatus.OK, snapshot.to_dict())

    def _snapshots(self) -> dict[str, Any]:
        """Find each topic's refresher.

        Returns:
            Per topic, a function giving its latest snapshot.
        """
        return {
            "board": self.server.refresher.snapshot,
            "cluster": self.server.cluster_refresher.snapshot,
            "agents": self.server.agent_refresher.snapshot,
            "ray": self.server.ray_refresher.snapshot,
        }

    def _stream(self, query: dict[str, list[str]]) -> None:
        """Stream new snapshots until the page goes away.

        Args:
            query: The parsed query string. "topics" lists the topics wanted, comma-separated,
                and all are sent without it.
        """
        sources = self._snapshots()
        wanted = query.get("topics", [",".join(sources)])[0].split(",")
        topics = [topic for topic in wanted if topic in sources]
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        hub = self.server.hub
        seen = {topic: version for topic, version in hub.versions().items() if topic in topics}
        try:
            # Everything known so far goes first, so the page fills in at once.
            for topic in topics:
                self._send_event(topic, sources[topic]())
            while True:
                changed = hub.wait(seen, STREAM_PING_SECONDS)
                fresh = {topic: v for topic, v in changed.items() if topic in topics}
                for topic, version in fresh.items():
                    seen[topic] = version
                    self._send_event(topic, sources[topic]())
                if not fresh:
                    # A comment keeps proxies from closing a quiet stream, and finds a closed one.
                    self.wfile.write(b": ping\n\n")
                    self.wfile.flush()
        # The page closed or reloaded, which ends this stream normally.
        except (BrokenPipeError, ConnectionResetError, TimeoutError):
            return

    def _send_event(self, topic: str, snapshot: Any) -> None:
        """Write one snapshot as an event, or nothing before its first refresh.

        Args:
            topic: The event name.
            snapshot: The snapshot, with a to_dict method, or None.
        """
        if snapshot is None:
            return
        data = json.dumps(snapshot.to_dict())
        self.wfile.write(f"event: {topic}\ndata: {data}\n\n".encode())
        self.wfile.flush()

    def _send_asset(self, name: str) -> None:
        """Send one asset, which may be cached, since it changes only with the image.

        Args:
            name: The asset's file name.
        """
        asset = self.server.assets.get(name)
        if asset is None:
            self._send(HTTPStatus.NOT_FOUND, "text/plain; charset=utf-8", b"Not found\n")
            return
        media_type, body = asset
        self._send(HTTPStatus.OK, media_type, body, cache="max-age=3600")

    def _send_basemap(self) -> None:
        """Send the street map, or the byte range of it that the map library asks for.

        The map is one PMTiles file, which the page reads in byte ranges, so it is served from
        disk rather than held in memory.
        """
        path = self.server.basemap
        if path is None or not path.is_file():
            self._send(HTTPStatus.NOT_FOUND, "text/plain; charset=utf-8", b"No street map\n")
            return
        size = path.stat().st_size
        match = RANGE.fullmatch(self.headers.get("Range", "").strip())
        if not match:
            start, end, status = 0, size - 1, HTTPStatus.OK
        else:
            start = int(match["start"])
            end = min(int(match["end"]), size - 1) if match["end"] else size - 1
            status = HTTPStatus.PARTIAL_CONTENT
            if start > end:
                self.send_response(HTTPStatus.REQUESTED_RANGE_NOT_SATISFIABLE)
                self.send_header("Content-Range", f"bytes */{size}")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
        with path.open("rb") as file:
            file.seek(start)
            body = file.read(end - start + 1)
        self.send_response(status)
        self.send_header("Content-Type", "application/octet-stream")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Accept-Ranges", "bytes")
        if status == HTTPStatus.PARTIAL_CONTENT:
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        self.send_header("Cache-Control", "max-age=3600")
        self.end_headers()
        self.wfile.write(body)

    def _send_replicas(self, query: dict[str, list[str]]) -> None:
        """Send the replicas of one station-day.

        Args:
            query: The parsed query string.
        """
        station_id = query.get("station_id", [""])[0].strip()
        try:
            day = date.fromisoformat(query.get("day", [""])[0])
        except ValueError:
            day = None
        if not station_id or day is None:
            self._send_json(
                HTTPStatus.BAD_REQUEST, {"error": "Give station_id and day as YYYY-MM-DD."}
            )
            return
        try:
            replicas = self.server.cluster_source.replicas(station_id, day)
        # The ring may not be known yet, and the page must show why rather than drop.
        except Exception as error:
            logger.warning("Replica lookup failed: %s", error)
            self._send_json(HTTPStatus.SERVICE_UNAVAILABLE, {"error": str(error)})
            return
        self._send_json(HTTPStatus.OK, replicas.to_dict())

    def _send_json(self, status: HTTPStatus, value: Any) -> None:
        """Send a JSON response.

        Args:
            status: The HTTP status.
            value: JSON-compatible content.
        """
        self._send(status, "application/json", json.dumps(value).encode())

    def _send(
        self, status: HTTPStatus, content_type: str, body: bytes, cache: str = "no-store"
    ) -> None:
        """Write a complete response.

        Args:
            status: The HTTP status.
            content_type: The body's media type.
            body: The response body.
            cache: The Cache-Control value.
        """
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", cache)
        self.end_headers()
        self.wfile.write(body)
