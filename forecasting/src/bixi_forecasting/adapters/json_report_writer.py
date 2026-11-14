"""Writing run reports to the results folder."""

import json
from datetime import datetime
from pathlib import Path
from typing import Any


class JsonReportWriter:
    """Writes one JSON file per run."""

    def __init__(self, results_dir: Path) -> None:
        """Initialize the writer.

        Args:
            results_dir: Folder for this task's results.
        """
        self._results_dir = results_dir

    def write(self, experiment: str, report: dict[str, Any], started_at: datetime) -> Path:
        """Write a report named after the experiment and its start time.

        Args:
            experiment: Name of the experiment, such as "training".
            report: The report's values.
            started_at: When the run started, in UTC.

        Returns:
            The path written.
        """
        self._results_dir.mkdir(parents=True, exist_ok=True)
        path = self._results_dir / f"{experiment}-{started_at:%Y%m%dT%H%M%SZ}.json"
        path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        return path
