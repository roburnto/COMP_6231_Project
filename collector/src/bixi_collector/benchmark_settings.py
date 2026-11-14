"""Runtime settings for the consistency benchmark."""

from collections.abc import Mapping
from dataclasses import dataclass

from bixi_collector.env_values import positive_int


@dataclass(frozen=True)
class BenchmarkSettings:
    """How many requests the benchmark sends.

    Attributes:
        requests: Writes, and then reads, sent at each consistency level.
        warmup: Untimed writes sent first, so connections and caches are ready.
    """

    requests: int
    warmup: int

    @classmethod
    def from_env(cls, env: Mapping[str, str]) -> "BenchmarkSettings":
        """Build settings from environment variables, applying defaults.

        Args:
            env: Environment variables to read from.

        Returns:
            The loaded settings.

        Raises:
            ValueError: If a value is not a positive integer.
        """
        return cls(
            requests=positive_int(env, "BENCHMARK_REQUESTS", 2000),
            warmup=positive_int(env, "BENCHMARK_WARMUP", 200),
        )
