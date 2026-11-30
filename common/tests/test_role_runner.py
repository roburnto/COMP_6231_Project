"""Tests for RoleRunner with fake registry and lease."""

from collections.abc import Mapping

from bixi_common.domain.node_record import NodeRecord
from bixi_common.services.role_runner import RoleRunner


class RecordingRegistry:
    """Keeps each announcement.

    Attributes:
        announced: Each (node, role, capabilities, ttl) announced.
    """

    def __init__(self) -> None:
        """Start empty."""
        self.announced: list[tuple[str, str, dict[str, str], int]] = []

    def announce(
        self, node_id: str, role: str, capabilities: Mapping[str, str], ttl_seconds: int
    ) -> bool | None:
        """Record one announcement.

        Args:
            node_id: Node.
            role: Role.
            capabilities: Capabilities.
            ttl_seconds: TTL.

        Returns:
            True.
        """
        self.announced.append((node_id, role, dict(capabilities), ttl_seconds))
        return True

    def nodes(self) -> list[NodeRecord] | None:
        """Not used.

        Returns:
            An empty list.
        """
        return []


class ScriptedLease:
    """Answers each cycle with the next scripted value.

    Attributes:
        answers: Values to return, in order.
    """

    def __init__(self, answers: list[bool]) -> None:
        """Initialize the lease.

        Args:
            answers: Values to return, in order.
        """
        self.answers = answers

    def cycle(self) -> bool:
        """Return the next answer.

        Returns:
            The next scripted value.
        """
        return self.answers.pop(0)

    def release(self) -> None:
        """Do nothing."""


def test_shared_role_is_active_and_announced() -> None:
    """A role without a lease works as soon as it runs, and advertises its capabilities."""
    registry = RecordingRegistry()
    runner = RoleRunner("board", "node-1", registry, 10, 30, capabilities={"url": "http://x"})

    assert runner.step() is True
    assert runner.active.is_set()
    assert registry.announced == [("node-1", "board", {"url": "http://x"}, 30)]


def test_single_holder_role_follows_its_lease() -> None:
    """A role with a lease is active only while the lease is held."""
    registry = RecordingRegistry()
    lease = ScriptedLease([False, True, False])
    runner = RoleRunner("collector", "node-2", registry, 10, 30, lease=lease)  # type: ignore[arg-type]

    assert runner.step() is False
    assert not runner.active.is_set()
    assert runner.step() is True
    assert runner.active.is_set()
    assert runner.step() is False
    assert not runner.active.is_set()
    assert len(registry.announced) == 3


def test_capabilities_function_is_read_at_each_announcement() -> None:
    """Capabilities given as a function are announced with their current values."""
    registry = RecordingRegistry()
    rate = {"value": "1.0"}
    runner = RoleRunner(
        "collector", "node-1", registry, 10, 30, capabilities=lambda: {"rate": rate["value"]}
    )

    runner.step()
    rate["value"] = "2.5"
    runner.step()

    assert [announced[2] for announced in registry.announced] == [
        {"rate": "1.0"},
        {"rate": "2.5"},
    ]
