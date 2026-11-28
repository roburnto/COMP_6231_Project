"""Interface for the lease table that decides who holds each zone or single-holder role."""

from typing import Protocol

from bixi_common.domain.lease_row import LeaseRow


class LeaseStore(Protocol):
    """Claims, renews and releases leases with lightweight transactions.

    Every method returns None when the request itself failed, for example because too few
    replicas were up, so the caller can tell "someone else holds it" from "unknown".
    """

    def leases(self) -> list[LeaseRow] | None:
        """Read every live lease.

        Returns:
            The leases, or None if the read failed.
        """
        ...

    def heartbeat(self, holder: str, ttl_seconds: int) -> bool | None:
        """Mark this agent as alive, so others count it when sharing zones.

        Args:
            holder: ID of this agent.
            ttl_seconds: Time after which the mark expires.

        Returns:
            True if written, or None if the write failed.
        """
        ...

    def claim(self, lease: str, holder: str, ttl_seconds: int) -> bool | None:
        """Take a lease if nobody holds it.

        Args:
            lease: Name of the lease.
            holder: ID of this agent.
            ttl_seconds: Time after which the lease expires unless renewed.

        Returns:
            Whether the lease was taken, or None if the request failed.
        """
        ...

    def renew(self, lease: str, holder: str, ttl_seconds: int) -> bool | None:
        """Extend a lease this agent holds.

        Args:
            lease: Name of the lease.
            holder: ID of this agent.
            ttl_seconds: New time to expiry.

        Returns:
            Whether this agent still held it, or None if the request failed.
        """
        ...

    def release(self, lease: str, holder: str) -> bool | None:
        """Give up a lease this agent holds.

        Args:
            lease: Name of the lease.
            holder: ID of this agent.

        Returns:
            Whether it was released, or None if the request failed.
        """
        ...
