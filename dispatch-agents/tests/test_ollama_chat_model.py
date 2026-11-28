"""Tests for OllamaChatModel with a stand-in for urlopen."""

import io
import json
import urllib.error
from typing import Any

import pytest

from bixi_dispatch_agents.adapters.ollama_chat_model import OllamaChatModel
from bixi_dispatch_agents.ports.model_unavailable_error import ModelUnavailableError


class FakeOpener:
    """Answers each request with a fixed body, or raises, and records the requests.

    Attributes:
        requests: Each (URL, decoded body or None, timeout).
    """

    def __init__(self, answer: Any) -> None:
        """Initialize the opener.

        Args:
            answer: A JSON-compatible body to return, or an exception to raise.
        """
        self._answer = answer
        self.requests: list[tuple[str, Any, float]] = []

    def __call__(self, request: Any, timeout: float) -> io.BytesIO:
        """Record the request and return the body."""
        body = json.loads(request.data) if request.data else None
        self.requests.append((request.full_url, body, timeout))
        if isinstance(self._answer, Exception):
            raise self._answer
        return io.BytesIO(json.dumps(self._answer).encode())


def _model(opener: FakeOpener) -> OllamaChatModel:
    """Build a client over the fake opener."""
    return OllamaChatModel("http://llm:11434/", "qwen2.5:3b", 30, urlopen=opener)


def test_chat_sends_the_conversation_and_parses_tool_calls() -> None:
    """The request is non-streaming at temperature 0, and tool calls and tokens are read."""
    opener = FakeOpener(
        {
            "message": {
                "content": "",
                "tool_calls": [{"function": {"name": "get_alerts", "arguments": {}}}],
            },
            "prompt_eval_count": 120,
            "eval_count": 15,
        }
    )

    reply = _model(opener).chat([{"role": "user", "content": "hi"}], [])

    [(url, body, timeout)] = opener.requests
    assert url == "http://llm:11434/api/chat" and timeout == 30
    assert body["stream"] is False and body["options"] == {"temperature": 0}
    assert body["model"] == "qwen2.5:3b"
    assert [c.name for c in reply.tool_calls] == ["get_alerts"]
    assert (reply.prompt_tokens, reply.completion_tokens) == (120, 15)


@pytest.mark.parametrize(
    "answer",
    [urllib.error.URLError("refused"), TimeoutError("slow"), {"error": "model not found"}],
)
def test_failures_raise_model_unavailable(answer: Any) -> None:
    """Refused connections, timeouts and replies without a message all mean no model."""
    with pytest.raises(ModelUnavailableError):
        _model(FakeOpener(answer)).chat([], [])


def test_available_only_when_the_model_is_pulled() -> None:
    """The model counts as ready only if the server lists it."""
    pulled = FakeOpener({"models": [{"name": "qwen2.5:3b"}]})
    other = FakeOpener({"models": [{"name": "llama3:8b"}]})
    down = FakeOpener(urllib.error.URLError("refused"))

    assert _model(pulled).available()
    assert not _model(other).available()
    assert not _model(down).available()
    assert pulled.requests[0][0] == "http://llm:11434/api/tags"
