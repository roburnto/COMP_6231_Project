"""The report of judging anomaly verdicts against BIXI's own later flags."""

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from bixi_dispatch_agents.domain.station_outcome import StationOutcome
from bixi_dispatch_agents.domain.verdict_score import VerdictScore

LIMITATIONS = (
    "BIXI's flags are an answer key for stations it takes out of service, not for every "
    "problem: a station that stops reporting sends no later flag, so such suspects are counted "
    "as unknown and left out of precision and recall. In winter BIXI removes stations for the "
    "season, which looks the same as a fault. The system_alerts table keeps only the newest "
    "snapshot, so an alert that started and ended before the judge ran is missed. Compare "
    "precision with the base rate of flags among stations that were not suspects. With few "
    "suspects the counts are small."
)


@dataclass(frozen=True)
class AnomalyJudgeReport:
    """Scores per model and for the rules, the base rate, and each suspect's outcome.

    Attributes:
        deployment: Where the cluster runs, one device or laptops.
        generated_at: UTC time the report was written.
        source_report: File name of the model-compare report judged.
        verdicts_at: UTC time of the verdicts, from that report.
        window_hours: Hours after the verdicts in which a flag counts.
        scores: The rules' score, then each model's.
        base_rate: Flags among stations that were not suspects.
        suspects: Each suspect, with its rule.
        outcomes: BIXI's signals for each suspect, by station ID.
        verdicts: Each model's verdict kind for each suspect, by model then station ID.
    """

    deployment: str
    generated_at: datetime
    source_report: str
    verdicts_at: datetime
    window_hours: int
    scores: Sequence[VerdictScore]
    base_rate: Mapping[str, Any]
    suspects: Sequence[Mapping[str, Any]]
    outcomes: Mapping[str, StationOutcome]
    verdicts: Mapping[str, Mapping[str, str]]

    def to_dict(self) -> dict[str, Any]:
        """Convert the report to JSON-compatible values.

        Returns:
            The report, with times in ISO 8601 format.
        """
        return {
            "deployment": self.deployment,
            "generated_at": self.generated_at.isoformat(),
            "source_report": self.source_report,
            "verdicts_at": self.verdicts_at.isoformat(),
            "window_hours": self.window_hours,
            "scores": [score.to_dict() for score in self.scores],
            "base_rate": dict(self.base_rate),
            "suspects": [
                {
                    "station_id": suspect["station_id"],
                    "name": suspect.get("name"),
                    "rule": suspect.get("rule"),
                    "flagged_before": self.outcomes[suspect["station_id"]].flagged_before,
                    "newly_flagged": self.outcomes[suspect["station_id"]].newly_flagged,
                    "answer": self.outcomes[suspect["station_id"]].known,
                    "reported_after": self.outcomes[suspect["station_id"]].reported_after,
                    "flags": list(self.outcomes[suspect["station_id"]].flags),
                    "verdicts": {
                        model: kinds.get(suspect["station_id"])
                        for model, kinds in self.verdicts.items()
                    },
                }
                for suspect in self.suspects
            ],
            "limitations": LIMITATIONS,
        }

    def write(self, results_dir: Path) -> Path:
        """Write the report as anomaly-judge-<UTC stamp>.json.

        Args:
            results_dir: Directory to write to.

        Returns:
            The path written.
        """
        results_dir.mkdir(parents=True, exist_ok=True)
        path = results_dir / f"anomaly-judge-{self.generated_at.strftime('%Y%m%dT%H%M%SZ')}.json"
        path.write_text(json.dumps(self.to_dict(), indent=2) + "\n", encoding="utf-8")
        return path
