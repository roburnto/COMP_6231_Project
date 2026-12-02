"""An HTTP connection over a Unix socket, for the Docker Engine API."""

import http.client
import socket


class UnixHttpConnection(http.client.HTTPConnection):
    """Sends HTTP requests to a Unix socket instead of a TCP address."""

    def __init__(self, socket_path: str, timeout: float) -> None:
        """Remember the socket.

        Args:
            socket_path: Path of the Unix socket, such as /var/run/docker.sock.
            timeout: Seconds allowed for connecting and for each read.
        """
        super().__init__("localhost", timeout=timeout)
        self._socket_path = socket_path

    def connect(self) -> None:
        """Open the Unix socket."""
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        sock.settimeout(self.timeout)
        sock.connect(self._socket_path)
        self.sock = sock
