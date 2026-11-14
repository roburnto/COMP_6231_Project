"""Tests for JsonlRequestLog."""

import json
from datetime import UTC, datetime
from pathlib import Path

from bixi_collector.adapters.jsonl_request_log import JsonlRequestLog
from bixi_collector.domain.request_record import RequestRecord


def test_appends_one_json_line_per_request(tmp_path: Path) -> None:
    """Entries are appended across reopenings, one line each, with every required field."""
    path = tmp_path / "task-2" / "live-writer.jsonl"
    sent_at = datetime(2026, 11, 13, 17, tzinfo=UTC)

    for success in (True, False):
        log = JsonlRequestLog(path)
        log.record(RequestRecord(sent_at, "upsert_status_latest", "QUORUM", success, 1.5))
        log.close()

    lines = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    assert lines[0] == {
        "time": "2026-11-13T17:00:00+00:00",
        "operation": "upsert_status_latest",
        "consistency": "QUORUM",
        "success": True,
        "latency_ms": 1.5,
        "error": None,
    }
    assert lines[1]["success"] is False
