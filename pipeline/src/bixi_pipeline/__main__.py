"""Composition root that runs the pipeline and prints its report."""

import json
import logging
import os

from bixi_pipeline.adapters.gbfs_station_source import GbfsStationSource
from bixi_pipeline.jobs.load_run import run_load
from bixi_pipeline.settings import PipelineSettings


def main() -> None:
    """Load settings from the environment, run the pipeline and print the report."""
    logging.basicConfig(level="INFO", format="%(asctime)s %(levelname)s %(name)s %(message)s")
    settings = PipelineSettings.from_env(os.environ)
    report = run_load(settings, GbfsStationSource(settings.gbfs_data_dir))
    print(json.dumps(report.to_dict(), indent=2))


if __name__ == "__main__":
    main()
