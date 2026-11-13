"""Interface for sending database requests."""

from collections.abc import Sequence
from typing import Protocol

from bixi_collector.domain.cassandra_request import CassandraRequest
from bixi_collector.domain.request_record import RequestRecord


class RequestRunner(Protocol):
    """Sends a group of requests and reports how each one finished."""

    def run(self, requests: Sequence[CassandraRequest]) -> list[RequestRecord]:
        """Send requests and wait until every one has finished.

        Args:
            requests: The requests to send.

        Returns:
            Exactly one record per request, in the same order.
        """
        ...
