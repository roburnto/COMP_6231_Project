"""A stand-in for a Cassandra session that keeps rows in memory."""

from collections.abc import Callable, Sequence
from types import SimpleNamespace
from typing import Any


class FakeSession:
    """Records requests and stores inserted rows by primary key, like a table would.

    Attributes:
        executed: Each request as (cql, parameters, execution profile).
        tables: Rows by table name and primary key.
    """

    # Number of leading parameters that form each table's primary key.
    _KEY_LENGTHS = {"station_status_history": 3, "station_status_latest": 1}

    def __init__(self, fail: Callable[[str, Sequence[Any], str], bool] | None = None) -> None:
        """Initialize the session.

        Args:
            fail: Decides whether a request fails, from its CQL, parameters and profile.
        """
        self._fail = fail or (lambda *_: False)
        self.executed: list[tuple[str, tuple[Any, ...], str]] = []
        self.tables: dict[str, dict[tuple[Any, ...], tuple[Any, ...]]] = {}

    def prepare(self, cql: str) -> SimpleNamespace:
        """Prepare a statement.

        Args:
            cql: The statement's CQL text.

        Returns:
            A stand-in prepared statement holding its CQL.
        """
        return SimpleNamespace(cql=cql, is_idempotent=False)

    def execute_async(
        self, statement: SimpleNamespace, parameters: Sequence[Any], execution_profile: str
    ) -> SimpleNamespace:
        """Run a request immediately, storing an insert's row unless it is set to fail.

        Args:
            statement: A statement returned by prepare.
            parameters: Values bound to the statement's markers.
            execution_profile: Name of the consistency level's execution profile.

        Returns:
            A future that has already finished, whose add_callbacks calls back at once.
        """
        values = tuple(parameters)
        self.executed.append((statement.cql, values, execution_profile))
        error = (
            TimeoutError("fake") if self._fail(statement.cql, values, execution_profile) else None
        )
        if error is None and statement.cql.startswith("INSERT INTO "):
            table = statement.cql.split()[2]
            key_length = self._KEY_LENGTHS.get(table, 3)
            self.tables.setdefault(table, {})[values[:key_length]] = values

        def add_callbacks(callback: Callable[[Any], None], errback: Callable[[Any], None]) -> None:
            """Call the matching callback straight away.

            Args:
                callback: Called with the rows when the request succeeded.
                errback: Called with the error when the request failed.
            """
            if error is None:
                callback([])
            else:
                errback(error)

        return SimpleNamespace(add_callbacks=add_callbacks)
