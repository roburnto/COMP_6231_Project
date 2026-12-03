"""The tool-use loop in which a model investigates one suspect station."""

import json
import logging
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from typing import Any

from bixi_dispatch_agents.domain.anomaly_report import AnomalyReport
from bixi_dispatch_agents.domain.investigation import Investigation
from bixi_dispatch_agents.domain.suspect import Suspect
from bixi_dispatch_agents.ports.anomaly_read_error import AnomalyReadError
from bixi_dispatch_agents.ports.chat_model import ChatModel
from bixi_dispatch_agents.ports.model_unavailable_error import ModelUnavailableError
from bixi_dispatch_agents.services.model_asker import ModelAsker
from bixi_dispatch_agents.services.station_tools import DEFINITIONS, REPORT_TOOL, StationTools
from bixi_dispatch_agents.services.tool_validator import ToolValidator

logger = logging.getLogger(__name__)

# Tool results are cut to this many characters, so a long history cannot fill the context.
MAX_RESULT_CHARS = 2000
MAX_REASON_CHARS = 300

SYSTEM_PROMPT = (
    "You check one BIXI bike-share station in Montreal that simple rules flagged as possibly "
    "broken rather than just quiet. Use the tools to look at its status history, its demand "
    "forecast, current alerts and its neighbours. Then call report_anomaly exactly once. "
    "Use kind normal if the station looks healthy. Otherwise use stuck_report if it stopped "
    "reporting, no_activity if it reports but nothing changes while demand is expected, or "
    "alert if a BIXI alert explains it. Give one sentence of evidence as the reason."
)
NUDGE = "Call one of the tools, or finish with report_anomaly."


class AnomalyInvestigator:
    """Lets a model call read-only tools until it reports, trying the next model if one fails."""

    def __init__(
        self, max_steps: int, clock: Callable[[], datetime] = lambda: datetime.now(UTC)
    ) -> None:
        """Set the step limit.

        Args:
            max_steps: Most model requests per suspect.
            clock: Current UTC time, stamped on each verdict.
        """
        self._max_steps = max_steps
        self._clock = clock
        self._validator = ToolValidator(DEFINITIONS)

    def investigate(
        self,
        suspect: Suspect,
        tools: StationTools,
        models: Sequence[tuple[str, ChatModel]],
    ) -> Investigation:
        """Reach a verdict on one suspect, trying each model in order until one answers.

        Args:
            suspect: The station and the rule that flagged it.
            tools: The cycle's read-only tools.
            models: Each model to try, as its label and its client, best first.

        Returns:
            The first answering model's verdict, or the rule's own verdict if no model
            answers, or the one that answers runs out of steps.
        """
        result = Investigation(self._by_rules(suspect, ""), model_unavailable=True)
        for label, model in models:
            if self._ask(suspect, tools, label, model, result):
                result.model_unavailable = False
                return result
            result.failed_models.append(label)
        return result

    def _ask(
        self,
        suspect: Suspect,
        tools: StationTools,
        label: str,
        model: ChatModel,
        result: Investigation,
    ) -> bool:
        """Run the tool-use loop on one model, adding its cost and verdict to the result.

        Args:
            suspect: The station and the rule that flagged it.
            tools: The cycle's read-only tools.
            label: Name of the model and where it runs.
            model: The model's client.
            result: Updated in place.

        Returns:
            Whether the model answered, with a verdict or by running out of steps. False
            means it could not be reached, so the next model should be tried.
        """
        messages: list[dict[str, Any]] = [
            {"role": "system", "content": SYSTEM_PROMPT},
            {
                "role": "user",
                "content": json.dumps(self._briefing(suspect, tools), ensure_ascii=False),
            },
        ]
        for _ in range(self._max_steps):
            try:
                reply = model.chat(messages, DEFINITIONS)
            except ModelUnavailableError as error:
                logger.warning(
                    "Model %s unavailable for %s: %s", label, suspect.station.station_id, error
                )
                return False
            result.model_requests.append((label, reply.latency_ms))
            result.prompt_tokens += reply.prompt_tokens
            result.completion_tokens += reply.completion_tokens
            messages.append(
                {
                    "role": "assistant",
                    "content": reply.content,
                    "tool_calls": [
                        {
                            "id": c.call_id,
                            "type": "function",
                            "function": {"name": c.name, "arguments": c.arguments},
                        }
                        for c in reply.tool_calls
                    ],
                }
            )
            if not reply.tool_calls:
                messages.append({"role": "user", "content": NUDGE})
                continue
            for call in reply.tool_calls:
                result.tool_calls += 1
                try:
                    arguments = self._validator.parse(call)
                    if call.name == REPORT_TOOL:
                        result.report = AnomalyReport(
                            station_id=suspect.station.station_id,
                            kind=arguments["kind"],
                            reason=ModelAsker.unescape(arguments["reason"]).strip()[
                                :MAX_REASON_CHARS
                            ],
                            llm=True,
                            detected_at=self._clock(),
                            model=label,
                        )
                        return True
                    content = json.dumps(tools.run(call.name, arguments), ensure_ascii=False)[
                        :MAX_RESULT_CHARS
                    ]
                # A bad call or a failed read goes back to the model as a tool error.
                except (ValueError, AnomalyReadError) as error:
                    result.tool_errors += 1
                    content = json.dumps({"error": str(error)})
                messages.append(
                    {
                        "role": "tool",
                        "tool_name": call.name,
                        "tool_call_id": call.call_id,
                        "content": content,
                    }
                )
        result.report = self._by_rules(suspect, "The model gave no verdict, so the rule did. ")
        result.no_verdict = True
        return True

    def _by_rules(self, suspect: Suspect, prefix: str) -> AnomalyReport:
        """Report the suspect as the rule saw it.

        Args:
            suspect: The station and the rule that flagged it.
            prefix: Text put before the rule's own detail.

        Returns:
            The verdict, marked as not from the model.
        """
        return AnomalyReport(
            station_id=suspect.station.station_id,
            kind=suspect.rule,
            reason=prefix + suspect.detail,
            llm=False,
            detected_at=self._clock(),
        )

    @staticmethod
    def _briefing(suspect: Suspect, tools: StationTools) -> dict[str, Any]:
        """Describe the suspect for the model's first message.

        Args:
            suspect: The station and the rule that flagged it.
            tools: Gives the station's current state.

        Returns:
            The station's state, the rule that flagged it and what it saw.
        """
        return {
            "station": tools.summary(suspect.station.station_id),
            "flagged_by_rule": suspect.rule,
            "rule_saw": suspect.detail,
        }
