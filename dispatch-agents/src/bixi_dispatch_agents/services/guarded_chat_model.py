"""A chat model behind the agent's AI guardrails, counted in its metrics."""

import time
from collections.abc import Callable, Mapping, Sequence
from typing import Any

from bixi_dispatch_agents.domain.chat_reply import ChatReply
from bixi_dispatch_agents.ports.chat_model import ChatModel
from bixi_dispatch_agents.ports.model_blocked_error import ModelBlockedError
from bixi_dispatch_agents.ports.model_unavailable_error import ModelUnavailableError
from bixi_dispatch_agents.services.ai_budget import AiBudget
from bixi_dispatch_agents.services.ai_metrics import AiMetrics


class GuardedChatModel:
    """Implements ChatModel over another client, checking the budget before each request.

    The per-call timeout is the inner client's. Every request, answered or failed, is counted
    in the metrics under this model's task and charged to the budget. The cost is what the
    provider reports, or else an estimate from the configured prices per million tokens.
    """

    def __init__(
        self,
        inner: ChatModel,
        budget: AiBudget,
        metrics: AiMetrics,
        task: str,
        label: str,
        price_in_per_m: float = 0.0,
        price_out_per_m: float = 0.0,
        timer: Callable[[], float] = time.perf_counter,
    ) -> None:
        """Wrap a client.

        Args:
            inner: The client that sends the requests.
            budget: Shared limits of this agent.
            metrics: Shared counters of this agent.
            task: What the requests are for, such as "anomaly" or "plan_review".
            label: The model's label, as stored with each answer.
            price_in_per_m: US dollars per million prompt tokens, if the provider gives no cost.
            price_out_per_m: US dollars per million completion tokens, likewise.
            timer: Monotonic clock in seconds, used to time failed requests.
        """
        self._inner = inner
        self._budget = budget
        self._metrics = metrics
        self._task = task
        self.label = label
        self._price_in = price_in_per_m
        self._price_out = price_out_per_m
        self._timer = timer

    @property
    def task(self) -> str:
        """What this model's requests are counted under."""
        return self._task

    @property
    def budget(self) -> AiBudget:
        """The limits this model shares with the agent's other model clients."""
        return self._budget

    @property
    def metrics(self) -> AiMetrics:
        """The counters this model shares with the agent's other model clients."""
        return self._metrics

    def for_task(self, task: str) -> "GuardedChatModel":
        """Give the same model, counted under another task, sharing budget and metrics.

        Args:
            task: The task name.

        Returns:
            The model for that task.
        """
        return GuardedChatModel(
            self._inner,
            self._budget,
            self._metrics,
            task,
            self.label,
            self._price_in,
            self._price_out,
            self._timer,
        )

    def chat(
        self, messages: Sequence[Mapping[str, Any]], tools: Sequence[Mapping[str, Any]]
    ) -> ChatReply:
        """Send the conversation if the budget allows, and count the request.

        Args:
            messages: The conversation so far, as role and content objects.
            tools: Tool definitions the model may call, as JSON schemas.

        Returns:
            The reply.

        Raises:
            ModelBlockedError: If a guardrail refused the request, which is then not sent.
            ModelUnavailableError: If the model could not answer.
        """
        reason = self._budget.blocked()
        if reason is not None:
            raise ModelBlockedError(reason)
        started = self._timer()
        try:
            reply = self._inner.chat(messages, tools)
        except ModelUnavailableError:
            latency_ms = (self._timer() - started) * 1000
            self._budget.record(0, 0.0, ok=False)
            self._metrics.record_call(self._task, 0, 0, latency_ms, 0.0, ok=False)
            raise
        cost = reply.cost_usd
        if cost is None:
            cost = (
                reply.prompt_tokens * self._price_in + reply.completion_tokens * self._price_out
            ) / 1_000_000
        tokens = reply.prompt_tokens + reply.completion_tokens
        self._budget.record(tokens, cost, ok=True)
        self._metrics.record_call(
            self._task, reply.prompt_tokens, reply.completion_tokens, reply.latency_ms, cost, True
        )
        return reply

    def report_invalid(self) -> None:
        """Count an answer that failed its schema as a failure for the breaker."""
        self._budget.record(0, 0.0, ok=False)
