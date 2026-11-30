"""Running a service as a pluggable role of a node."""

import logging
import threading
from collections.abc import Callable, Mapping

from bixi_common.ports.node_registry import NodeRegistry
from bixi_common.services.role_lease import RoleLease

logger = logging.getLogger(__name__)


class RoleRunner:
    """Announces a role on its node and, for a single-holder role, keeps its lease.

    Every service runs the same way: it starts a runner and does its work while ``active`` is
    set. A shared role, such as the board, is active as long as it runs. A single-holder role,
    such as the collector, is active only while this process holds the role's lease, so the
    same container can run on every node and exactly one of them works.
    """

    def __init__(
        self,
        role: str,
        node_id: str,
        registry: NodeRegistry,
        interval_seconds: float,
        ttl_seconds: int,
        lease: RoleLease | None = None,
        capabilities: Mapping[str, str] | Callable[[], Mapping[str, str]] | None = None,
        active: threading.Event | None = None,
    ) -> None:
        """Initialize the runner, not yet active.

        Args:
            role: Name of the role.
            node_id: ID of the node the process runs on.
            registry: Where the role is announced.
            interval_seconds: Time between two announcements.
            ttl_seconds: Lifetime of an announcement, longer than the interval.
            lease: The role's lease for a single-holder role, or None for a shared role.
            capabilities: What the role offers others, such as a URL, or a function giving
                them afresh at each announcement, for values that change.
            active: An event to set while the role is active, shared with the workers that
                wait on it, or None to create one.
        """
        self._role = role
        self._node_id = node_id
        self._registry = registry
        self._interval = interval_seconds
        self._ttl = ttl_seconds
        self._lease = lease
        self._capabilities = capabilities if callable(capabilities) else dict(capabilities or {})
        self.active = active or threading.Event()
        self._thread: threading.Thread | None = None

    def step(self) -> bool:
        """Announce the role, then renew or claim its lease if it has one.

        Returns:
            Whether the role is active after the step.
        """
        capabilities = self._capabilities() if callable(self._capabilities) else self._capabilities
        self._registry.announce(self._node_id, self._role, capabilities, self._ttl)
        active = True if self._lease is None else self._lease.cycle()
        if active and not self.active.is_set():
            logger.info("Role %s active on %s", self._role, self._node_id)
            self.active.set()
        elif not active and self.active.is_set():
            logger.info("Role %s on standby on %s", self._role, self._node_id)
            self.active.clear()
        return active

    def start(self, stop: threading.Event) -> None:
        """Step in a background thread until asked to stop, then release the lease.

        Args:
            stop: Set to end the loop.
        """
        self._thread = threading.Thread(target=self._loop, args=(stop,), daemon=True)
        self._thread.start()

    def join(self, timeout: float | None = None) -> None:
        """Wait for the background thread to finish.

        Args:
            timeout: Longest wait in seconds, or None to wait until it ends.
        """
        if self._thread is not None:
            self._thread.join(timeout)

    def _loop(self, stop: threading.Event) -> None:
        """Step every interval until stopped.

        Args:
            stop: Set to end the loop.
        """
        while not stop.is_set():
            try:
                self.step()
            # The role must keep announcing itself, so an unexpected fault is logged and retried.
            except Exception:
                logger.exception("Role %s step failed", self._role)
            stop.wait(self._interval)
        self.active.clear()
        if self._lease is not None:
            self._lease.release()
