"""Tests for LoggedReader with a stand-in session."""

from collections.abc import Callable
from types import SimpleNamespace
from typing import Any

from bixi_common.adapters.logged_reader import LoggedReader
from bixi_common.domain.request_record import RequestRecord


class FakeSession:
    """Echoes bound values back as rows, failing the values it is told to.

    Attributes:
        failing: Bound values whose requests fail.
        profiles: Execution profile of each request.
    """

    def __init__(self) -> None:
        """Initialize a session where every request works."""
        self.failing: set[tuple[Any, ...]] = set()
        self.profiles: list[str] = []

    def execute(self, statement: object, *values: Any, execution_profile: str) -> list[Any]:
        """Answer one request.

        Args:
            statement: The statement.
            *values: Bound values, if any.
            execution_profile: The level used.

        Returns:
            One row holding the values.

        Raises:
            TimeoutError: If the values are set to fail.
        """
        self.profiles.append(execution_profile)
        bound = tuple(values[0]) if values else ()
        if bound in self.failing:
            raise TimeoutError("fake")
        return [SimpleNamespace(values=bound)]

    def execute_async(
        self, statement: object, values: tuple[Any, ...], execution_profile: str
    ) -> SimpleNamespace:
        """Answer one request at once.

        Args:
            statement: The statement.
            values: Bound values.
            execution_profile: The level used.

        Returns:
            A finished future.
        """
        self.profiles.append(execution_profile)
        failed = values in self.failing

        def add_callbacks(callback: Callable[[Any], None], errback: Callable[[Any], None]) -> None:
            """Call back straight away.

            Args:
                callback: Called with the rows on success.
                errback: Called with the error on failure.
            """
            if failed:
                errback(TimeoutError("fake"))
            else:
                callback([SimpleNamespace(values=values)])

        return SimpleNamespace(add_callbacks=add_callbacks)


class ListLog:
    """Keeps request entries in a list.

    Attributes:
        entries: The recorded entries.
    """

    def __init__(self) -> None:
        """Initialize an empty log."""
        self.entries: list[RequestRecord] = []

    def record(self, entry: RequestRecord) -> None:
        """Keep one entry.

        Args:
            entry: The finished request.
        """
        self.entries.append(entry)


def test_run_returns_rows_or_none_and_logs_both() -> None:
    """A good request gives its rows, a failed one gives None, and both are logged."""
    session = FakeSession()
    log = ListLog()
    reader = LoggedReader(session, log, concurrency=2)

    session.failing = {("b",)}
    good = reader.run("stmt", ("a",), "read", "QUORUM")
    bad = reader.run("stmt", ("b",), "read", "QUORUM")
    unbound = reader.run("stmt", None, "scan", "ONE")

    assert good is not None and good[0].values == ("a",)
    assert bad is None
    assert unbound is not None and unbound[0].values == ()
    assert [(e.operation, e.success, e.error) for e in log.entries] == [
        ("read", True, None),
        ("read", False, "TimeoutError"),
        ("scan", True, None),
    ]
    assert session.profiles == ["QUORUM", "QUORUM", "ONE"]


def test_run_each_keeps_order_and_marks_failures() -> None:
    """Results line up with their parameters, with None where a request failed."""
    session = FakeSession()
    log = ListLog()
    session.failing = {("2",)}

    results = LoggedReader(session, log, concurrency=2).run_each(
        "stmt", [("1",), ("2",), ("3",)], "read_latest", "QUORUM"
    )

    assert [None if rows is None else rows[0].values for rows in results] == [
        ("1",),
        None,
        ("3",),
    ]
    assert [e.success for e in log.entries].count(False) == 1
    assert {e.consistency for e in log.entries} == {"QUORUM"}
