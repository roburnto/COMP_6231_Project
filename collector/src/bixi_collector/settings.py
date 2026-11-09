"""Runtime settings for the collector."""

from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path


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
    raw = env.get(name, str(default))
    try:
        value = int(raw)
    except ValueError as error:
        raise ValueError(f"{name} must be an integer, got {raw!r}") from error
    if value <= 0:
        raise ValueError(f"{name} must be positive, got {value}")
    return value


@dataclass(frozen=True)
class Settings:
    """Configuration for one collector process.

    Attributes:
        manifest_url: URL of the GBFS manifest.
        language: Manifest language whose feeds are collected.
        output_dir: Directory that snapshots are stored in.
        min_poll_seconds: Shortest allowed delay between polls of a feed.
        http_timeout_seconds: Timeout for each HTTP request.
        backoff_base_seconds: Retry delay after the first failure.
        backoff_max_seconds: Longest allowed retry delay.
        max_response_bytes: Largest accepted feed response.
        user_agent: User-Agent header sent with each request.
        log_level: Name of the logging level.
    """

    manifest_url: str
    language: str
    output_dir: Path
    min_poll_seconds: int
    http_timeout_seconds: int
    backoff_base_seconds: int
    backoff_max_seconds: int
    max_response_bytes: int
    user_agent: str
    log_level: str

    @classmethod
    def from_env(cls, env: Mapping[str, str]) -> "Settings":
        """Build settings from environment variables, applying defaults.

        Args:
            env: Environment variables to read from.

        Returns:
            The loaded settings.

        Raises:
            ValueError: If a numeric setting is not a positive integer.
        """
        return cls(
            manifest_url=env.get(
                "GBFS_MANIFEST_URL",
                "https://gbfs.velobixi.com/gbfs/2-2/gbfs.json",
            ),
            language=env.get("GBFS_LANGUAGE", "en"),
            output_dir=Path(env.get("GBFS_OUTPUT_DIR", "/data/gbfs")),
            min_poll_seconds=_positive_int(env, "GBFS_MIN_POLL_SECONDS", 10),
            http_timeout_seconds=_positive_int(env, "GBFS_HTTP_TIMEOUT_SECONDS", 8),
            backoff_base_seconds=_positive_int(env, "GBFS_BACKOFF_BASE_SECONDS", 5),
            backoff_max_seconds=_positive_int(env, "GBFS_BACKOFF_MAX_SECONDS", 300),
            max_response_bytes=_positive_int(env, "GBFS_MAX_RESPONSE_BYTES", 33_554_432),
            user_agent=env.get("GBFS_USER_AGENT", "gbfs-feed-collector/0.1"),
            log_level=env.get("LOG_LEVEL", "INFO").upper(),
        )
