"""Tests for TallyingRequestLog."""

from datetime import UTC, datetime

from bixi_common.domain.request_record import RequestRecord

from bixi_dispatch_board.adapters.tallying_request_log import TallyingRequestLog

SENT_AT = datetime(2026, 11, 30, 12, tzinfo=UTC)


class ListLog:
    """Keeps every entry.

    Attributes:
        entries: Entries recorded.
    """

    def __init__(self) -> None:
        """Start empty."""
        self.entries: list[RequestRecord] = []

    def record(self, entry: RequestRecord) -> None:
        """Keep one entry.

        Args:
            entry: The finished request.
        """
        self.entries.append(entry)


class Clock:
    """A clock set by hand.

    Attributes:
        now: Current time in seconds.
    """

    def __init__(self) -> None:
        """Start at zero."""
        self.now = 0.0

    def __call__(self) -> float:
        """Return the current time.

        Returns:
            The time.
        """
        return self.now


def _entry(consistency: str, success: bool, error: str | None = None) -> RequestRecord:
    """Build a read entry.

    Args:
        consistency: Level used.
        success: Whether it succeeded.
        error: Error type if it failed.

    Returns:
        The entry.
    """
    return RequestRecord(SENT_AT, "read_latest", consistency, success, 1.0, error)


def test_counts_by_level_and_passes_every_entry_on() -> None:
    """Outcomes are counted per level and error type, and still reach the file log."""
    inner = ListLog()
    log = TallyingRequestLog(inner, 60, Clock())

    log.record(_entry("QUORUM", True))
    log.record(_entry("QUORUM", False, "Unavailable"))
    log.record(_entry("QUORUM", False, "Unavailable"))
    log.record(_entry("ONE", True))

    assert len(inner.entries) == 4
    assert log.counts() == {
        "QUORUM": {"successes": 1, "failures": 2, "errors": {"Unavailable": 2}},
        "ONE": {"successes": 1, "failures": 0, "errors": {}},
    }


def test_old_outcomes_leave_the_window() -> None:
    """Only requests from the last window are counted, so recovery shows on the page."""
    clock = Clock()
    log = TallyingRequestLog(ListLog(), 60, clock)

    log.record(_entry("QUORUM", False, "Unavailable"))
    clock.now = 30.0
    log.record(_entry("QUORUM", True))
    clock.now = 61.0

    assert log.counts() == {"QUORUM": {"successes": 1, "failures": 0, "errors": {}}}
