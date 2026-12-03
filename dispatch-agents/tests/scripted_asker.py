"""A structured-answer asker that replies from a script."""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class Answer:
    """A checked answer.

    Attributes:
        data: The answer.
        model: Label of the model.
    """

    data: Mapping[str, Any]
    model: str


class ScriptedAsker:
    """Returns scripted answers in turn, None meaning no model answered.

    Attributes:
        answers: One entry per question.
        asked: The task and facts of each question.
    """

    def __init__(self, *answers: Mapping[str, Any] | None) -> None:
        """Initialize the asker.

        Args:
            *answers: The answers, as data, or None.
        """
        self.answers = list(answers)
        self.asked: list[tuple[str, Mapping[str, Any]]] = []

    def ask(
        self,
        task: str,
        instructions: str,
        facts: Mapping[str, Any],
        schema: Mapping[str, Any],
    ) -> Answer | None:
        """Return the next scripted answer."""
        self.asked.append((task, facts))
        data = self.answers.pop(0)
        return None if data is None else Answer(data, "gemini via openrouter.ai")
