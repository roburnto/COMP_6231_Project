"""Asking the model a structured question, with the rules as the fallback."""

import json
import logging
import re
from collections.abc import Mapping, Sequence
from typing import Any

from bixi_dispatch_agents.domain.model_answer import ModelAnswer
from bixi_dispatch_agents.domain.model_choice import ModelChoice
from bixi_dispatch_agents.domain.model_option import ModelOption
from bixi_dispatch_agents.domain.tool_call import ToolCall
from bixi_dispatch_agents.ports.model_blocked_error import ModelBlockedError
from bixi_dispatch_agents.ports.model_unavailable_error import ModelUnavailableError
from bixi_dispatch_agents.services.ai_metrics import AiMetrics
from bixi_dispatch_agents.services.guarded_chat_model import GuardedChatModel
from bixi_dispatch_agents.services.tool_validator import ToolValidator

logger = logging.getLogger(__name__)

ANSWER_TOOL = "answer"
# A run of \uXXXX escapes left as text, which a model copies from JSON it was shown.
ESCAPE = re.compile(r"(?:\\u[0-9a-fA-F]{4})+")
REASON_MAX_LENGTH = 300
# What every dispatch decision is judged by, the same counts the replay reports.
SCORING_GOALS = (
    " You are judged on three counts over the coming hours, and fewer is better for each: "
    "minutes stations spend with no bikes, minutes stations spend with no docks, and riders "
    "who could not rent or return a bike. A truck is busy for its whole route, so a truck spent "
    "on one station cannot serve another until it is free."
)
ANSWER_RULE = (
    "Answer only by calling the answer tool once, with arguments that match its schema. "
    "Base the answer only on the facts given."
)


class ModelAsker:
    """Asks for an answer that matches a JSON schema, or for one of a list of options.

    Every method blocks while the model answers, so callers run it from an AiQueue job, after
    the solver's plan is written. None always means the rules decide, and the fallback and its
    reason are counted in the metrics.
    """

    def __init__(
        self, model: GuardedChatModel | None, metrics: AiMetrics, max_attempts: int = 2
    ) -> None:
        """Initialize the asker.

        Args:
            model: The guarded hosted model, or None if no model is set.
            metrics: Shared counters of this agent.
            max_attempts: Requests per ask, so an invalid answer gets that many minus one
                retries with the error shown to the model.
        """
        self._model = model
        self._metrics = metrics
        self._max_attempts = max_attempts

    @classmethod
    def unescape(cls, value: Any) -> Any:
        """Turn Unicode escapes left as text in a model's answer back into their characters.

        Args:
            value: A string, or a list or mapping holding strings, as parsed from an answer.

        Returns:
            The same structure, with every escape in every string replaced, so a reason reads
            "Côte" rather than its six-character escape for the ô.
        """
        if isinstance(value, str):
            return ESCAPE.sub(cls._decode, value)
        if isinstance(value, Mapping):
            return {key: cls.unescape(item) for key, item in value.items()}
        if isinstance(value, list):
            return [cls.unescape(item) for item in value]
        return value

    @staticmethod
    def _decode(match: re.Match[str]) -> str:
        """Decode one run of escapes, joining surrogate pairs and replacing lone halves.

        Args:
            match: A run of Unicode escapes.

        Returns:
            The characters they stand for.
        """
        units = "".join(chr(int(code, 16)) for code in match.group(0).split("\\u")[1:])
        return units.encode("utf-16", "surrogatepass").decode("utf-16", "replace")

    @property
    def enabled(self) -> bool:
        """Whether a model is set at all."""
        return self._model is not None

    @property
    def label(self) -> str | None:
        """The model's label, or None if no model is set."""
        return None if self._model is None else self._model.label

    def ask(
        self,
        task: str,
        instructions: str,
        facts: Mapping[str, Any],
        schema: Mapping[str, Any],
    ) -> ModelAnswer | None:
        """Ask for an answer matching a schema.

        Args:
            task: What the ask is for, such as "plan_review", for the metrics.
            instructions: What the model should decide, as its system message.
            facts: JSON-compatible facts the model decides on. Dates and IDs become strings.
            schema: JSON schema of the answer: an object whose properties are strings,
                numbers, integers, booleans, bounded arrays or nested objects.

        Returns:
            The checked answer, or None if the rules must decide.
        """
        if self._model is None:
            self._metrics.record_outcome(task, False, "no_model")
            return None
        model = self._model.for_task(task)
        tools = [
            {
                "type": "function",
                "function": {
                    "name": ANSWER_TOOL,
                    "description": "Give your answer.",
                    "parameters": dict(schema),
                },
            }
        ]
        validator = ToolValidator(tools)
        messages: list[dict[str, Any]] = [
            {"role": "system", "content": f"{instructions}\n\n{ANSWER_RULE}"},
            {"role": "user", "content": json.dumps(facts, default=str, ensure_ascii=False)},
        ]
        prompt = completion = 0
        latency = 0.0
        for attempt in range(1, self._max_attempts + 1):
            try:
                reply = model.chat(messages, tools)
            except ModelBlockedError as error:
                self._metrics.record_outcome(task, False, error.reason)
                return None
            except ModelUnavailableError as error:
                reason = "timeout" if "timed out" in str(error).lower() else "unavailable"
                logger.warning("Model %s failed for %s: %s", model.label, task, error)
                self._metrics.record_outcome(task, False, reason)
                return None
            prompt += reply.prompt_tokens
            completion += reply.completion_tokens
            latency += reply.latency_ms
            call = next((c for c in reply.tool_calls if c.name == ANSWER_TOOL), None)
            # Some models answer with JSON text rather than a tool call.
            if call is None and reply.content.strip().startswith("{"):
                call = ToolCall(ANSWER_TOOL, reply.content.strip(), "text")
            try:
                if call is None:
                    raise ValueError("call the answer tool")
                data = validator.parse(call)
            except ValueError as error:
                model.report_invalid()
                messages.extend(_retry_messages(reply.content, call, str(error)))
                logger.info("Model %s gave an invalid %s answer: %s", model.label, task, error)
                continue
            self._metrics.record_outcome(task, True)
            return ModelAnswer(
                self.unescape(data), model.label, attempt, prompt, completion, latency
            )
        self._metrics.record_outcome(task, False, "invalid")
        return None

    def choose(
        self,
        task: str,
        instructions: str,
        facts: Mapping[str, Any],
        options: Sequence[ModelOption],
    ) -> ModelChoice | None:
        """Ask the model to pick one of the given options, with a reason.

        Args:
            task: What the choice is for, such as "trade".
            instructions: What the model should decide, as its system message.
            facts: JSON-compatible facts the model decides on.
            options: The options, with distinct IDs. The model can answer only with one of
                these IDs.

        Returns:
            The choice, or None if the rules must decide, including when there are no options.
        """
        if not options:
            return None
        ids = [option.option_id for option in options]
        schema = {
            "type": "object",
            "properties": {
                "option": {"type": "string", "enum": ids},
                "reason": {"type": "string", "minLength": 1, "maxLength": REASON_MAX_LENGTH},
            },
            "required": ["option", "reason"],
        }
        listed = {
            **facts,
            "options": [{"id": o.option_id, "summary": o.summary} for o in options],
        }
        answer = self.ask(
            task, f"{instructions}\n\nPick one option by its id, and give a one-line reason.",
            listed, schema,
        )  # fmt: skip
        if answer is None:
            return None
        return ModelChoice(answer.data["option"], answer.data["reason"], answer.model)


def _retry_messages(content: str, call: ToolCall | None, error: str) -> list[dict[str, Any]]:
    """Show the model its invalid answer and the error, so it can try again.

    Args:
        content: Text of the invalid reply.
        call: The answer call, if it made one.
        error: What was wrong.

    Returns:
        The assistant's reply and the error, as messages.
    """
    if call is None or call.call_id == "text":
        return [
            {"role": "assistant", "content": content},
            {"role": "user", "content": f"Error: {error}. Call the answer tool."},
        ]
    return [
        {
            "role": "assistant",
            "content": content,
            "tool_calls": [
                {"id": call.call_id, "function": {"name": call.name, "arguments": call.arguments}}
            ],
        },
        {"role": "tool", "tool_call_id": call.call_id, "content": f"Error: {error}"},
    ]
