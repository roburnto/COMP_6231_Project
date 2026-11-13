"""Bounded retries for idempotent Cassandra inserts."""

import logging

from cassandra import WriteType
from cassandra.policies import RetryPolicy
from cassandra.query import Statement

logger = logging.getLogger(__name__)

_MAX_RETRIES = 3


class CassandraWriteRetryPolicy(RetryPolicy):
    """Retries transient insert timeouts without lowering consistency."""

    def on_write_timeout(
        self,
        query: Statement,
        consistency: int,
        write_type: int,
        required_responses: int,
        received_responses: int,
        retry_num: int,
    ) -> tuple[int, int | None]:
        """Retry a timed-out insert only when repeating it is safe.

        Args:
            query: Statement that timed out.
            consistency: Consistency level of the original request.
            write_type: Cassandra's write operation type.
            required_responses: Replica acknowledgements required.
            received_responses: Replica acknowledgements received.
            retry_num: Retries already attempted for this request.

        Returns:
            The retry decision and the unchanged consistency level, or the
            driver's default decision for other operations and exhausted retries.
        """
        retryable = write_type in (WriteType.SIMPLE, WriteType.UNLOGGED_BATCH)
        if query.is_idempotent and retryable and retry_num < _MAX_RETRIES:
            logger.warning(
                "Retrying timed-out idempotent write (%d/%d)", retry_num + 1, _MAX_RETRIES
            )
            return self.RETRY_NEXT_HOST, consistency
        return super().on_write_timeout(
            query, consistency, write_type, required_responses, received_responses, retry_num
        )
