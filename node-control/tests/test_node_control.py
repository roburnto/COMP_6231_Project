"""Tests for node control: the guards, the Docker client, the HTTP service and settings."""

import json
import threading
import urllib.error
import urllib.request
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path

import pytest

from bixi_node_control.adapters.control_http_server import ControlHttpServer
from bixi_node_control.adapters.docker_engine import DockerEngine
from bixi_node_control.adapters.jsonl_audit_log import JsonlAuditLog
from bixi_node_control.adapters.nodetool_ring_changes import NodetoolRingChanges
from bixi_node_control.domain.action_result import ActionResult
from bixi_node_control.domain.container_state import ContainerState
from bixi_node_control.services.node_controller import (
    PIPELINE,
    TRAINING,
    NodeController,
    actions_for,
)
from bixi_node_control.settings import ControlSettings

NOW = datetime(2026, 12, 2, 20, tzinfo=UTC)
CASSANDRA = "comp6231-bixi-cassandra-2"
AGENT = "comp6231-bixi-dispatch-agent-2"


class FakeEngine:
    """Containers held in memory.

    Attributes:
        running: Running state of each existing container.
        calls: Each operation asked for, as (operation, name).
    """

    def __init__(self, running: dict[str, bool]) -> None:
        """Start with the given containers.

        Args:
            running: Whether each existing container runs.
        """
        self.running = dict(running)
        self.calls: list[tuple[str, str]] = []

    def state(self, name: str) -> ContainerState:
        """Read a container's state.

        Args:
            name: The container.

        Returns:
            Its state.
        """
        if name not in self.running:
            return ContainerState.missing(name)
        running = self.running[name]
        return ContainerState(name, True, running, "running" if running else "exited", 0)

    def start(self, name: str) -> None:
        """Start a container.

        Args:
            name: The container.
        """
        self.calls.append(("start", name))
        self.running[name] = True

    def stop(self, name: str, timeout_seconds: int) -> None:
        """Stop a container.

        Args:
            name: The container.
            timeout_seconds: Ignored.
        """
        self.calls.append(("stop", name))
        self.running[name] = False

    def kill(self, name: str) -> None:
        """Kill a container.

        Args:
            name: The container.
        """
        self.calls.append(("kill", name))
        self.running[name] = False

    def exec(self, name: str, command: list[str], timeout_seconds: int) -> tuple[int, str]:
        """Run a command, failing a decommission when told to.

        Args:
            name: The container.
            command: The command.
            timeout_seconds: Ignored.

        Returns:
            The exit code and output.
        """
        self.calls.append(("exec " + " ".join(command), name))
        if command == ["nodetool", "decommission"] and self.decommission_fails:
            return 1, "error: Not enough live nodes"
        if command == ["nodetool", "status"]:
            return 0, self.ring_status
        return 0, ""

    decommission_fails = False
    ring_status = ""


class FakeRing:
    """A ring with a fixed number of nodes up.

    Attributes:
        up: Nodes up.
        total: Nodes in the ring.
    """

    def __init__(self, up: int, total: int = 4) -> None:
        """Set the counts.

        Args:
            up: Nodes up.
            total: Nodes in the ring.
        """
        self.up = up
        self.total = total

    def counts(self) -> tuple[int, int]:
        """Count the nodes.

        Returns:
            The counts.
        """
        return self.up, self.total


class ListAudit:
    """Keeps every result.

    Attributes:
        results: Each result recorded.
    """

    def __init__(self) -> None:
        """Start empty."""
        self.results: list[ActionResult] = []

    def record(self, result: ActionResult) -> None:
        """Keep one result.

        Args:
            result: The result.
        """
        self.results.append(result)


class FixedChanges:
    """A ring that is or isn't changing.

    Attributes:
        value: Whether a node is joining or leaving.
        asked: The containers asked.
    """

    def __init__(self, value: bool) -> None:
        """Set the answer.

        Args:
            value: Whether a node is joining or leaving.
        """
        self.value = value
        self.asked: list[str] = []

    def changing(self, container: str) -> bool:
        """Answer.

        Args:
            container: The container asked.

        Returns:
            The fixed answer.
        """
        self.asked.append(container)
        return self.value


def _controller(
    engine: FakeEngine,
    up: int = 4,
    protected: bool = False,
    total: int = 4,
    changes: FixedChanges | None = None,
) -> tuple[NodeController, ListAudit]:
    """Build node 2's controller, which may leave the ring.

    Args:
        engine: The containers.
        up: Cassandra nodes up.
        protected: Whether the node runs the Ray head.
        total: Cassandra nodes in the ring.
        changes: Whether a node is joining or leaving, or None to skip the check.

    Returns:
        The controller and its audit log.
    """
    audit = ListAudit()
    controller = NodeController(
        "node-2",
        actions_for("2", allow_leave=True),
        engine,
        FakeRing(up, total),
        audit,
        protected,
        clock=lambda: NOW,
        changes=changes,
    )
    return controller, audit


def test_actions_only_name_this_nodes_containers_and_the_jobs() -> None:
    """No action reaches the collector, the Ray head or another node."""
    containers = {action.container for action in actions_for("2", allow_leave=True)}

    assert containers == {
        CASSANDRA,
        AGENT,
        "comp6231-bixi-ray-worker-2",
        PIPELINE,
        TRAINING,
    }


def test_stopping_cassandra_runs_and_is_audited() -> None:
    """With four nodes up, stopping one leaves three, so it goes ahead."""
    engine = FakeEngine({CASSANDRA: True})
    controller, audit = _controller(engine)

    result = controller.run("cassandra-stop")

    assert result.ok
    assert engine.calls == [("stop", CASSANDRA)]
    assert [entry.action for entry in audit.results] == ["cassandra-stop"]


def test_ring_guard_keeps_two_nodes_up_unless_forced() -> None:
    """Stopping a third of four nodes would leave one, so it needs the force flag."""
    engine = FakeEngine({CASSANDRA: True})
    controller, audit = _controller(engine, up=2)

    refused = controller.run("cassandra-stop")
    forced = controller.run("cassandra-stop", force=True)

    assert not refused.ok
    assert "QUORUM" in refused.message
    assert forced.ok and forced.forced
    assert engine.calls == [("stop", CASSANDRA)]
    assert [entry.ok for entry in audit.results] == [False, True]


def test_protected_node_never_stops_cassandra_or_its_worker() -> None:
    """The node running the Ray head and seed is never taken down from the console."""
    engine = FakeEngine({CASSANDRA: True, "comp6231-bixi-ray-worker-2": True, AGENT: True})
    controller, _ = _controller(engine, protected=True)

    assert not controller.run("cassandra-stop", force=True).ok
    assert not controller.run("ray-worker-stop").ok
    assert controller.run("agent-kill").ok
    assert engine.calls == [("kill", AGENT)]


def test_state_guards_and_unknown_actions() -> None:
    """Starting what runs, killing what is stopped, missing jobs and unknown names are refused."""
    engine = FakeEngine({CASSANDRA: True, AGENT: False})
    controller, _ = _controller(engine)

    assert "already running" in controller.run("cassandra-start").message
    assert "not running" in controller.run("agent-kill").message
    assert "docker compose --profile jobs create" in controller.run("training-run").message
    assert "No such action" in controller.run("rm-volume").message
    assert engine.calls == []


def test_only_one_job_runs_at_a_time() -> None:
    """Training waits while the load runs."""
    engine = FakeEngine({PIPELINE: True, TRAINING: False})
    controller, _ = _controller(engine)

    result = controller.run("training-run")

    assert not result.ok
    assert PIPELINE in result.message
    engine.running[PIPELINE] = False
    assert controller.run("training-run").ok


def test_status_lists_containers_and_refusals() -> None:
    """The console greys out a refused button and shows why."""
    engine = FakeEngine({CASSANDRA: True, AGENT: True})
    controller, _ = _controller(engine, up=3)

    status = controller.status()

    assert status["node_id"] == "node-2"
    assert status["ring"] == {"up": 3, "total": 4}
    assert status["containers"][CASSANDRA]["running"]
    actions = {action["name"]: action for action in status["actions"]}
    assert actions["cassandra-stop"]["refused"] is None
    assert "already running" in actions["cassandra-start"]["refused"]


class FakeResponse:
    """One HTTP response.

    Attributes:
        status: The status.
    """

    def __init__(self, status: int, body: object) -> None:
        """Set the response.

        Args:
            status: The status.
            body: JSON-compatible body.
        """
        self.status = status
        self._body = json.dumps(body).encode()

    def read(self) -> bytes:
        """Return the body.

        Returns:
            The body.
        """
        return self._body


class FakeConnection:
    """Answers from a table of (method, path) to response.

    Attributes:
        sent: Each (method, path) sent.
    """

    def __init__(self, answers: dict[tuple[str, str], FakeResponse], sent: list) -> None:
        """Set the answers.

        Args:
            answers: The responses.
            sent: Where requests are recorded.
        """
        self._answers = answers
        self.sent = sent
        self._last: tuple[str, str] | None = None

    def request(self, method: str, path: str, body: bytes, headers: dict[str, str]) -> None:
        """Record a request.

        Args:
            method: The method.
            path: The path.
            body: Ignored.
            headers: Ignored.
        """
        self._last = (method, path)
        self.sent.append(self._last)

    def getresponse(self) -> FakeResponse:
        """Answer the last request.

        Returns:
            The response.
        """
        return self._answers[self._last]

    def close(self) -> None:
        """Do nothing."""


def test_docker_engine_reads_state_and_accepts_already_done() -> None:
    """A 404 is a missing container, 304 is nothing to do, and 409 is an error."""
    sent: list = []
    answers = {
        ("GET", f"/containers/{CASSANDRA}/json"): FakeResponse(
            200, {"State": {"Running": False, "Status": "exited", "ExitCode": 143}}
        ),
        ("GET", "/containers/nope/json"): FakeResponse(404, {"message": "No such container"}),
        ("POST", f"/containers/{CASSANDRA}/stop?t=60"): FakeResponse(304, {}),
        ("POST", f"/containers/{AGENT}/kill"): FakeResponse(409, {"message": "is not running"}),
    }
    engine = DockerEngine(connect=lambda timeout: FakeConnection(answers, sent))

    state = engine.state(CASSANDRA)
    engine.stop(CASSANDRA, 60)

    assert (state.exists, state.running, state.status, state.exit_code) == (
        True,
        False,
        "exited",
        143,
    )
    assert not engine.state("nope").exists
    with pytest.raises(RuntimeError, match="is not running"):
        engine.kill(AGENT)


@pytest.fixture
def served() -> Iterator[tuple[str, FakeEngine]]:
    """Serve node 2's controller on a free port.

    Yields:
        The base URL and the containers.
    """
    engine = FakeEngine({AGENT: True})
    controller, _ = _controller(engine)
    server = ControlHttpServer(("127.0.0.1", 0), controller)
    thread = threading.Thread(target=server.serve_forever)
    thread.start()
    yield f"http://127.0.0.1:{server.server_address[1]}", engine
    server.shutdown()
    thread.join()
    server.server_close()


def _post(url: str) -> tuple[int, dict]:
    """POST an action.

    Args:
        url: The URL.

    Returns:
        The status and the JSON body.
    """
    headers = {"Content-Type": "application/json"}
    request = urllib.request.Request(url, data=b"{}", headers=headers, method="POST")
    try:
        with urllib.request.urlopen(request) as response:
            return response.status, json.loads(response.read())
    except urllib.error.HTTPError as error:
        return error.code, json.loads(error.read())


def test_http_service_runs_actions_without_a_token_and_allows_any_origin(
    served: tuple[str, FakeEngine],
) -> None:
    """Status and actions are open to anyone who reaches the port, with CORS headers."""
    url, engine = served

    with urllib.request.urlopen(url + "/status") as response:
        status = json.loads(response.read())
        assert response.headers["Access-Control-Allow-Origin"] == "*"
    assert status["node_id"] == "node-2"
    assert _post(url + "/actions/nope")[0] == 409
    assert _post(url + "/not-an-action")[0] == 404
    assert engine.calls == []
    code, body = _post(url + "/actions/agent-kill")
    assert code == 200 and body["ok"]
    assert engine.calls == [("kill", AGENT)]
    assert _post(url + "/actions/agent-kill")[0] == 409


def test_audit_log_appends_json_lines(tmp_path: Path) -> None:
    """Each request becomes one line, which marks the event for the report."""
    log = JsonlAuditLog(tmp_path / "demo" / "console-2.jsonl")

    log.record(ActionResult(NOW, "node-2", "agent-kill", True, "Killed", seconds=0.123))

    [line] = (tmp_path / "demo" / "console-2.jsonl").read_text().splitlines()
    assert json.loads(line) == {
        "at": NOW.isoformat(),
        "node_id": "node-2",
        "action": "agent-kill",
        "ok": True,
        "message": "Killed",
        "forced": False,
        "seconds": 0.12,
    }


def test_settings_protect_the_ray_head_and_announce_the_node_address() -> None:
    """The node RAY_ADDRESS names is protected, and the URL comes from NODE_IP."""
    base = {"NODE_NUMBER": "1", "CASSANDRA_CONTACT_POINTS": "100.78.168.35"}

    head = ControlSettings.from_env(
        {**base, "NODE_IP": "100.78.168.35", "RAY_ADDRESS": "100.78.168.35:6379"}
    )
    other = ControlSettings.from_env(
        {
            **base,
            "NODE_NUMBER": "2",
            "NODE_IP": "100.82.23.124",
            "RAY_ADDRESS": "100.78.168.35:6379",
        }
    )
    local = ControlSettings.from_env(
        {**base, "CONTROL_PUBLIC_URL": "http://127.0.0.1:8181", "CONTROL_PROTECTED": "true"}
    )

    assert head.protected and head.public_url == "http://100.78.168.35:8095"
    assert head.node_id == "node-1"
    assert not other.protected
    assert local.protected and local.public_url == "http://127.0.0.1:8181"
    with pytest.raises(ValueError):
        ControlSettings.from_env({"CASSANDRA_CONTACT_POINTS": "a"})


def test_leave_decommissions_empties_and_stops_after_the_typed_confirmation() -> None:
    """Leaving needs the node's name typed, then decommissions, empties the state and stops."""
    engine = FakeEngine({CASSANDRA: True})
    controller, _ = _controller(engine)

    unconfirmed = controller.run("node-leave")
    left = controller.run("node-leave", confirm="node-2")

    assert "Type node-2" in unconfirmed.message
    assert left.ok
    assert engine.calls[0] == ("exec nodetool decommission", CASSANDRA)
    assert engine.calls[1][0].startswith("exec sh -c rm -rf /var/lib/cassandra/data")
    assert engine.calls[2] == ("stop", CASSANDRA)
    assert len(engine.calls) == 3


def test_leave_needs_every_node_up_and_three_left() -> None:
    """A decommission with a node down, or down to two nodes, is refused before it starts."""
    engine = FakeEngine({CASSANDRA: True})

    down, _ = _controller(engine, up=3)
    small, _ = _controller(engine, up=3, total=3)

    assert "needs them all" in down.run("node-leave", confirm="node-2").message
    assert "fewer than 3" in small.run("node-leave", confirm="node-2").message
    assert engine.calls == []


def test_failed_decommission_keeps_the_data() -> None:
    """If nodetool fails, nothing is emptied or stopped."""
    engine = FakeEngine({CASSANDRA: True})
    engine.decommission_fails = True
    controller, _ = _controller(engine)

    result = controller.run("node-leave", confirm="node-2")

    assert not result.ok
    assert "Not enough live nodes" in result.message
    assert engine.calls == [("exec nodetool decommission", CASSANDRA)]


def test_leave_is_offered_only_when_allowed() -> None:
    """Only a node started with CONTROL_ALLOW_LEAVE offers to leave the ring."""
    assert "node-leave" not in {action.name for action in actions_for("3")}
    assert "node-leave" in {action.name for action in actions_for("3", allow_leave=True)}
    assert "node-join" not in {action.name for action in actions_for("3")}
    assert "node-join" in {action.name for action in actions_for("3", allow_leave=True)}


def test_leave_also_stops_the_agent_so_it_never_runs_outside_the_ring() -> None:
    """After the decommission, the node's agent is stopped with its Cassandra."""
    engine = FakeEngine({CASSANDRA: True, AGENT: True})
    controller, _ = _controller(engine)

    result = controller.run("node-leave", confirm="node-2")

    assert result.ok
    assert engine.calls[-2:] == [("stop", CASSANDRA), ("stop", AGENT)]
    assert AGENT in result.message


def test_join_starts_cassandra_then_the_agent() -> None:
    """Joining starts Cassandra first, then the agent, and is refused while Cassandra runs."""
    engine = FakeEngine({CASSANDRA: False, AGENT: False})
    controller, _ = _controller(engine)

    joined = controller.run("node-join")
    again = controller.run("node-join")

    assert joined.ok
    assert engine.calls == [("start", CASSANDRA), ("start", AGENT)]
    assert "already running" in again.message


def test_join_leaves_a_running_agent_alone() -> None:
    """An agent already running is not started again."""
    engine = FakeEngine({CASSANDRA: False, AGENT: True})
    controller, _ = _controller(engine)

    assert controller.run("node-join").ok
    assert engine.calls == [("start", CASSANDRA)]


def test_no_stop_or_leave_while_a_node_joins_or_leaves_even_forced() -> None:
    """A node streaming in or out blocks stopping Cassandra and leaving, force or not."""
    engine = FakeEngine({CASSANDRA: True, AGENT: True})
    changes = FixedChanges(True)
    controller, _ = _controller(engine, changes=changes)

    stop = controller.run("cassandra-stop", force=True)
    leave = controller.run("node-leave", confirm="node-2")
    kill = controller.run("agent-kill")

    assert "joining or leaving" in stop.message and not stop.ok
    assert "joining or leaving" in leave.message and not leave.ok
    assert kill.ok
    assert engine.calls == [("kill", AGENT)]
    assert changes.asked == [CASSANDRA, CASSANDRA]
    changes.value = False
    assert controller.run("cassandra-stop").ok


def test_nodetool_ring_changes_reads_the_state_letter() -> None:
    """J, L and M in nodetool status mean the ring is changing, N means it is not."""
    engine = FakeEngine({CASSANDRA: True})
    changes = NodetoolRingChanges(engine)
    header = "Datacenter: dc1\n--  Address  Load  Tokens  Owns  Host ID  Rack\n"
    one = "UN  100.1.1.1  90 MiB  16  ?  a  r1\n"

    engine.ring_status = header + one + "DN  100.1.1.2  80 MiB  16  ?  b  r1\n"
    steady = changes.changing(CASSANDRA)
    engine.ring_status = header + one + "UJ  100.1.1.3  1 MiB  16  ?  c  r1\n"
    joining = changes.changing(CASSANDRA)
    engine.ring_status = header + "UL  100.1.1.3  90 MiB  16  ?  c  r1\n"
    leaving = changes.changing(CASSANDRA)

    assert not steady
    assert joining and leaving
    assert engine.calls[0] == ("exec nodetool status", CASSANDRA)


def test_a_failed_agent_start_still_reports_the_join() -> None:
    """Cassandra joined, so a failed agent start is reported beside it, not as a failed join."""
    engine = FakeEngine({CASSANDRA: False, AGENT: False})

    def broken(name: str) -> None:
        """Start a container, failing for the agent.

        Args:
            name: The container.

        Raises:
            RuntimeError: For the agent.
        """
        if name == AGENT:
            raise RuntimeError("no such image")
        engine.running[name] = True

    engine.start = broken
    controller, _ = _controller(engine)

    result = controller.run("node-join")

    assert result.ok
    assert "but starting" in result.message and "no such image" in result.message


def test_leave_is_refused_on_a_node_whose_cassandra_is_not_running() -> None:
    """A node already out of the ring, or stopped, cannot be asked to decommission."""
    engine = FakeEngine({CASSANDRA: False})
    controller, _ = _controller(engine)

    result = controller.run("node-leave", confirm="node-2")

    assert not result.ok
    assert "not running" in result.message
    assert engine.calls == []
