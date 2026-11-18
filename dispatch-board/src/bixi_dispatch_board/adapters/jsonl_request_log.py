"""Request log stored as a JSON Lines file."""

import json
import threading
from pathlib import Path

from bixi_dispatch_board.domain.request_record import RequestRecord


class JsonlRequestLog:
    """Appends one JSON line per request, safe to call from driver threads."""

    def __init__(self, path: Path) -> None:
        """Open the log for appending, creating its directory if needed.

        Args:
            path: The JSON Lines file to append to.

        Raises:
            OSError: If the file cannot be opened.
        """
        path.parent.mkdir(parents=True, exist_ok=True)
        # Line buffering writes each entry out as soon as it is recorded.
        self._handle = path.open("a", encoding="utf-8", buffering=1)
        self._lock = threading.Lock()

    def record(self, entry: RequestRecord) -> None:
        """Append one request entry.

        Args:
            entry: The finished request.
        """
        line = json.dumps(entry.to_dict(), separators=(",", ":"))
        with self._lock:
            self._handle.write(f"{line}\n")

    def close(self) -> None:
        """Close the file."""
        with self._lock:
            self._handle.close()
