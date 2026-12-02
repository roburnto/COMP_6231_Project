"""HTTP server that holds what the control request handler needs."""

from http.server import ThreadingHTTPServer

from bixi_node_control.adapters.control_request_handler import ControlRequestHandler
from bixi_node_control.services.node_controller import NodeController


class ControlHttpServer(ThreadingHTTPServer):
    """Serves one node's status and actions.

    Attributes:
        controller: Runs the actions.
        token: The shared token that actions need, or empty to refuse every action.
    """

    daemon_threads = True

    def __init__(self, address: tuple[str, int], controller: NodeController, token: str) -> None:
        """Bind the server.

        Args:
            address: Host and port to listen on.
            controller: Runs the actions.
            token: The shared token.
        """
        super().__init__(address, ControlRequestHandler)
        self.controller = controller
        self.token = token
