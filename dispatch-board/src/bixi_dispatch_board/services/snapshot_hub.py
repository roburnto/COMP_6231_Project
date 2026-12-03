"""Tells waiting page streams which snapshots have changed."""

import threading


class SnapshotHub:
    """Counts a version per topic, and wakes every waiter when one changes."""

    def __init__(self) -> None:
        """Start with no topic published."""
        self._versions: dict[str, int] = {}
        self._changed = threading.Condition()

    def publish(self, topic: str) -> None:
        """Record that a topic has a new snapshot.

        Args:
            topic: The topic, such as "cluster".
        """
        with self._changed:
            self._versions[topic] = self._versions.get(topic, 0) + 1
            self._changed.notify_all()

    def versions(self) -> dict[str, int]:
        """Return the current version of every topic.

        Returns:
            Per topic, how many times it has been published.
        """
        with self._changed:
            return dict(self._versions)

    def wait(self, seen: dict[str, int], timeout: float) -> dict[str, int]:
        """Wait until some topic is newer than the versions already seen.

        Args:
            seen: Per topic, the version the caller already has.
            timeout: The longest wait, in seconds.

        Returns:
            Per changed topic, its new version. Empty if nothing changed in time.
        """
        with self._changed:
            self._changed.wait_for(lambda: self._newer(seen), timeout)
            return self._newer(seen)

    def _newer(self, seen: dict[str, int]) -> dict[str, int]:
        """Find the topics newer than seen. Call it holding the lock.

        Args:
            seen: Per topic, the version the caller already has.

        Returns:
            Per changed topic, its version.
        """
        return {topic: v for topic, v in self._versions.items() if v > seen.get(topic, 0)}
