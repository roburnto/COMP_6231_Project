"""Port for asking a model one structured question, with the shared guardrails."""

from collections.abc import Mapping
from typing import Any, Protocol

from bixi_dispatch_agents.ports.checked_answer import CheckedAnswer


class AnswerAsker(Protocol):
    """Asks the configured models in order, within the token budget and cost cap."""

    def ask(
        self,
        task: str,
        instructions: str,
        facts: Mapping[str, Any],
        schema: Mapping[str, Any],
    ) -> CheckedAnswer | None:
        """Ask for an answer that matches a JSON schema.

        Args:
            task: Name the call is counted under in the AI metrics.
            instructions: What the model is asked to do.
            facts: The data it decides from.
            schema: JSON schema of the answer.

        Returns:
            The answer, or None when no model gave a valid one, so the rules stand.
        """
        ...
