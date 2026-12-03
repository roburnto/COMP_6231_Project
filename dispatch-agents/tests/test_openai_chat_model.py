"""Tests for OpenAiChatModel with a stand-in for urlopen."""

import http.client
import urllib.error
from typing import Any

import pytest

from bixi_dispatch_agents.adapters.openai_chat_model import OpenAiChatModel
from bixi_dispatch_agents.ports.model_unavailable_error import ModelUnavailableError
from fake_opener import FakeOpener

REPLY = {
    "choices": [
        {
            "message": {
                "content": None,
                "tool_calls": [
                    {
                        "id": "call-1",
                        "type": "function",
                        "function": {"name": "get_forecast", "arguments": '{"station_id": "7"}'},
                    }
                ],
            }
        }
    ],
    "usage": {"prompt_tokens": 300, "completion_tokens": 20},
}


def _model(opener: FakeOpener, key: str | None = "k") -> OpenAiChatModel:
    """Build a client over the fake opener."""
    return OpenAiChatModel("https://hosted/api/v1/", "some/model", key, 30, urlopen=opener)


def test_chat_converts_the_conversation_and_parses_the_reply() -> None:
    """Arguments go out as JSON strings with call IDs, and the reply's calls and usage are read."""
    opener = FakeOpener(REPLY)
    conversation = [
        {"role": "system", "content": "Check the station."},
        {
            "role": "assistant",
            "content": "",
            "tool_calls": [
                {"id": "call-0", "function": {"name": "get_alerts", "arguments": {}}},
            ],
        },
        {"role": "tool", "tool_name": "get_alerts", "tool_call_id": "call-0", "content": "{}"},
    ]

    reply = _model(opener).chat(conversation, [])

    [(url, body, timeout)] = opener.requests
    assert url == "https://hosted/api/v1/chat/completions" and timeout == 30
    assert body["model"] == "some/model" and body["temperature"] == 0
    assistant, tool = body["messages"][1:]
    assert assistant["tool_calls"] == [
        {"id": "call-0", "type": "function", "function": {"name": "get_alerts", "arguments": "{}"}}
    ]
    assert tool == {"role": "tool", "content": "{}", "tool_call_id": "call-0"}
    assert opener.headers[0]["Authorization"] == "Bearer k"
    [call] = reply.tool_calls
    assert (call.name, call.arguments, call.call_id) == (
        "get_forecast",
        '{"station_id": "7"}',
        "call-1",
    )
    assert (reply.content, reply.prompt_tokens, reply.completion_tokens) == ("", 300, 20)


def test_a_server_without_a_key_gets_no_authorization_header() -> None:
    """A local OpenAI-compatible server may need no key, so none is sent."""
    opener = FakeOpener(REPLY)

    _model(opener, key=None).chat([{"role": "user", "content": "hi"}], [])

    assert "Authorization" not in opener.headers[0]


@pytest.mark.parametrize(
    "answer",
    [
        urllib.error.HTTPError("u", 429, "Too Many Requests", {}, None),
        urllib.error.URLError("no route"),
        TimeoutError("timed out"),
        http.client.IncompleteRead(b"partial"),
        {"error": {"message": "No endpoints support tool use"}},
        {"choices": []},
        ["not", "an", "object"],
    ],
)
def test_failures_raise_model_unavailable(answer: Any) -> None:
    """Refusals, rate limits, timeouts and replies without a message all mean no model."""
    with pytest.raises(ModelUnavailableError):
        _model(FakeOpener(answer)).chat([{"role": "user", "content": "hi"}], [])


def test_openrouter_is_asked_for_the_cost_which_is_read_back() -> None:
    """OpenRouter gets usage accounting, and the reported cost reaches the reply."""
    opener = FakeOpener(
        {**REPLY, "usage": {"prompt_tokens": 1, "completion_tokens": 1, "cost": 0.0003}}
    )
    other = FakeOpener(REPLY)

    reply = OpenAiChatModel("https://openrouter.ai/api/v1", "m", "k", 30, urlopen=opener).chat(
        [{"role": "user", "content": "hi"}], []
    )
    plain = _model(other).chat([{"role": "user", "content": "hi"}], [])

    assert opener.requests[0][1]["usage"] == {"include": True} and reply.cost_usd == 0.0003
    assert "usage" not in other.requests[0][1] and plain.cost_usd is None
