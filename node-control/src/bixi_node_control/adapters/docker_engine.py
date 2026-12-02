"""Containers acted on through the Docker Engine API on the local socket."""

import json
import struct
from collections.abc import Callable
from http.client import HTTPConnection
from typing import Any
from urllib.parse import quote

from bixi_node_control.adapters.unix_http_connection import UnixHttpConnection
from bixi_node_control.domain.container_state import ContainerState


class DockerEngine:
    """Reads, starts, stops and kills containers by name, with no Docker CLI installed."""

    def __init__(
        self,
        socket_path: str = "/var/run/docker.sock",
        timeout_seconds: float = 90.0,
        connect: Callable[[float], HTTPConnection] | None = None,
    ) -> None:
        """Remember how to reach Docker.

        Args:
            socket_path: Path of Docker's socket.
            timeout_seconds: Time allowed for one request, longer than a graceful stop.
            connect: Opens a connection with a timeout, replaced in tests.
        """
        self._timeout = timeout_seconds
        self._connect = connect or (lambda timeout: UnixHttpConnection(socket_path, timeout))

    def state(self, name: str) -> ContainerState:
        """Read a container's state.

        Args:
            name: The container's name.

        Returns:
            Its state, which says it is missing if Docker does not know it.

        Raises:
            OSError: If Docker cannot be reached.
            RuntimeError: If Docker refuses the request.
        """
        status, body = self._request("GET", f"/containers/{quote(name)}/json")
        if status == 404:
            return ContainerState.missing(name)
        self._check(status, body, name)
        state = json.loads(body).get("State", {})
        return ContainerState(
            name=name,
            exists=True,
            running=bool(state.get("Running")),
            status=str(state.get("Status", "unknown")),
            exit_code=state.get("ExitCode"),
            started_at=state.get("StartedAt"),
            finished_at=state.get("FinishedAt"),
        )

    def start(self, name: str) -> None:
        """Start a container, doing nothing if it runs already.

        Args:
            name: The container's name.
        """
        self._act("POST", f"/containers/{quote(name)}/start", name)

    def stop(self, name: str, timeout_seconds: int) -> None:
        """Stop a container gracefully, doing nothing if it is stopped already.

        Args:
            name: The container's name.
            timeout_seconds: Time allowed before Docker kills it.
        """
        self._act("POST", f"/containers/{quote(name)}/stop?t={int(timeout_seconds)}", name)

    def exec(self, name: str, command: list[str], timeout_seconds: int) -> tuple[int, str]:
        """Run a command inside a running container and wait for it.

        Args:
            name: The container's name.
            command: The command and its arguments.
            timeout_seconds: Time allowed.

        Returns:
            The exit code and the last 1,000 characters of its output.

        Raises:
            RuntimeError: If Docker refuses the request.
        """
        spec = {"Cmd": command, "AttachStdout": True, "AttachStderr": True}
        status, body = self._request("POST", f"/containers/{quote(name)}/exec", spec)
        self._check(status, body, name)
        exec_id = json.loads(body)["Id"]
        status, body = self._request(
            "POST", f"/exec/{exec_id}/start", {"Detach": False, "Tty": False}, timeout_seconds
        )
        self._check(status, body, name)
        output = _demultiplex(body)
        status, body = self._request("GET", f"/exec/{exec_id}/json")
        self._check(status, body, name)
        code = json.loads(body).get("ExitCode")
        return (-1 if code is None else int(code)), output[-1000:]

    def kill(self, name: str) -> None:
        """Kill a running container at once, as a crash would.

        Args:
            name: The container's name.
        """
        self._act("POST", f"/containers/{quote(name)}/kill", name)

    def _act(self, method: str, path: str, name: str) -> None:
        """Send an action, accepting "done" and "nothing to do".

        Args:
            method: The HTTP method.
            path: The API path.
            name: The container, for error messages.
        """
        status, body = self._request(method, path)
        # 304 means already started or already stopped.
        if status != 304:
            self._check(status, body, name)

    def _request(
        self,
        method: str,
        path: str,
        body: dict[str, Any] | None = None,
        timeout_seconds: float | None = None,
    ) -> tuple[int, bytes]:
        """Send one request.

        Args:
            method: The HTTP method.
            path: The API path.
            body: A JSON body, or None.
            timeout_seconds: Time allowed, or None for the default.

        Returns:
            The status and the body.
        """
        connection = self._connect(timeout_seconds or self._timeout)
        payload = b"" if body is None else json.dumps(body).encode()
        headers = {"Content-Length": str(len(payload))}
        if body is not None:
            headers["Content-Type"] = "application/json"
        try:
            connection.request(method, path, body=payload, headers=headers)
            response = connection.getresponse()
            return response.status, response.read()
        finally:
            connection.close()

    @staticmethod
    def _check(status: int, body: bytes, name: str) -> None:
        """Raise if Docker refused a request.

        Args:
            status: The HTTP status.
            body: The response body.
            name: The container, for the message.

        Raises:
            RuntimeError: If the status is not a success.
        """
        if status >= 400:
            message: Any = body.decode(errors="replace")
            try:
                message = json.loads(body).get("message", message)
            except ValueError:
                pass
            raise RuntimeError(f"Docker refused {name}: {message}")


def _demultiplex(stream: bytes) -> str:
    """Join the stdout and stderr frames of an exec without a terminal.

    Args:
        stream: Docker's multiplexed stream: frames of an 8-byte header and a payload.

    Returns:
        The output as text.
    """
    parts = []
    offset = 0
    while offset + 8 <= len(stream):
        (size,) = struct.unpack(">I", stream[offset + 4 : offset + 8])
        parts.append(stream[offset + 8 : offset + 8 + size])
        offset += 8 + size
    if offset < len(stream):
        parts.append(stream[offset:])
    return b"".join(parts).decode(errors="replace")
