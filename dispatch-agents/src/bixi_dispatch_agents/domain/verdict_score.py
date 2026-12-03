"""How one source of verdicts did against BIXI's own later flags."""

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class VerdictScore:
    """Counts of verdicts against the answer key, for one model or for the rules alone.

    Attributes:
        source: The model, or "rules" for flagging every suspect.
        decided: Suspects it gave a verdict on.
        unknown_called: Called an anomaly, but the station sent nothing more and got no flag,
            so the answer key cannot tell.
        unknown_cleared: Called normal, with no answer for the same reason.
        true_positives: Called an anomaly, and BIXI flagged the station later.
        false_positives: Called an anomaly, and BIXI did not.
        false_negatives: Called normal, and BIXI flagged the station later.
        true_negatives: Called normal, and BIXI did not.
    """

    source: str
    decided: int
    unknown_called: int
    unknown_cleared: int
    true_positives: int
    false_positives: int
    false_negatives: int
    true_negatives: int

    def to_dict(self) -> dict[str, Any]:
        """Convert the score to JSON-compatible values.

        Returns:
            The counts with precision and recall, which are None with nothing to divide by.
        """
        called = self.true_positives + self.false_positives
        flagged = self.true_positives + self.false_negatives
        return {
            "source": self.source,
            "decided": self.decided,
            "unknown_called": self.unknown_called,
            "unknown_cleared": self.unknown_cleared,
            "true_positives": self.true_positives,
            "false_positives": self.false_positives,
            "false_negatives": self.false_negatives,
            "true_negatives": self.true_negatives,
            "precision": round(self.true_positives / called, 4) if called else None,
            "recall": round(self.true_positives / flagged, 4) if flagged else None,
        }
