"""Composition root that runs the pipeline, then prints and saves its report."""

import json
import logging
import os
from datetime import UTC, datetime

from bixi_pipeline.adapters.gbfs_station_source import GbfsStationSource
from bixi_pipeline.jobs.load_run import run_load
from bixi_pipeline.settings import PipelineSettings


def main() -> None:
    """Load settings from the environment, run the pipeline and report the result."""
    logging.basicConfig(level="INFO", format="%(asctime)s %(levelname)s %(name)s %(message)s")
    settings = PipelineSettings.from_env(os.environ)
    report = run_load(settings, GbfsStationSource(settings.gbfs_data_dir))
    text = json.dumps({"deployment": settings.deployment, **report.to_dict()}, indent=2)
    print(text)
    if settings.results_dir is not None:
        stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
        folder = settings.results_dir / "task-1"
        folder.mkdir(parents=True, exist_ok=True)
        (folder / f"trip-load-{stamp}.json").write_text(text + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
