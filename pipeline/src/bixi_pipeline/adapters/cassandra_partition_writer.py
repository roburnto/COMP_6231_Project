"""Small Cassandra writes confined to one partition at a time."""

from collections.abc import Iterable, Iterator, Sequence

from cassandra.cluster import Session
from cassandra.concurrent import execute_concurrent
from cassandra.query import BatchStatement, BatchType, PreparedStatement, Statement

_MAX_BATCH_ROWS = 32


class CassandraPartitionWriter:
    """Combines inserts for the same partition to reduce network round trips."""

    def __init__(self, session: Session, concurrency: int) -> None:
        """Initialize the writer.

        Args:
            session: An open Cassandra session.
            concurrency: Requests allowed in flight.
        """
        self._session = session
        self._concurrency = concurrency

    def write(self, statement: PreparedStatement, partitions: Iterable[Sequence[tuple]]) -> None:
        """Write groups of final values without batching across partitions.

        Args:
            statement: The prepared insert shared by all rows.
            partitions: Parameter rows grouped by their complete partition key.

        Raises:
            ValueError: If a group contains more than one partition key.
        """
        execute_concurrent(
            self._session,
            self._statements(statement, partitions),
            concurrency=self._concurrency,
            raise_on_first_error=True,
        )

    @staticmethod
    def _statements(
        statement: PreparedStatement, partitions: Iterable[Sequence[tuple]]
    ) -> Iterator[tuple[Statement, None]]:
        """Bind small requests and verify every group's routing key.

        Args:
            statement: The prepared insert shared by all rows.
            partitions: Parameter rows grouped by partition key.

        Yields:
            A bound insert or a small unlogged batch, with no remaining parameters.

        Raises:
            ValueError: If a group contains more than one partition key.
        """
        for rows in partitions:
            if not rows:
                continue
            partition_key = statement.bind(rows[0]).routing_key
            for offset in range(0, len(rows), _MAX_BATCH_ROWS):
                bound = [statement.bind(row) for row in rows[offset : offset + _MAX_BATCH_ROWS]]
                if partition_key is None or any(row.routing_key != partition_key for row in bound):
                    raise ValueError("each write group must have one complete partition key")
                if len(bound) == 1:
                    yield bound[0], None
                    continue
                batch = BatchStatement(batch_type=BatchType.UNLOGGED)
                batch.is_idempotent = statement.is_idempotent
                for row in bound:
                    batch.add(row)
                yield batch, None
