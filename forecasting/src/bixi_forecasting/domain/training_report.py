"""The summary of a training run."""

from dataclasses import dataclass
from datetime import datetime
from typing import Any

from bixi_forecasting.domain.evaluation_split import EvaluationSplit
from bixi_forecasting.domain.target_result import TargetResult
from bixi_forecasting.services.montreal_time import utc_hour


@dataclass(frozen=True)
class TrainingReport:
    """Totals and metrics for a completed run.

    Attributes:
        started_at: When the run started, in UTC.
        deployment: "one-device" or "laptops".
        ray_nodes: Alive Ray nodes with CPUs when training started.
        train_workers: Ray Train workers that share each model.
        cpus_per_worker: CPUs reserved by each training worker.
        stations: Stations read and forecast.
        count_rows: Rows read from station_hourly_counts.
        demand_rows: Rows read from station_hourly_demand.
        train_rows: Training rows, including filled zero hours.
        test_rows: Test rows, including filled zero hours.
        split: The training and test periods.
        targets: One result per target.
        read_seconds: Wall-clock time of the parallel reads.
        forecast_start: First forecast hour, in epoch seconds.
        forecast_hours: Hours forecast for each station, which need not be consecutive.
        forecast_rows: Rows written to station_demand_forecast.
        elapsed_seconds: Wall-clock time of the whole run.
    """

    started_at: datetime
    deployment: str
    ray_nodes: int
    train_workers: int
    cpus_per_worker: int
    stations: int
    count_rows: int
    demand_rows: int
    train_rows: int
    test_rows: int
    split: EvaluationSplit
    targets: list[TargetResult]
    read_seconds: float
    forecast_start: int
    forecast_hours: int
    forecast_rows: int
    elapsed_seconds: float

    def to_dict(self) -> dict[str, Any]:
        """Convert the report to JSON-compatible values.

        Returns:
            The report.
        """
        return {
            "experiment": "training",
            "started_at": self.started_at.isoformat(),
            "deployment": self.deployment,
            "ray_nodes": self.ray_nodes,
            "train_workers": self.train_workers,
            "cpus_per_worker": self.cpus_per_worker,
            "stations": self.stations,
            "rows_read": {
                "station_hourly_counts": self.count_rows,
                "station_hourly_demand": self.demand_rows,
            },
            "train_rows": self.train_rows,
            "test_rows": self.test_rows,
            "split": {
                "train_start": utc_hour(self.split.train_start).isoformat(),
                "test_start": utc_hour(self.split.test_start).isoformat(),
                "test_end": utc_hour(self.split.test_end).isoformat(),
            },
            "targets": {result.target: result.to_dict() for result in self.targets},
            "read_seconds": round(self.read_seconds, 1),
            "training_seconds": round(sum(r.training_seconds for r in self.targets), 1),
            "forecast": {
                "start": utc_hour(self.forecast_start).isoformat(),
                "hours": self.forecast_hours,
                "rows_written": self.forecast_rows,
            },
            "elapsed_seconds": round(self.elapsed_seconds, 1),
        }
