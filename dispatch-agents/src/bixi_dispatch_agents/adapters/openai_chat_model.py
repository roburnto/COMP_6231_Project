"""A model behind an OpenAI-compatible chat API, such as OpenRouter, reached over HTTP."""

import http.client
import json
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Mapping, Sequence
from typing import Any

from bixi_dispatch_agents.domain.chat_reply import ChatReply
from bixi_dispatch_agents.domain.tool_call import ToolCall
from bixi_dispatch_agents.ports.model_unavailable_error import ModelUnavailableError


class OpenAiChatModel:
    """Implements ChatModel with /chat/completions, at temperature 0 and without streaming."""

    def __init__(
        self,
        url: str,
        model: str,
        api_key: str | None,
        timeout_seconds: float,
        urlopen: Callable[..., Any] = urllib.request.urlopen,
        timer: Callable[[], float] = time.perf_counter,
    ) -> None:
        """Initialize the client without contacting the provider.

        Args:
            url: Base URL of the API, such as https://openrouter.ai/api/v1.
            model: Name of the model at the provider.
            api_key: Bearer key, or None for a server that needs none.
            timeout_seconds: Longest wait for one reply.
            urlopen: Opens a request, replaceable in tests.
            timer: Monotonic clock in seconds, used to measure latency.
        """
        self._url = url.rstrip("/")
        self._model = model
        self._api_key = api_key
        self._timeout = timeout_seconds
        self._urlopen = urlopen
        self._timer = timer

    def chat(
        self, messages: Sequence[Mapping[str, Any]], tools: Sequence[Mapping[str, Any]]
    ) -> ChatReply:
        """Send the conversation and return the model's next message.

        Args:
            messages: The conversation so far, as role and content objects.
            tools: Tool definitions the model may call, as JSON schemas.

        Returns:
            The reply.

        Raises:
            ModelUnavailableError: If the provider cannot be reached, refuses the request,
                times out or answers with something that is not a chat reply.
        """
        payload = {
            "model": self._model,
            "messages": [self._message(m) for m in messages],
            "tools": list(tools),
            "temperature": 0,
        }
        # OpenRouter reports what each request cost when asked, which the cost cap uses.
        if "openrouter.ai" in self._url:
            payload["usage"] = {"include": True}
        started = self._timer()
        body = self._request(payload)
        latency_ms = (self._timer() - started) * 1000
        choices = body.get("choices")
        first = choices[0] if isinstance(choices, list) and choices else None
        message = first.get("message") if isinstance(first, Mapping) else None
        if not isinstance(message, Mapping):
            raise ModelUnavailableError(f"the reply has no message: {body.get('error')}")
        calls = []
        for index, call in enumerate(message.get("tool_calls") or []):
            function = call.get("function") if isinstance(call, Mapping) else None
            if isinstance(function, Mapping) and isinstance(function.get("name"), str):
                call_id = str(call.get("id") or f"call_{index}")
                # Arguments arrive as a JSON string, which the schema check decodes.
                calls.append(ToolCall(function["name"], function.get("arguments"), call_id))
        usage = body.get("usage") if isinstance(body.get("usage"), Mapping) else {}
        return ChatReply(
            content=str(message.get("content") or ""),
            tool_calls=tuple(calls),
            prompt_tokens=int(usage.get("prompt_tokens") or 0),
            completion_tokens=int(usage.get("completion_tokens") or 0),
            latency_ms=latency_ms,
            cost_usd=_cost(usage.get("cost")),
        )

    @staticmethod
    def _message(message: Mapping[str, Any]) -> dict[str, Any]:
        """Convert one message to the OpenAI format.

        Args:
            message: A message as the investigator builds it.

        Returns:
            The message with tool calls carrying JSON-string arguments, and tool results
            tied to their call by ID.
        """
        role = message["role"]
        converted: dict[str, Any] = {"role": role, "content": message.get("content") or ""}
        if role == "tool":
            converted["tool_call_id"] = message.get("tool_call_id") or ""
        calls = message.get("tool_calls") or []
        if role == "assistant" and calls:
            converted["tool_calls"] = [
                {
                    "id": call.get("id") or "",
                    "type": "function",
                    "function": {
                        "name": call["function"]["name"],
                        "arguments": _as_json(call["function"].get("arguments")),
                    },
                }
                for call in calls
            ]
        return converted

    def _request(self, payload: Mapping[str, Any]) -> Mapping[str, Any]:
        """Send one request and decode its JSON body.

        Args:
            payload: JSON body to POST.

        Returns:
            The decoded body.

        Raises:
            ModelUnavailableError: If the request fails or the body is not a JSON object.
        """
        headers = {"Content-Type": "application/json"}
        if self._api_key:
            headers["Authorization"] = f"Bearer {self._api_key}"
        request = urllib.request.Request(
            self._url + "/chat/completions", data=json.dumps(payload).encode(), headers=headers
        )
        try:
            with self._urlopen(request, timeout=self._timeout) as response:
                body = json.loads(response.read())
        # Refused or dropped connections, HTTP errors such as 401 or 429, timeouts and bad JSON
        # mean no answer.
        except (urllib.error.URLError, OSError, ValueError, http.client.HTTPException) as error:
            raise ModelUnavailableError(f"/chat/completions: {error}") from error
        if not isinstance(body, Mapping):
            raise ModelUnavailableError("/chat/completions: the body is not an object")
        return body


def _as_json(arguments: Any) -> str:
    """Give tool-call arguments as the JSON string OpenAI-style APIs expect.

    Args:
        arguments: An object, or a string the model sent.

    Returns:
        The arguments as a JSON string.
    """
    return arguments if isinstance(arguments, str) else json.dumps(arguments or {})


def _cost(value: Any) -> float | None:
    """Read the cost a provider reported, if it is a number.

    Args:
        value: The usage's cost field.

    Returns:
        The cost in US dollars, or None if it is missing or not a number.
    """
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    return float(value)
