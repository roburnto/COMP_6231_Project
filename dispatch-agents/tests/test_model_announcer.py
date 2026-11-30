"""Tests for ModelAnnouncer."""

from collections.abc import Mapping

from bixi_dispatch_agents.services.model_announcer import ModelAnnouncer


class RecordingRegistry:
    """Records each announcement.

    Attributes:
        announced: Each (node, role, capabilities, TTL).
    """

    def __init__(self) -> None:
        """Initialize the registry."""
        self.announced: list[tuple[str, str, dict[str, str], int]] = []

    def announce(
        self, node_id: str, role: str, capabilities: Mapping[str, str], ttl_seconds: int
    ) -> bool:
        """Record an announcement."""
        self.announced.append((node_id, role, dict(capabilities), ttl_seconds))
        return True


def test_announces_only_while_the_model_is_ready() -> None:
    """A ready model is announced with its URL, API and name, and nothing otherwise."""
    registry = RecordingRegistry()
    ready = iter([True, False])
    announcer = ModelAnnouncer(
        registry, "node-4", "http://llm:11434", "qwen2.5:3b", lambda: next(ready), 10, 30
    )

    assert announcer.step()
    assert not announcer.step()

    offer = {"llm_url": "http://llm:11434", "llm_api": "ollama", "llm_model": "qwen2.5:3b"}
    assert registry.announced == [("node-4", "local-llm", offer, 30)]
