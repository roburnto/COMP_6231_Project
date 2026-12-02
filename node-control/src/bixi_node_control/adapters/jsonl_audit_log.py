"""Every console action appended to a JSON-lines file."""

import json
import logging
import threading
from pathlib import Path

from bixi_node_control.domain.action_result import ActionResult

logger = logging.getLogger(__name__)


class JsonlAuditLog:
    """Appends one line per request, which also marks events for the report's figures."""

    def __init__(self, path: Path) -> None:
        """Remember the file, creating its folder.

        Args:
            path: The file to append to.
        """
        self._path = path
        self._lock = threading.Lock()
        path.parent.mkdir(parents=True, exist_ok=True)

    def record(self, result: ActionResult) -> None:
        """Append one entry, logging instead of raising if the file cannot be written.

        Args:
            result: The outcome.
        """
        line = json.dumps(result.to_dict()) + "\n"
        try:
            with self._lock, self._path.open("a", encoding="utf-8") as file:
                file.write(line)
        # The action already happened, so a full disk must not turn it into an error.
        except OSError as error:
            logger.warning("Could not write the audit log: %s", error)
        logger.info("Action %s", line.strip())
