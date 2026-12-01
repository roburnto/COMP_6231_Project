"""A local model served by Ollama, reached over HTTP."""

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

# Reading the list of pulled models must answer quickly, or the model counts as absent.
PROBE_TIMEOUT_SECONDS = 3


class OllamaChatModel:
    """Implements ChatModel with Ollama's /api/chat, at temperature 0 and without streaming."""

    def __init__(
        self,
        url: str,
        model: str,
        timeout_seconds: float,
        urlopen: Callable[..., Any] = urllib.request.urlopen,
        timer: Callable[[], float] = time.perf_counter,
    ) -> None:
        """Initialize the client without contacting the server.

        Args:
            url: Base URL of the Ollama server, such as http://local-llm-1:11434.
            model: Name of the pulled model, such as qwen2.5:3b.
            timeout_seconds: Longest wait for one reply.
            urlopen: Opens a request, replaceable in tests.
            timer: Monotonic clock in seconds, used to measure latency.
        """
        self._url = url.rstrip("/")
        self._model = model
        self._timeout = timeout_seconds
        self._urlopen = urlopen
        self._timer = timer

    @property
    def url(self) -> str:
        """Base URL of the server."""
        return self._url

    def available(self) -> bool:
        """Whether the server answers and has the model pulled.

        Returns:
            True if the model is listed by the server.
        """
        try:
            body = self._request("/api/tags", None, PROBE_TIMEOUT_SECONDS)
        except ModelUnavailableError:
            return False
        names = {m.get("name") for m in body.get("models") or [] if isinstance(m, Mapping)}
        return self._model in names or f"{self._model}:latest" in names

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
            ModelUnavailableError: If the server cannot be reached, times out or answers
                with something that is not a chat reply.
        """
        payload = {
            "model": self._model,
            "messages": list(messages),
            "tools": list(tools),
            "stream": False,
            "options": {"temperature": 0},
        }
        started = self._timer()
        body = self._request("/api/chat", payload, self._timeout)
        latency_ms = (self._timer() - started) * 1000
        message = body.get("message")
        if not isinstance(message, Mapping):
            raise ModelUnavailableError("the reply has no message")
        calls = []
        for index, call in enumerate(message.get("tool_calls") or []):
            function = call.get("function") if isinstance(call, Mapping) else None
            if isinstance(function, Mapping) and isinstance(function.get("name"), str):
                # Ollama may leave out call IDs, so each call is numbered by its position.
                call_id = str(call.get("id") or f"call_{index}")
                calls.append(ToolCall(function["name"], function.get("arguments"), call_id))
        return ChatReply(
            content=str(message.get("content") or ""),
            tool_calls=tuple(calls),
            prompt_tokens=int(body.get("prompt_eval_count") or 0),
            completion_tokens=int(body.get("eval_count") or 0),
            latency_ms=latency_ms,
        )

    def _request(
        self, path: str, payload: Mapping[str, Any] | None, timeout: float
    ) -> Mapping[str, Any]:
        """Send one request and decode its JSON body.

        Args:
            path: Path on the server.
            payload: JSON body to POST, or None to GET.
            timeout: Longest wait in seconds.

        Returns:
            The decoded body.

        Raises:
            ModelUnavailableError: If the request fails or the body is not a JSON object.
        """
        data = None if payload is None else json.dumps(payload).encode()
        request = urllib.request.Request(
            self._url + path, data=data, headers={"Content-Type": "application/json"}
        )
        try:
            with self._urlopen(request, timeout=timeout) as response:
                body = json.loads(response.read())
        # Refused connections, HTTP errors, timeouts and bad JSON all mean no usable answer.
        except (urllib.error.URLError, OSError, ValueError, http.client.HTTPException) as error:
            raise ModelUnavailableError(f"{path}: {error}") from error
        if not isinstance(body, Mapping):
            raise ModelUnavailableError(f"{path}: the body is not an object")
        return body
