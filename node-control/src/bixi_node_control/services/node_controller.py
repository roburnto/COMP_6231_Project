"""The fixed actions one node offers the demo console, with their guards."""

import threading
import time
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from bixi_node_control.domain.action import JOIN, KILL, LEAVE, START, STOP, Action
from bixi_node_control.domain.action_result import ActionResult
from bixi_node_control.ports.audit_log import AuditLog
from bixi_node_control.ports.container_engine import ContainerEngine
from bixi_node_control.ports.ring_changes import RingChanges
from bixi_node_control.ports.ring_view import RingView

# The ring guard keeps at least 2 Cassandra nodes up. QUORUM needs 2 of a key's 3 replicas,
# so a second node down already fails QUORUM for some keys, which the demo shows. Below 2 nodes
# up almost every key fails, so going further needs the force switch.
MIN_NODES_UP = 2
# Decommissioning streams this node's data to the others, which must still hold 3 replicas.
MIN_NODES_AFTER_LEAVE = 3
STOP_TIMEOUT_SECONDS = 60
DECOMMISSION_TIMEOUT_SECONDS = 1800
# Emptied after a decommission, so the next start bootstraps afresh instead of being refused.
CASSANDRA_STATE = (
    "/var/lib/cassandra/data /var/lib/cassandra/commitlog "
    "/var/lib/cassandra/saved_caches /var/lib/cassandra/hints"
)
PIPELINE = "comp6231-bixi-trip-data-pipeline"
TRAINING = "comp6231-bixi-demand-forecasting"


def actions_for(node_number: str, allow_leave: bool = False) -> tuple[Action, ...]:
    """List the actions a node offers, on its own containers only.

    Args:
        node_number: The node's number, as in its container names.
        allow_leave: Whether the node may join and leave the ring, for the live scaling step.

    Returns:
        The actions, in the order the console shows them.
    """
    cassandra = f"comp6231-bixi-cassandra-{node_number}"
    worker = f"comp6231-bixi-ray-worker-{node_number}"
    agent = f"comp6231-bixi-dispatch-agent-{node_number}"
    scaling = (
        Action("node-join", "Join the cluster", cassandra, JOIN, companion=agent),
        Action(
            "node-leave",
            "Leave the cluster",
            cassandra,
            LEAVE,
            stops_cassandra=True,
            confirm=f"node-{node_number}",
            companion=agent,
        ),
    )
    return (
        Action("cassandra-stop", "Stop Cassandra", cassandra, STOP, stops_cassandra=True),
        Action("cassandra-start", "Start Cassandra", cassandra, START),
        Action("agent-kill", "Kill agent", agent, KILL),
        Action("agent-start", "Start agent", agent, START),
        Action("ray-worker-stop", "Stop Ray worker", worker, STOP),
        Action("ray-worker-start", "Start Ray worker", worker, START),
        Action("pipeline-run", "Load trip data", PIPELINE, START, job=True),
        Action("training-run", "Train forecasts", TRAINING, START, job=True),
    ) + (scaling if allow_leave else ())


class NodeController:
    """Runs one allow-listed action at a time and records each request.

    It never offers more than actions_for gives, so it cannot touch another node's containers,
    the collector, the Ray head or any volume.
    """

    def __init__(
        self,
        node_id: str,
        actions: tuple[Action, ...],
        engine: ContainerEngine,
        ring: RingView,
        audit: AuditLog,
        protected: bool,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        changes: RingChanges | None = None,
    ) -> None:
        """Initialize the controller.

        Args:
            node_id: This node's ID, such as "node-2".
            actions: The actions offered.
            engine: Acts on the containers.
            ring: Counts the Cassandra nodes up.
            audit: Records every request.
            protected: Whether this node runs the Ray head and seed, so its Cassandra and
                worker are never stopped from the console.
            clock: Current UTC time.
            changes: Finds a node joining or leaving, checked before Cassandra is stopped,
                or None to skip the check.
        """
        self._node_id = node_id
        self._actions = {action.name: action for action in actions}
        self._engine = engine
        self._ring = ring
        self._audit = audit
        self._protected = protected
        self._clock = clock
        self._changes = changes
        self._lock = threading.Lock()

    def status(self) -> dict[str, Any]:
        """Describe the node, its containers and the actions it offers.

        Returns:
            The node ID, whether it is protected, each container's state, and the actions.
        """
        containers: dict[str, Any] = {}
        error = None
        for name in dict.fromkeys(action.container for action in self._actions.values()):
            try:
                containers[name] = self._engine.state(name).to_dict()
            # Docker may be unreachable, and the page must say so rather than fail.
            except (OSError, RuntimeError) as failure:
                error = f"Docker: {failure}"
                break
        up, total = self._ring.counts()
        return {
            "node_id": self._node_id,
            "protected": self._protected,
            "ring": {"up": up, "total": total},
            "containers": containers,
            "actions": [
                {**action.to_dict(), "refused": self._refusal(action, force=False)}
                for action in self._actions.values()
            ],
            "error": error,
        }

    def run(self, name: str, force: bool = False, confirm: str = "") -> ActionResult:
        """Run one action unless a guard refuses it.

        Args:
            name: The action's name.
            force: Whether to stop Cassandra even below two nodes up, to show QUORUM failing.
            confirm: The text the person typed, for actions that ask for one.

        Returns:
            What happened. It is also written to the audit log.
        """
        began = time.monotonic()
        at = self._clock()
        action = self._actions.get(name)
        if action is None:
            result = ActionResult(at, self._node_id, name, False, "No such action on this node")
        # One action at a time, so two clicks cannot race each other's guards.
        elif not self._lock.acquire(blocking=False):
            result = ActionResult(at, self._node_id, name, False, "Another action is running")
        else:
            try:
                if action.confirm is not None and confirm.strip() != action.confirm:
                    message = f"Type {action.confirm} to confirm"
                    result = ActionResult(at, self._node_id, name, False, message)
                else:
                    result = self._run(action, force, at)
            finally:
                self._lock.release()
        result = ActionResult(
            result.at,
            result.node_id,
            result.action,
            result.ok,
            result.message,
            result.forced,
            time.monotonic() - began,
        )
        self._audit.record(result)
        return result

    def _run(self, action: Action, force: bool, at: datetime) -> ActionResult:
        """Check the guards, then act.

        Args:
            action: The action.
            force: Whether the ring guard is overridden.
            at: When the request arrived.

        Returns:
            What happened.
        """
        refusal = self._refusal(action, force)
        if refusal is not None:
            return ActionResult(at, self._node_id, action.name, False, refusal, force)
        # Stopping a node while another streams can fail the join or leave, whatever the force.
        # Checked only here, since nodetool takes seconds and status is polled often.
        if (
            action.stops_cassandra
            and self._changes is not None
            and self._changes.changing(action.container)
        ):
            message = "A node is joining or leaving the ring. Wait until it finishes"
            return ActionResult(at, self._node_id, action.name, False, message, force)
        try:
            if action.operation == LEAVE:
                return self._leave(action, at)
            if action.operation == JOIN:
                return self._join(action, at)
            if action.operation == STOP:
                self._engine.stop(action.container, STOP_TIMEOUT_SECONDS)
            elif action.operation == KILL:
                self._engine.kill(action.container)
            else:
                self._engine.start(action.container)
        except (OSError, RuntimeError) as failure:
            return ActionResult(at, self._node_id, action.name, False, str(failure), force)
        verb = {STOP: "Stopped", KILL: "Killed", START: "Started"}[action.operation]
        return ActionResult(
            at, self._node_id, action.name, True, f"{verb} {action.container}", force
        )

    def _leave(self, action: Action, at: datetime) -> ActionResult:
        """Decommission Cassandra, empty its state and stop it.

        Args:
            action: The leave action.
            at: When the request arrived.

        Returns:
            What happened.
        """
        code, output = self._engine.exec(
            action.container, ["nodetool", "decommission"], DECOMMISSION_TIMEOUT_SECONDS
        )
        if code != 0:
            message = f"nodetool decommission failed ({code}): {output.strip()[-300:]}"
            return ActionResult(at, self._node_id, action.name, False, message)
        code, output = self._engine.exec(
            action.container, ["sh", "-c", f"rm -rf {CASSANDRA_STATE}"], STOP_TIMEOUT_SECONDS
        )
        if code != 0:
            message = f"Decommissioned, but emptying its state failed ({code}): {output.strip()}"
            return ActionResult(at, self._node_id, action.name, False, message)
        self._engine.stop(action.container, STOP_TIMEOUT_SECONDS)
        message = f"Decommissioned and stopped {action.container}"
        message += self._follow(action.companion, running=False)
        return ActionResult(at, self._node_id, action.name, True, message + ". Join to return")

    def _join(self, action: Action, at: datetime) -> ActionResult:
        """Start Cassandra, which bootstraps into the ring, then its companion.

        Args:
            action: The join action.
            at: When the request arrived.

        Returns:
            What happened.
        """
        self._engine.start(action.container)
        message = f"Started {action.container}"
        message += self._follow(action.companion, running=True)
        return ActionResult(
            at, self._node_id, action.name, True, message + ". It joins in about 2 minutes"
        )

    def _follow(self, companion: str | None, running: bool) -> str:
        """Start or stop a companion container, if it exists and isn't already so.

        A failure here never fails the join or leave, which has already happened.

        Args:
            companion: The container, or None.
            running: Whether it should end up running.

        Returns:
            Text to add to the action's message, empty if nothing was done.
        """
        if companion is None:
            return ""
        verb = "starting" if running else "stopping"
        try:
            state = self._engine.state(companion)
            if not state.exists or state.running == running:
                return ""
            if running:
                self._engine.start(companion)
            else:
                self._engine.stop(companion, STOP_TIMEOUT_SECONDS)
        except (OSError, RuntimeError) as failure:
            return f", but {verb} {companion} failed: {failure}"
        return f" and {companion}"

    def _refusal(self, action: Action, force: bool) -> str | None:
        """Find the reason an action may not run now.

        Args:
            action: The action.
            force: Whether the ring guard is overridden.

        Returns:
            The reason, or None if it may run.
        """
        protects = action.stops_cassandra or action.name == "ray-worker-stop"
        if self._protected and protects:
            return "This node runs the Ray head and seed, so the console never stops it"
        try:
            state = self._engine.state(action.container)
        except (OSError, RuntimeError) as failure:
            return f"Docker: {failure}"
        if not state.exists:
            if action.job:
                return (
                    f"{action.container} is not created on this machine. "
                    "Create it once with: docker compose --profile jobs create"
                )
            return f"{action.container} does not exist on this machine"
        if action.operation in (STOP, KILL, LEAVE) and not state.running:
            return f"{action.container} is not running"
        if action.operation in (START, JOIN) and state.running:
            return f"{action.container} is already running"
        if action.job:
            for other in (PIPELINE, TRAINING):
                try:
                    if self._engine.state(other).running:
                        return f"{other} is running, and only one job runs at a time"
                except (OSError, RuntimeError) as failure:
                    return f"Docker: {failure}"
        if action.operation == LEAVE:
            up, total = self._ring.counts()
            if up < total:
                return f"Only {up} of {total} nodes are up, and a decommission needs them all"
            if total - 1 < MIN_NODES_AFTER_LEAVE:
                return f"Leaving would leave {total - 1} nodes, fewer than 3 replicas need"
            return None
        if action.stops_cassandra and not force:
            up, _total = self._ring.counts()
            if up - 1 < MIN_NODES_UP:
                return (
                    f"Only {up} Cassandra nodes are up, and the console keeps {MIN_NODES_UP} up "
                    "so QUORUM still works for some keys. Switch on 'Allow fewer than 2 nodes up' "
                    "to stop it anyway"
                )
        return None
