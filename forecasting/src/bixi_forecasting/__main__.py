"""Composition root that runs training and forecasting and saves the report."""

import json
import logging
import os
from datetime import UTC, datetime

from bixi_forecasting.adapters.json_report_writer import JsonReportWriter
from bixi_forecasting.jobs.training_run import run_training
from bixi_forecasting.settings import ForecastSettings


def main() -> None:
    """Load settings from the environment, run the job, then save and print the report."""
    logging.basicConfig(level="INFO", format="%(asctime)s %(levelname)s %(name)s %(message)s")
    settings = ForecastSettings.from_env(os.environ)
    now = datetime.now(UTC).replace(microsecond=0)
    report = run_training(settings, now).to_dict()
    path = JsonReportWriter(settings.results_dir).write("training", report, now)
    print(json.dumps(report, indent=2))
    print(f"Report written to {path}")


if __name__ == "__main__":
    main()
