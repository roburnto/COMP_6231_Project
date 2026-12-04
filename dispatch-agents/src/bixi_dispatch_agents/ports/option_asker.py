"""Port for asking a model to pick one of a few options, with the shared guardrails."""

from collections.abc import Mapping, Sequence
from typing import Any, Protocol

from bixi_dispatch_agents.domain.model_choice import ModelChoice
from bixi_dispatch_agents.domain.model_option import ModelOption


class OptionAsker(Protocol):
    """The part of the shared model client that asks for one option out of a list."""

    def choose(
        self,
        task: str,
        instructions: str,
        facts: Mapping[str, Any],
        options: Sequence[ModelOption],
    ) -> ModelChoice | None:
        """Ask the model to pick one option.

        Args:
            task: What the choice is for.
            instructions: What the model decides.
            facts: Facts it decides on.
            options: The options.

        Returns:
            The choice, or None if the rules decide.
        """
        ...
