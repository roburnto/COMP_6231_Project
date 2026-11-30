"""Advertising this node's local model in the node registry while it is ready."""

import logging
import threading
from collections.abc import Callable

from bixi_common.ports.node_registry import NodeRegistry

from bixi_dispatch_agents.domain.model_offer import OLLAMA_API

logger = logging.getLogger(__name__)

MODEL_ROLE = "local-llm"
MODEL_CAPABILITY = "llm_url"
API_CAPABILITY = "llm_api"
NAME_CAPABILITY = "llm_model"


class ModelAnnouncer:
    """Announces the local model's URL and name, but only while it has the model pulled.

    A node without a model, or whose model stops, drops out of the registry when the
    announcement's TTL runs out, so agents on any node find only models that answer.
    """

    def __init__(
        self,
        registry: NodeRegistry,
        node_id: str,
        url: str,
        model: str,
        ready: Callable[[], bool],
        interval_seconds: float,
        ttl_seconds: int,
    ) -> None:
        """Initialize the announcer.

        Args:
            registry: The node registry.
            node_id: This node.
            url: Where this node's model is reached from other nodes.
            model: Name of the model it serves.
            ready: Whether the model answers and is pulled.
            interval_seconds: Time between checks.
            ttl_seconds: Lifetime of each announcement.
        """
        self._registry = registry
        self._node_id = node_id
        self._url = url
        self._model = model
        self._ready = ready
        self._interval = interval_seconds
        self._ttl = ttl_seconds
        self._announced = False

    def step(self) -> bool:
        """Check the model once and announce it if it is ready.

        Returns:
            Whether it was announced.
        """
        ready = self._ready()
        if ready:
            self._registry.announce(
                self._node_id,
                MODEL_ROLE,
                {
                    MODEL_CAPABILITY: self._url,
                    API_CAPABILITY: OLLAMA_API,
                    NAME_CAPABILITY: self._model,
                },
                self._ttl,
            )
        if ready != self._announced:
            logger.info("Local model at %s is %s", self._url, "ready" if ready else "not ready")
            self._announced = ready
        return ready

    def start(self, stop: threading.Event) -> threading.Thread:
        """Check and announce in a background thread until stopped.

        Args:
            stop: Set to end the thread.

        Returns:
            The started thread.
        """

        def loop() -> None:
            """Announce each interval."""
            while not stop.is_set():
                try:
                    self.step()
                # A failed check is retried next interval, never fatal to the agent.
                except Exception:
                    logger.exception("Could not announce the local model")
                stop.wait(self._interval)

        thread = threading.Thread(target=loop, name="model-announcer", daemon=True)
        thread.start()
        return thread
