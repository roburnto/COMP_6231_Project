"""The model's answer on how early one zone should act."""

from dataclasses import dataclass
from datetime import datetime

from bixi_dispatch_agents.domain.model_choice import ModelChoice


@dataclass
class ZoneAdvice:
    """The level chosen for a zone, kept for an hour whatever the anomaly.

    Attributes:
        asked_at: When the model was asked.
        done: Whether it has answered.
        choice: Its choice, or None if it declined or has not answered.
    """

    asked_at: datetime
    done: bool = False
    choice: ModelChoice | None = None
