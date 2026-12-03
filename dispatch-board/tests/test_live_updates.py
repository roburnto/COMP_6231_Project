"""Tests for pushing new snapshots to the pages as they happen."""

import http.client
import threading
import time
from typing import Any

from bixi_dispatch_board.adapters.board_http_server import BoardHttpServer
from bixi_dispatch_board.adapters.static_assets import StaticAssets
from bixi_dispatch_board.adapters.topology_listener import TopologyListener
from bixi_dispatch_board.services.refresh_loop import RefreshLoop
from bixi_dispatch_board.services.snapshot_hub import SnapshotHub


class FakeSnapshot:
    """A snapshot whose content is one number."""

    def __init__(self, value: int) -> None:
        """Keep the value.

        Args:
            value: The content.
        """
        self.value = value

    def to_dict(self) -> dict[str, Any]:
        """Convert to JSON-compatible values.

        Returns:
            The value.
        """
        return {"value": self.value}


class FakeRefresher:
    """Gives a new snapshot on each refresh."""

    def __init__(self) -> None:
        """Start with no snapshot."""
        self.count = 0
        self._snapshot: FakeSnapshot | None = None

    def refresh(self) -> FakeSnapshot:
        """Make the next snapshot.

        Returns:
            The snapshot.
        """
        self.count += 1
        self._snapshot = FakeSnapshot(self.count)
        return self._snapshot

    def snapshot(self) -> FakeSnapshot | None:
        """Return the latest snapshot.

        Returns:
            The latest snapshot, or None before the first refresh.
        """
        return self._snapshot


def test_hub_reports_only_topics_newer_than_seen() -> None:
    """A waiter hears about the topics it hasn't seen, and nothing once it is current."""
    hub = SnapshotHub()
    hub.publish("cluster")
    hub.publish("cluster")
    hub.publish("board")

    assert hub.wait({}, 0) == {"cluster": 2, "board": 1}
    assert hub.wait({"cluster": 2, "board": 1}, 0) == {}


def test_hub_wakes_a_waiter_when_a_topic_is_published() -> None:
    """A waiting stream returns as soon as a snapshot is published."""
    hub = SnapshotHub()
    threading.Timer(0.05, hub.publish, args=("agents",)).start()
    started = time.monotonic()

    assert hub.wait({}, 5) == {"agents": 1}
    assert time.monotonic() - started < 1


def test_loop_refreshes_at_once_when_woken() -> None:
    """A wake skips the rest of the interval, so a node going down shows at once."""
    hub = SnapshotHub()
    refresher = FakeRefresher()
    loop = RefreshLoop("cluster", refresher.refresh, hub, 60, min_gap_seconds=0)
    stop = threading.Event()
    worker = threading.Thread(target=loop.run, args=(stop,))
    worker.start()
    try:
        assert hub.wait({}, 2) == {"cluster": 1}
        loop.wake()
        assert hub.wait({"cluster": 1}, 2) == {"cluster": 2}
    finally:
        stop.set()
        worker.join(3)
    assert not worker.is_alive()


def test_loop_keeps_running_after_a_failed_refresh() -> None:
    """A fault is logged, nothing is published for it, and the next refresh goes ahead."""
    hub = SnapshotHub()
    calls = []

    def refresh() -> None:
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError("Cassandra unavailable")

    loop = RefreshLoop("board", refresh, hub, 60)
    loop.run_once()
    assert hub.versions() == {}
    loop.run_once()
    assert hub.versions() == {"board": 1}


def test_listener_reports_every_topology_event() -> None:
    """Up, down, added and removed nodes all trigger a refresh."""
    events = []
    listener = TopologyListener(lambda: events.append(1))
    for handle in (listener.on_up, listener.on_down, listener.on_add, listener.on_remove):
        handle(object())
    assert len(events) == 4


def test_event_stream_sends_current_then_new_snapshots() -> None:
    """A page gets every topic it asked for at once, then each new snapshot as it is made."""
    hub = SnapshotHub()
    refreshers = {name: FakeRefresher() for name in ("board", "cluster", "agents", "ray")}
    for refresher in refreshers.values():
        refresher.refresh()
    server = BoardHttpServer(
        ("127.0.0.1", 0),
        refreshers["board"],
        b"",
        refreshers["cluster"],
        None,
        b"",
        refreshers["agents"],
        b"",
        refreshers["ray"],
        b"",
        StaticAssets({}),
        hub,
    )
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        connection = http.client.HTTPConnection(*server.server_address, timeout=5)
        connection.request("GET", "/api/events?topics=cluster,board")
        response = connection.getresponse()
        assert response.status == 200
        assert response.getheader("Content-Type") == "text/event-stream"

        def next_event() -> tuple[str, str]:
            lines = []
            while True:
                line = response.fp.readline().decode().rstrip("\n")
                if not line:
                    break
                lines.append(line)
            return lines[0], lines[1]

        assert next_event() == ("event: cluster", 'data: {"value": 1}')
        assert next_event() == ("event: board", 'data: {"value": 1}')
        # A topic the page didn't ask for is not sent.
        refreshers["agents"].refresh()
        hub.publish("agents")
        refreshers["cluster"].refresh()
        hub.publish("cluster")
        assert next_event() == ("event: cluster", 'data: {"value": 2}')
        connection.close()
    finally:
        server.shutdown()
        server.server_close()
