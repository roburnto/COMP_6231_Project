"""Runtime settings for the pipeline."""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from bixi_pipeline.domain.cassandra_config import CassandraConfig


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


@dataclass(frozen=True)
class PipelineSettings:
    """Configuration for one pipeline run.

    Attributes:
        cassandra: How tasks connect to Cassandra.
        trip_data_dir: Directory holding the trip CSVs, the same on every worker.
        gbfs_data_dir: Directory holding recorded GBFS snapshots.
        chunk_bytes: Size of each CSV byte range.
        partitions: Number of reduce tasks.
        trip_write_years: Years that write individual trip rows.
        max_chunks_per_file: If set, process only this many chunks of each file.
        demand_start: First local date included in average demand.
        demand_end: First local date excluded from average demand.
        deployment: Where the run happens, either one-device or laptops.
        results_dir: Directory for run reports, or None to only print them.
    """

    cassandra: CassandraConfig
    trip_data_dir: Path
    gbfs_data_dir: Path
    chunk_bytes: int
    partitions: int
    trip_write_years: frozenset[int]
    max_chunks_per_file: int | None
    demand_start: date
    demand_end: date
    deployment: str
    results_dir: Path | None

    @classmethod
    def from_env(cls, env: Mapping[str, str]) -> "PipelineSettings":
        """Build settings from environment variables.

        Args:
            env: Environment variables to read from.

        Returns:
            The loaded settings.

        Raises:
            KeyError: If a required variable is missing.
            ValueError: If a value is invalid.
        """
        years = env.get("PIPELINE_TRIP_WRITE_YEARS", "2026")
        max_chunks = env.get("PIPELINE_MAX_CHUNKS_PER_FILE")
        demand_start = date.fromisoformat(env.get("PIPELINE_DEMAND_START", "2025-01-01"))
        demand_end = date.fromisoformat(env.get("PIPELINE_DEMAND_END", "2026-08-01"))
        if demand_end <= demand_start:
            raise ValueError("PIPELINE_DEMAND_END must be after PIPELINE_DEMAND_START")
        deployment = env.get("BIXI_DEPLOYMENT", "one-device")
        if deployment not in ("one-device", "laptops"):
            raise ValueError(f"BIXI_DEPLOYMENT must be one-device or laptops, got {deployment}")
        results_dir = env.get("RESULTS_DIR")
        return cls(
            cassandra=CassandraConfig(
                contact_points=tuple(env["CASSANDRA_CONTACT_POINTS"].split(",")),
                local_dc=env["CASSANDRA_LOCAL_DC"],
                keyspace=env["CASSANDRA_KEYSPACE"],
                concurrency=_positive_int(env, "PIPELINE_WRITE_CONCURRENCY", 32),
            ),
            trip_data_dir=Path(env["TRIP_DATA_DIR"]),
            gbfs_data_dir=Path(env["GBFS_DATA_DIR"]),
            chunk_bytes=_positive_int(env, "PIPELINE_CHUNK_BYTES", 67_108_864),
            partitions=_positive_int(env, "PIPELINE_PARTITIONS", 16),
            trip_write_years=frozenset(int(y) for y in years.split(",") if y.strip()),
            max_chunks_per_file=(
                _positive_int(env, "PIPELINE_MAX_CHUNKS_PER_FILE", 1) if max_chunks else None
            ),
            demand_start=demand_start,
            demand_end=demand_end,
            deployment=deployment,
            results_dir=Path(results_dir) if results_dir else None,
        )
