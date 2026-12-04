"""Runtime settings for forecasting."""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path

from bixi_forecasting.domain.cassandra_config import CassandraConfig
from bixi_forecasting.domain.evaluation_split import EvaluationSplit

DEPLOYMENTS = ("one-device", "laptops")


def _positive_int(env: Mapping[str, str], name: str, default: int) -> int:
    """Read a positive integer from the environment.

    Args:
        env: Environment variables to read from.
        name: Name of the variable.
        default: Value to use when the variable is not set.

    Returns:
        The parsed value.

    Raises:
        ValueError: If the value is not a positive integer.
    """
    value = int(env.get(name, str(default)))
    if value <= 0:
        raise ValueError(f"{name} must be positive, got {value}")
    return value


def _ranges(value: str) -> tuple[tuple[datetime, datetime], ...]:
    """Read forecast ranges such as 2026-08-18T06:00/2026-08-18T10:00,2026-08-20T06:00/...

    Args:
        value: Comma-separated ranges, each a start and an end joined by "/".

    Returns:
        The ranges, empty when the value is blank.

    Raises:
        ValueError: If a range is malformed or ends at or before its start.
    """
    ranges = []
    for part in filter(None, (piece.strip() for piece in value.split(","))):
        start, separator, end = part.partition("/")
        if not separator:
            raise ValueError(f"FORECAST_RANGES needs start/end, got {part}")
        first, last = datetime.fromisoformat(start), datetime.fromisoformat(end)
        if first.tzinfo or last.tzinfo:
            raise ValueError(
                f"FORECAST_RANGES takes Montreal local times with no offset, got {part}"
            )
        if last <= first:
            raise ValueError(f"FORECAST_RANGES has an empty range, {part}")
        ranges.append((first, last))
    return tuple(ranges)


@dataclass(frozen=True)
class ForecastSettings:
    """Configuration for one training and forecasting run.

    Attributes:
        cassandra: How tasks connect to Cassandra.
        split: The training and test periods.
        read_tasks: Ray tasks that read stations in parallel.
        train_workers: Ray Train workers that share each model.
        cpus_per_worker: CPUs each training worker reserves and uses.
        boost_rounds: Trees in each model.
        checkpoint_every: Rounds between checkpoints.
        progress_every: Rounds between progress reports for the demo console.
        progress_seconds: Seconds between progress writes to node_registry.
        listen_port: First fixed port for LightGBM's workers to talk on, or 0 to let Ray
            pick random ones.
        listen_ports: Ports from listen_port that LightGBM's workers may use.
        worker_memory_bytes: Memory each training worker reserves, or 0 for none. A node
            whose Ray worker has less memory gets no training worker.
        max_failures: Worker group failures tolerated before the run gives up.
        window_start: First forecast hour as Montreal local time, or None for now.
        window_hours: Hours to forecast for each station.
        ranges: Montreal local start and end of each range to forecast instead of the
            window, such as the replayed windows, or empty to use the window.
        write_batch_rows: Forecast rows sent to Cassandra before waiting for them.
        write_concurrency: Forecast writes in flight.
        write_retries: Times a batch's failed forecast writes are sent again.
        deployment: "one-device" or "laptops", recorded in the report.
        results_dir: Folder for the JSON report.
    """

    cassandra: CassandraConfig
    split: EvaluationSplit
    read_tasks: int
    train_workers: int
    cpus_per_worker: int
    boost_rounds: int
    checkpoint_every: int
    progress_every: int
    progress_seconds: int
    listen_port: int
    listen_ports: int
    worker_memory_bytes: int
    max_failures: int
    window_start: datetime | None
    window_hours: int
    ranges: tuple[tuple[datetime, datetime], ...]
    write_batch_rows: int
    write_concurrency: int
    write_retries: int
    deployment: str
    results_dir: Path

    @classmethod
    def from_env(cls, env: Mapping[str, str]) -> "ForecastSettings":
        """Build settings from environment variables.

        Args:
            env: Environment variables to read from.

        Returns:
            The loaded settings.

        Raises:
            KeyError: If a required variable is missing.
            ValueError: If a value is invalid.
        """
        deployment = env.get("BIXI_DEPLOYMENT", "one-device")
        if deployment not in DEPLOYMENTS:
            raise ValueError(f"BIXI_DEPLOYMENT must be one of {DEPLOYMENTS}, got {deployment}")
        max_failures = int(env.get("FORECAST_MAX_FAILURES", "3"))
        if max_failures < 0:
            raise ValueError(f"FORECAST_MAX_FAILURES must not be negative, got {max_failures}")
        write_retries = int(env.get("FORECAST_WRITE_RETRIES", "5"))
        if write_retries < 0:
            raise ValueError(f"FORECAST_WRITE_RETRIES must not be negative, got {write_retries}")
        window_start = env.get("FORECAST_WINDOW_START")
        return cls(
            cassandra=CassandraConfig(
                contact_points=tuple(env["CASSANDRA_CONTACT_POINTS"].split(",")),
                local_dc=env["CASSANDRA_LOCAL_DC"],
                keyspace=env["CASSANDRA_KEYSPACE"],
                concurrency=_positive_int(env, "FORECAST_CONCURRENCY", 32),
            ),
            split=EvaluationSplit.from_dates(
                date.fromisoformat(env.get("FORECAST_TRAIN_START", "2025-01-01")),
                date.fromisoformat(env.get("FORECAST_TEST_START", "2026-08-01")),
                date.fromisoformat(env.get("FORECAST_TEST_END", "2026-09-01")),
            ),
            read_tasks=_positive_int(env, "FORECAST_READ_TASKS", 16),
            train_workers=_positive_int(env, "FORECAST_TRAIN_WORKERS", 4),
            cpus_per_worker=_positive_int(env, "FORECAST_CPUS_PER_WORKER", 1),
            boost_rounds=_positive_int(env, "FORECAST_BOOST_ROUNDS", 200),
            checkpoint_every=_positive_int(env, "FORECAST_CHECKPOINT_EVERY", 20),
            progress_every=_positive_int(env, "FORECAST_PROGRESS_EVERY", 5),
            progress_seconds=_positive_int(env, "FORECAST_PROGRESS_SECONDS", 2),
            # Ports the tailnet allows, kept free of Ray's own worker range in node.yml.
            listen_port=int(env.get("FORECAST_LISTEN_PORT", "10030")),
            listen_ports=_positive_int(env, "FORECAST_LISTEN_PORTS", 2),
            worker_memory_bytes=int(env.get("FORECAST_WORKER_MEMORY_BYTES", "0")),
            max_failures=max_failures,
            window_start=datetime.fromisoformat(window_start) if window_start else None,
            window_hours=_positive_int(env, "FORECAST_WINDOW_HOURS", 24),
            ranges=_ranges(env.get("FORECAST_RANGES", "")),
            write_batch_rows=_positive_int(env, "FORECAST_WRITE_BATCH_ROWS", 2_000),
            write_concurrency=_positive_int(env, "FORECAST_WRITE_CONCURRENCY", 16),
            write_retries=write_retries,
            deployment=deployment,
            results_dir=Path(env.get("RESULTS_DIR", "results/task-3")),
        )
