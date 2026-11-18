"""Answers requests for the board page and its data."""

import json
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler


class BoardRequestHandler(BaseHTTPRequestHandler):
    """Serves "/" as the page and "/api/board" as the latest snapshot in JSON."""

    def do_GET(self) -> None:  # noqa: N802
        """Answer a GET request."""
        path = self.path.split("?", 1)[0]
        if path == "/":
            self._send(HTTPStatus.OK, "text/html; charset=utf-8", self.server.page)
        elif path == "/api/board":
            snapshot = self.server.refresher.snapshot()
            if snapshot is None:
                body = json.dumps({"error": "The first refresh has not finished yet."})
                self._send(HTTPStatus.SERVICE_UNAVAILABLE, "application/json", body.encode())
            else:
                body = json.dumps(snapshot.to_dict())
                self._send(HTTPStatus.OK, "application/json", body.encode())
        else:
            self._send(HTTPStatus.NOT_FOUND, "text/plain; charset=utf-8", b"Not found\n")

    def log_message(self, format: str, *args: object) -> None:
        """Silence the default per-request access log, since the page polls every few seconds.

        Args:
            format: The message format.
            *args: Values for the format.
        """

    def _send(self, status: HTTPStatus, content_type: str, body: bytes) -> None:
        """Write a complete response.

        Args:
            status: The HTTP status.
            content_type: The body's media type.
            body: The response body.
        """
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)
