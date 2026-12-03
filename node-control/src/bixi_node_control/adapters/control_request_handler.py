"""Answers the demo console's requests to one node."""

import json
import logging
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler
from typing import Any
from urllib.parse import urlsplit

logger = logging.getLogger(__name__)


class ControlRequestHandler(BaseHTTPRequestHandler):
    """Serves "/status" and runs "POST /actions/<name>" for anyone who can reach the port.

    The console is served by a board on another node, so every answer allows any origin. There
    is no token: the tailnet policy, which lets only the owner's devices reach this port, is the
    only guard, so the port must never be published on a LAN or public address.
    """

    def do_OPTIONS(self) -> None:  # noqa: N802
        """Answer a browser's preflight request."""
        self._send(HTTPStatus.NO_CONTENT, b"", "text/plain")

    def do_GET(self) -> None:  # noqa: N802
        """Answer a GET request."""
        if urlsplit(self.path).path == "/status":
            self._send_json(HTTPStatus.OK, self.server.controller.status())
        else:
            self._send_json(HTTPStatus.NOT_FOUND, {"error": "Not found"})

    def do_POST(self) -> None:  # noqa: N802
        """Run an action."""
        path = urlsplit(self.path).path
        if not path.startswith("/actions/"):
            self._send_json(HTTPStatus.NOT_FOUND, {"error": "Not found"})
            return
        body = self._body()
        force = bool(body.get("force"))
        confirm = str(body.get("confirm") or "")
        result = self.server.controller.run(path.removeprefix("/actions/"), force, confirm)
        status = HTTPStatus.OK if result.ok else HTTPStatus.CONFLICT
        self._send_json(status, result.to_dict())

    def log_message(self, format: str, *args: object) -> None:
        """Silence the default access log, since the console polls every few seconds.

        Args:
            format: The message format.
            *args: Values for the format.
        """

    def _body(self) -> dict[str, Any]:
        """Read a small JSON body.

        Returns:
            The body, or an empty dict if there is none or it is not a JSON object.
        """
        length = min(int(self.headers.get("Content-Length") or 0), 4096)
        try:
            value = json.loads(self.rfile.read(length) or b"{}")
        except ValueError:
            return {}
        return value if isinstance(value, dict) else {}

    def _send_json(self, status: HTTPStatus, value: Any) -> None:
        """Send a JSON response.

        Args:
            status: The HTTP status.
            value: JSON-compatible content.
        """
        self._send(status, json.dumps(value).encode(), "application/json")

    def _send(self, status: HTTPStatus, body: bytes, content_type: str) -> None:
        """Write a complete response, allowing the console's origin.

        Args:
            status: The HTTP status.
            body: The response body.
            content_type: The body's media type.
        """
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.send_header("Access-Control-Max-Age", "600")
        self.end_headers()
        self.wfile.write(body)
