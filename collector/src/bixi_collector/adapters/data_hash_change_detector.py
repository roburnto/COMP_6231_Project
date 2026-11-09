"""Change detection based on a hash of a feed's content."""

import hashlib
import json
from typing import Any

from bixi_collector.domain.snapshot import Snapshot


def _serialize(value: Any) -> str:
    """Serialize a value to compact JSON.

    Args:
        value: The JSON-compatible value.

    Returns:
        The JSON text.
    """
    return json.dumps(value, separators=(",", ":"))


def _canonical(value: Any) -> Any:
    """Copy a value with object keys and list items in a stable order.

    Args:
        value: The JSON-compatible value.

    Returns:
        A copy that compares equal for equal content in any order.
    """
    if isinstance(value, dict):
        return {key: _canonical(item) for key, item in sorted(value.items())}
    if isinstance(value, list):
        # BIXI reshuffles list order between refreshes without changing the content.
        return sorted((_canonical(item) for item in value), key=_serialize)
    return value


class DataHashChangeDetector:
    """Compares only the data object, because last_updated changes on every refresh."""

    def __init__(self) -> None:
        """Initialize the detector with no stored snapshots."""
        self._stored_hashes: dict[str, bytes] = {}

    def has_changed(self, snapshot: Snapshot) -> bool:
        """Check a snapshot against the last one stored for its feed.

        Args:
            snapshot: The snapshot to check.

        Returns:
            True if the content differs or the feed has no stored snapshot.
        """
        return self._stored_hashes.get(snapshot.feed) != self._hash(snapshot)

    def mark_stored(self, snapshot: Snapshot) -> None:
        """Record a snapshot as the last one stored for its feed.

        Args:
            snapshot: The snapshot that was stored.
        """
        self._stored_hashes[snapshot.feed] = self._hash(snapshot)

    @staticmethod
    def _hash(snapshot: Snapshot) -> bytes:
        """Hash a snapshot's data object, ignoring ordering.

        Args:
            snapshot: The snapshot to hash.

        Returns:
            The SHA-256 digest.
        """
        canonical = _serialize(_canonical(snapshot.payload.get("data")))
        return hashlib.sha256(canonical.encode("utf-8")).digest()
