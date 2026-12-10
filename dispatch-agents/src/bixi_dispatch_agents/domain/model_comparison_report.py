"""The report of one model comparison."""

import json
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from bixi_dispatch_agents.domain.model_result import ModelResult
from bixi_dispatch_agents.domain.suspect import NORMAL, Suspect


@dataclass(frozen=True)
class ModelComparisonReport:
    """Each model's speed, cost and reliability on the same suspects, and how they agree.

    Agreement is only a hint at quality: a model that agrees with the others may be wrong
    with them, so the anomalies still need checking by hand for precision.

    Attributes:
        deployment: Where the cluster runs, one device or laptops.
        generated_at: UTC time the report was written.
        level: Consistency level the state was read at.
        suspects: The suspects every model was asked about.
        results: Each model's result.
        started_at: UTC time the suspects were sensed, before any model was asked, or None.
    """

    deployment: str
    generated_at: datetime
    level: str
    suspects: Sequence[Suspect]
    results: Sequence[ModelResult]
    started_at: datetime | None = None

    def to_dict(self) -> dict[str, Any]:
        """Convert the report to JSON-compatible values.

        For each model it adds the share of suspects where it agrees with the majority of
        models that decided: on whether the station is an anomaly at all, and on the exact
        kind. It also adds the share where its kind is the rule's.

        Returns:
            The report.
        """
        kinds = [result.kinds() for result in self.results]
        anomalies = [[None if k is None else k != NORMAL for k in own] for own in kinds]
        majority = _majorities(kinds, len(self.suspects))
        anomaly_majority = _majorities(anomalies, len(self.suspects))
        models = []
        for result, own, flags in zip(self.results, kinds, anomalies, strict=True):
            entry = result.to_dict()
            pairs = [(k, majority[i]) for i, k in enumerate(own) if k is not None]
            calls = [(f, anomaly_majority[i]) for i, f in enumerate(flags) if f is not None]
            rules = [(k, self.suspects[i].rule) for i, k in enumerate(own) if k is not None]
            entry["agrees_on_anomaly"] = _share(sum(1 for f, m in calls if f == m), calls)
            entry["agrees_on_kind"] = _share(sum(1 for k, m in pairs if k == m), pairs)
            entry["confirms_rule"] = _share(sum(1 for k, r in rules if k == r), rules)
            models.append(entry)
        return {
            "deployment": self.deployment,
            "generated_at": self.generated_at.isoformat(),
            "started_at": None if self.started_at is None else self.started_at.isoformat(),
            "level": self.level,
            "suspects": [
                {"station_id": s.station.station_id, "name": s.station.name, "rule": s.rule}
                for s in self.suspects
            ],
            "models": models,
            "note": "Agreement is not precision. Check a sample of anomalies by hand.",
        }

    def write(self, results_dir: Path) -> Path:
        """Write the report as model-compare-<UTC stamp>.json.

        Args:
            results_dir: Directory to write to.

        Returns:
            The path written.
        """
        results_dir.mkdir(parents=True, exist_ok=True)
        path = results_dir / f"model-compare-{self.generated_at.strftime('%Y%m%dT%H%M%SZ')}.json"
        path.write_text(json.dumps(self.to_dict(), indent=2) + "\n", encoding="utf-8")
        return path


def _majorities(answers: Sequence[Sequence[Any]], suspects: int) -> list[Any]:
    """Find the most common answer per suspect among the models that gave one.

    Args:
        answers: Each model's answer per suspect, None where it gave none.
        suspects: Number of suspects.

    Returns:
        The majority answer per suspect, or None where no model answered.
    """
    majority = []
    for index in range(suspects):
        votes = Counter(a[index] for a in answers if index < len(a) and a[index] is not None)
        majority.append(votes.most_common(1)[0][0] if votes else None)
    return majority


def _share(count: int, items: Sequence[Any]) -> float | None:
    """Divide a count by the number of items.

    Args:
        count: Matching items.
        items: All items.

    Returns:
        The share, or None if there are no items.
    """
    return None if not items else round(count / len(items), 3)
