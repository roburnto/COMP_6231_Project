"""Settings every service reads to run as a role of a node."""

from collections.abc import Mapping
from dataclasses import dataclass

from bixi_common.env_values import positive_int


@dataclass(frozen=True)
class RoleSettings:
    """Which node a service runs on, and how often it announces itself.

    Attributes:
        node_id: ID of the node, or None when the service runs outside a cluster node.
        interval_seconds: Time between two announcements and lease renewals.
        ttl_seconds: Lifetime of an announcement or role lease without renewal.
    """

    node_id: str | None
    interval_seconds: int
    ttl_seconds: int

    @classmethod
    def from_env(cls, env: Mapping[str, str]) -> "RoleSettings":
        """Build settings from environment variables.

        Args:
            env: Environment variables to read from.

        Returns:
            The settings.

        Raises:
            ValueError: If a value is invalid, or the TTL is not longer than the interval.
        """
        interval = positive_int(env, "ROLE_INTERVAL_SECONDS", 10)
        ttl = positive_int(env, "ROLE_TTL_SECONDS", 30)
        if ttl <= interval:
            raise ValueError("ROLE_TTL_SECONDS must be longer than ROLE_INTERVAL_SECONDS")
        return cls(
            node_id=env.get("NODE_ID", "").strip() or None,
            interval_seconds=interval,
            ttl_seconds=ttl,
        )
