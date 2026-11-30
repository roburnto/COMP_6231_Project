"""Tests for SummaryRequestLog."""

import json
from datetime import UTC, datetime
from pathlib import Path

from bixi_common.domain.request_record import RequestRecord

from bixi_collector.adapters.summary_request_log import SummaryRequestLog

SENT_AT = datetime(2026, 11, 13, 17, tzinfo=UTC)


class _Clock:
    """A clock set by hand."""

    def __init__(self) -> None:
        """Start at zero."""
        self.now = 0.0

    def __call__(self) -> float:
        """Return the current time."""
        return self.now


def _record(operation: str, latency_ms: float, success: bool = True) -> RequestRecord:
    """Build a QUORUM request record."""
    return RequestRecord(SENT_AT, operation, "QUORUM", success, latency_ms)


def _lines(path: Path) -> list[dict]:
    """Read the summary lines written so far."""
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def test_writes_one_summary_per_window(tmp_path: Path) -> None:
    """Requests are counted silently until the window ends, then summarized in one line."""
    path = tmp_path / "live-writer.jsonl"
    clock = _Clock()
    log = SummaryRequestLog(path, 60, clock, now=lambda: SENT_AT)

    for latency in range(1, 101):
        log.record(_record("upsert_status_latest", float(latency)))
    log.record(_record("insert_status_history", 5.0, success=False))
    assert _lines(path) == []

    clock.now = 60.0
    log.record(_record("insert_status_history", 7.0))

    [summary] = _lines(path)
    assert summary["window_seconds"] == 60.0
    assert summary["requests"] == 102
    assert summary["failures"] == 1
    assert summary["requests_per_second"] == 1.7
    assert summary["groups"] == [
        {
            "operation": "insert_status_history",
            "consistency": "QUORUM",
            "successes": 1,
            "failures": 1,
            "p50_ms": 7.0,
            "p99_ms": 7.0,
        },
        {
            "operation": "upsert_status_latest",
            "consistency": "QUORUM",
            "successes": 100,
            "failures": 0,
            "p50_ms": 50.0,
            "p99_ms": 99.0,
        },
    ]


def test_starts_a_new_window_after_each_summary(tmp_path: Path) -> None:
    """Counts reset after a summary, and close writes the unfinished window."""
    path = tmp_path / "live-writer.jsonl"
    clock = _Clock()
    log = SummaryRequestLog(path, 60, clock)

    log.record(_record("upsert_status_latest", 1.0))
    clock.now = 61.0
    log.record(_record("upsert_status_latest", 1.0))
    log.record(_record("upsert_status_latest", 2.0))
    clock.now = 71.0
    log.close()

    assert [line["requests"] for line in _lines(path)] == [2, 1]
    assert _lines(path)[1]["window_seconds"] == 10.0


def test_close_without_requests_writes_nothing(tmp_path: Path) -> None:
    """An idle writer leaves no empty summary lines."""
    path = tmp_path / "live-writer.jsonl"

    SummaryRequestLog(path).close()

    assert not path.exists()


def test_unwritable_file_never_raises(tmp_path: Path) -> None:
    """A results path that cannot be written is logged, so the writer keeps going."""
    blocker = tmp_path / "not-a-directory"
    blocker.write_text("", encoding="utf-8")
    clock = _Clock()
    log = SummaryRequestLog(blocker / "live-writer.jsonl", 60, clock)

    log.record(_record("upsert_status_latest", 1.0))
    clock.now = 60.0
    log.record(_record("upsert_status_latest", 1.0))
    log.close()


def test_latest_rate_follows_the_last_window(tmp_path: Path) -> None:
    """The announced rate comes from the last summary and drops out once writes stop."""
    clock = _Clock()
    log = SummaryRequestLog(tmp_path / "live-writer.jsonl", 60, clock)
    assert log.latest_rate() == {}

    log.record(_record("upsert_status_latest", 1.0))
    clock.now = 60.0
    log.record(_record("upsert_status_latest", 1.0, success=False))

    assert log.latest_rate() == {"writes_per_second": "0.0", "write_failures": "1"}
    clock.now = 181.0
    assert log.latest_rate() == {}
