"""Coordinating a full training and forecasting run from the driver."""

import logging
import threading
import time
from datetime import datetime

import lightgbm as lgb
import numpy as np
import ray
from ray.actor import ActorHandle
from ray.train import FailureConfig, RunConfig, ScalingConfig
from ray.train.lightgbm import LightGBMTrainer
from ray.util.scheduling_strategies import NodeAffinitySchedulingStrategy

import bixi_forecasting
from bixi_forecasting.adapters.cassandra_forecast_writer import CassandraForecastWriter
from bixi_forecasting.adapters.cassandra_history_reader import CassandraHistoryReader
from bixi_forecasting.adapters.cassandra_progress_reporter import CassandraProgressReporter
from bixi_forecasting.adapters.cassandra_session import open_session
from bixi_forecasting.domain.accuracy import Accuracy
from bixi_forecasting.domain.group_result import GroupResult
from bixi_forecasting.domain.labelled_rows import LabelledRows
from bixi_forecasting.domain.target_result import LIGHTGBM, TargetResult
from bixi_forecasting.domain.training_report import TrainingReport
from bixi_forecasting.jobs.checkpoint_store import CheckpointStore
from bixi_forecasting.jobs.remote_tasks import read_group
from bixi_forecasting.jobs.train_loop import train_per_worker
from bixi_forecasting.ports.forecast_writer import ForecastWriter
from bixi_forecasting.ports.history_source import HistorySource
from bixi_forecasting.services.feature_building import AVERAGE_COLUMNS, TARGETS
from bixi_forecasting.services.forecast_building import (
    forecast_calendar,
    forecast_features,
    forecast_rows,
    ranges_calendar,
)
from bixi_forecasting.services.training_progress import TrainingProgress
from bixi_forecasting.settings import ForecastSettings

logger = logging.getLogger(__name__)


def _cpu_nodes() -> int:
    """Count the alive Ray nodes that can run work.

    Returns:
        The number of nodes with CPUs.
    """
    return sum(1 for node in ray.nodes() if node["Alive"] and node["Resources"].get("CPU", 0) > 0)


def _worker_resources(settings: ForecastSettings) -> dict[str, float]:
    """Build the resources each training worker reserves.

    Args:
        settings: The run's settings.

    Returns:
        The CPUs, and the memory when one is set, so nodes with less memory get no worker.
    """
    resources: dict[str, float] = {"CPU": settings.cpus_per_worker}
    if settings.worker_memory_bytes:
        resources["memory"] = settings.worker_memory_bytes
    return resources


def _train(
    settings: ForecastSettings,
    target: str,
    shards: list[list[ray.ObjectRef]],
    store: ActorHandle,
    started_at: datetime,
    progress: TrainingProgress,
) -> tuple[lgb.Booster, float, int]:
    """Train one shared model across the Ray Train workers.

    Args:
        settings: The run's settings.
        target: "departures" or "arrivals".
        shards: For each worker rank, references to its parts of the training rows.
        store: The checkpoint store actor.
        started_at: When the run started, used to name the Ray Train run.
        progress: Where the rounds done, the restarts and the Ray nodes alive are published
            while training runs.

    Returns:
        The final model, the training time in seconds, and how often the group started.
    """
    trainer = LightGBMTrainer(
        train_per_worker,
        train_loop_config={
            "target": target,
            "target_index": TARGETS.index(target),
            "shards": shards,
            "store": store,
            "rounds": settings.boost_rounds,
            "checkpoint_every": settings.checkpoint_every,
            "progress_every": settings.progress_every,
            "threads": settings.cpus_per_worker,
            "listen_port": settings.listen_port,
            "listen_ports": settings.listen_ports,
        },
        scaling_config=ScalingConfig(
            num_workers=settings.train_workers,
            resources_per_worker=_worker_resources(settings),
            # Spreading puts the workers on different nodes, so the data really is split.
            placement_strategy="SPREAD",
        ),
        run_config=RunConfig(
            name=f"bixi-demand-{target}-{started_at:%Y%m%dT%H%M%SZ}",
            # A lost worker fails the group, and Ray Train restarts it from the latest checkpoint.
            failure_config=FailureConfig(max_failures=settings.max_failures),
        ),
    )
    progress.start_target(target)
    stop = threading.Event()
    watcher = threading.Thread(
        target=_watch, args=(target, store, progress, stop, settings.progress_seconds)
    )
    watcher.start()
    began = time.monotonic()
    try:
        trainer.fit()
    finally:
        stop.set()
        watcher.join()
    seconds = time.monotonic() - began
    text, _ = ray.get(store.latest.remote(target))
    return lgb.Booster(model_str=text), seconds, ray.get(store.attempts.remote(target))


def _watch(
    target: str,
    store: ActorHandle,
    progress: TrainingProgress,
    stop: threading.Event,
    interval_seconds: int,
) -> None:
    """Publish the rounds done, the worker group starts and the Ray nodes alive until stopped.

    Args:
        target: The target being trained.
        store: The checkpoint store actor, which holds the rounds reported by rank 0.
        progress: Where the state is published.
        stop: Set when training ends.
        interval_seconds: Time between two publications.
    """
    while not stop.wait(interval_seconds):
        try:
            rounds, attempts = ray.get(store.progress.remote(target), timeout=interval_seconds)
            progress.update(rounds_done=rounds, attempts=attempts, ray_nodes=_cpu_nodes())
        # Progress is only for display, so a failed poll is logged and tried again.
        except Exception as error:
            logger.warning("Could not read training progress: %s", error)


def _evaluate(
    target: str,
    booster: lgb.Booster,
    test: LabelledRows,
    test_stored: np.ndarray,
    seconds: float,
    attempts: int,
) -> TargetResult:
    """Compare the model with both averages on the test period.

    Args:
        target: "departures" or "arrivals".
        booster: The trained model.
        test: The test rows.
        test_stored: The station_hourly_demand averages for each test row.
        seconds: Training time.
        attempts: Times the worker group started.

    Returns:
        The target's result.
    """
    index = TARGETS.index(target)
    actual = test.labels[:, index]
    return TargetResult(
        target=target,
        lightgbm=Accuracy.between(actual, booster.predict(test.features)),
        baseline=Accuracy.between(actual, test.features[:, AVERAGE_COLUMNS[index]]),
        stored_baseline=Accuracy.between(actual, test_stored[:, index]),
        training_seconds=seconds,
        attempts=attempts,
        boost_rounds=booster.current_iteration(),
    )


def run_training(settings: ForecastSettings, now: datetime) -> TrainingReport:
    """Read, train, evaluate and forecast across the Ray cluster, publishing progress.

    Args:
        settings: The run's settings.
        now: The current moment in UTC, used for the default forecast window.

    Returns:
        The run's report.
    """
    with open_session(settings.cassandra) as session:
        progress = TrainingProgress(
            CassandraProgressReporter(session),
            TARGETS,
            settings.boost_rounds,
            settings.train_workers,
            now,
        )
        progress.update()
        try:
            report = _run(settings, now, progress)
        except BaseException as error:
            progress.update(stage="failed", error=f"{type(error).__name__}: {error}"[:200])
            raise
        progress.update(
            stage="done",
            target=None,
            forecast_rows=report.forecast_rows,
            elapsed_seconds=round(report.elapsed_seconds, 1),
        )
        return report


def _run(settings: ForecastSettings, now: datetime, progress: TrainingProgress) -> TrainingReport:
    """Read, train, evaluate and forecast across the Ray cluster.

    Args:
        settings: The run's settings.
        now: The current moment in UTC, used for the default forecast window.
        progress: Where each stage is published.

    Returns:
        The run's report.

    Raises:
        ValueError: If there are no hourly counts or no test rows.
    """
    started = time.monotonic()
    with open_session(settings.cassandra) as session:
        source: HistorySource = CassandraHistoryReader(session, settings.cassandra.concurrency)
        station_ids = source.station_ids()
    if not station_ids:
        raise ValueError("station_hourly_counts has no stations")
    stations = [(station_id, index) for index, station_id in enumerate(station_ids)]
    groups = [stations[i :: settings.read_tasks] for i in range(settings.read_tasks)]
    groups = [group for group in groups if group]

    # Sending the package with the job means workers never need an image rebuild for code changes.
    ray.init(runtime_env={"py_modules": [bixi_forecasting]})
    ray_nodes = _cpu_nodes()
    progress.update(stations=len(stations), ray_nodes=ray_nodes)
    parts = settings.train_workers
    logger.info("Reading %d stations in %d tasks", len(stations), len(groups))
    read_began = time.monotonic()
    refs = [
        read_group.options(num_returns=parts + 1).remote(
            group, settings.cassandra, settings.split, parts
        )
        for group in groups
    ]
    results: list[GroupResult] = ray.get([group_refs[0] for group_refs in refs])
    read_seconds = time.monotonic() - read_began
    test = LabelledRows.concat([result.test for result in results])
    if len(test) == 0:
        raise ValueError("the test period has no rows")
    averages = {k: v for result in results for k, v in result.averages.items()}
    test_stored = np.concatenate([result.test_stored for result in results])
    shards = [[group_refs[rank + 1] for group_refs in refs] for rank in range(parts)]

    # The store lives on the driver's node, which the run cannot outlive anyway.
    store = (
        ray.remote(CheckpointStore)
        .options(
            num_cpus=0,
            scheduling_strategy=NodeAffinitySchedulingStrategy(
                ray.get_runtime_context().get_node_id(), soft=False
            ),
        )
        .remote()
    )
    target_results = []
    # Chosen ranges, such as the replayed windows, keep the rows written to the hours read.
    window = (
        ranges_calendar(settings.ranges)
        if settings.ranges
        else forecast_calendar(now, settings.window_start, settings.window_hours)
    )
    window_features = forecast_features(window, stations, averages)
    predictions: dict[str, np.ndarray] = {}
    for target in TARGETS:
        logger.info("Training %s with %d workers", target, parts)
        booster, seconds, attempts = _train(settings, target, shards, store, now, progress)
        result = _evaluate(target, booster, test, test_stored, seconds, attempts)
        logger.info("%s: %s", target, result.to_dict())
        progress.finish_target(result)
        target_results.append(result)
        # Forecasts use whichever model did better on the test period.
        if result.winner == LIGHTGBM:
            predictions[target] = booster.predict(window_features)
        else:
            predictions[target] = window_features[:, AVERAGE_COLUMNS[TARGETS.index(target)]]

    progress.update(stage="forecasting")
    rows = forecast_rows(window, stations, predictions["departures"], predictions["arrivals"])
    with open_session(settings.cassandra) as session:
        writer: ForecastWriter = CassandraForecastWriter(
            session,
            settings.write_concurrency,
            settings.write_batch_rows,
            settings.write_retries,
        )
        written = writer.write(rows)
    logger.info("Wrote %d forecast rows", written)
    return TrainingReport(
        started_at=now,
        deployment=settings.deployment,
        ray_nodes=ray_nodes,
        train_workers=parts,
        cpus_per_worker=settings.cpus_per_worker,
        stations=len(stations),
        count_rows=sum(result.count_rows for result in results),
        demand_rows=sum(result.demand_rows for result in results),
        train_rows=sum(result.train_rows for result in results),
        test_rows=len(test),
        split=settings.split,
        targets=target_results,
        read_seconds=read_seconds,
        forecast_start=int(window.hours[0]),
        forecast_hours=len(window),
        forecast_rows=written,
        elapsed_seconds=time.monotonic() - started,
    )
