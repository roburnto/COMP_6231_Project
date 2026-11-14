"""Storage of snapshots on a separate thread, so a slow sink never delays polling."""

import logging
import threading
from collections import deque
from collections.abc import Callable

from bixi_collector.domain.snapshot import Snapshot
from bixi_collector.ports.snapshot_sink import SnapshotSink

logger = logging.getLogger(__name__)


class BackgroundSink:
    """Queues snapshots for a sink built and written on its own thread.

    The sink is built on first use and rebuilt after a failed build, so a
    cluster that is down at startup is picked up once it comes back. When the
    queue is full the oldest snapshot is dropped, since newer ones supersede it.
    """

    def __init__(
        self,
        factory: Callable[[], SnapshotSink],
        capacity: int,
        name: str = "background-sink",
    ) -> None:
        """Start the writer thread.

        Args:
            factory: Builds the sink, for example by connecting to a cluster.
            capacity: Most snapshots kept waiting.
            name: Name of the writer thread.
        """
        self._factory = factory
        self._queue: deque[Snapshot] = deque(maxlen=capacity)
        self._condition = threading.Condition()
        self._closed = False
        self._thread = threading.Thread(target=self._run, name=name, daemon=True)
        self._thread.start()

    def write(self, snapshot: Snapshot) -> None:
        """Queue a snapshot without waiting for it to be stored.

        Args:
            snapshot: The snapshot to store.
        """
        with self._condition:
            if len(self._queue) == self._queue.maxlen:
                logger.warning("Writer is behind, dropping the oldest queued snapshot")
            self._queue.append(snapshot)
            self._condition.notify()

    def close(self, timeout_seconds: float) -> None:
        """Stop accepting work and wait a bounded time for the queue to drain.

        Args:
            timeout_seconds: Longest time to wait for the writer thread.
        """
        with self._condition:
            self._closed = True
            self._condition.notify()
        self._thread.join(timeout_seconds)

    def _run(self) -> None:
        """Write queued snapshots until closed and drained."""
        sink: SnapshotSink | None = None
        while True:
            with self._condition:
                while not self._queue and not self._closed:
                    self._condition.wait()
                if not self._queue:
                    return
                snapshot = self._queue.popleft()
            try:
                if sink is None:
                    sink = self._factory()
                sink.write(snapshot)
            # Any failure is logged and the next snapshot is tried, so the thread never dies.
            except Exception as error:
                logger.warning("%s: background write failed: %s", snapshot.feed, error)
