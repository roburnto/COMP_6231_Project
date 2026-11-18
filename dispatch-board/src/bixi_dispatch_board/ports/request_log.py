"""Interface for recording database requests."""

from typing import Protocol

from bixi_dispatch_board.domain.request_record import RequestRecord


class RequestLog(Protocol):
    """Keeps one entry per database request."""

    def record(self, entry: RequestRecord) -> None:
        """Store one request entry.

        Args:
            entry: The finished request.
        """
        ...
