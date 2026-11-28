"""The tool-use loop in which the local model investigates one suspect station."""

import json
import logging
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from bixi_dispatch_agents.domain.anomaly_report import AnomalyReport
from bixi_dispatch_agents.domain.investigation import Investigation
from bixi_dispatch_agents.domain.suspect import Suspect
from bixi_dispatch_agents.ports.anomaly_read_error import AnomalyReadError
from bixi_dispatch_agents.ports.chat_model import ChatModel
from bixi_dispatch_agents.ports.model_unavailable_error import ModelUnavailableError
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
    """Lets the model call read-only tools until it reports, or decides by rules alone."""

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
        self, suspect: Suspect, tools: StationTools, model: ChatModel | None
    ) -> Investigation:
        """Reach a verdict on one suspect.

        Args:
            suspect: The station and the rule that flagged it.
            tools: The cycle's read-only tools.
            model: The local model, or None if none is reachable.

        Returns:
            The model's verdict, or the rule's own verdict if there is no model, it fails,
            or it runs out of steps.
        """
        if model is None:
            return Investigation(self._by_rules(suspect, ""), model_unavailable=True)
        result = Investigation(self._by_rules(suspect, ""))
        messages: list[dict[str, Any]] = [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": json.dumps(self._briefing(suspect, tools))},
        ]
        for _ in range(self._max_steps):
            try:
                reply = model.chat(messages, DEFINITIONS)
            except ModelUnavailableError as error:
                logger.warning("Model unavailable for %s: %s", suspect.station.station_id, error)
                result.report = self._by_rules(suspect, "")
                result.model_unavailable = True
                return result
            result.model_ms.append(reply.latency_ms)
            result.prompt_tokens += reply.prompt_tokens
            result.completion_tokens += reply.completion_tokens
            messages.append(
                {
                    "role": "assistant",
                    "content": reply.content,
                    "tool_calls": [
                        {"function": {"name": c.name, "arguments": c.arguments}}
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
                            reason=arguments["reason"].strip()[:MAX_REASON_CHARS],
                            llm=True,
                            detected_at=self._clock(),
                        )
                        return result
                    content = json.dumps(tools.run(call.name, arguments))[:MAX_RESULT_CHARS]
                # A bad call or a failed read goes back to the model as a tool error.
                except (ValueError, AnomalyReadError) as error:
                    result.tool_errors += 1
                    content = json.dumps({"error": str(error)})
                messages.append({"role": "tool", "tool_name": call.name, "content": content})
        result.report = self._by_rules(suspect, "The model gave no verdict, so the rule did. ")
        result.no_verdict = True
        return result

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
