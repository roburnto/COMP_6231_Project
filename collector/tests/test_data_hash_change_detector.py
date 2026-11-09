"""Tests for DataHashChangeDetector."""

from datetime import UTC, datetime
from typing import Any

from bixi_collector.adapters.data_hash_change_detector import DataHashChangeDetector
from bixi_collector.domain.snapshot import Snapshot


def _snapshot(data: Any, last_updated: int = 1) -> Snapshot:
    """Build a snapshot with the given data object."""
    payload = {"data": data, "last_updated": last_updated}
    return Snapshot("feed", datetime(2026, 11, 9, tzinfo=UTC), payload)


def test_a_new_feed_counts_as_changed() -> None:
    """A feed with no stored snapshot is always new."""
    assert DataHashChangeDetector().has_changed(_snapshot({"items": [1]}))


def test_reordered_lists_count_as_unchanged() -> None:
    """The same items in a different order are not a change."""
    detector = DataHashChangeDetector()
    detector.mark_stored(_snapshot({"items": [{"id": 1}, {"id": 2}]}))

    assert not detector.has_changed(_snapshot({"items": [{"id": 2}, {"id": 1}]}))


def test_a_new_last_updated_alone_counts_as_unchanged() -> None:
    """A new last_updated value with the same data is not a change."""
    detector = DataHashChangeDetector()
    detector.mark_stored(_snapshot({"items": [1]}, last_updated=1))

    assert not detector.has_changed(_snapshot({"items": [1]}, last_updated=2))


def test_changed_content_is_detected() -> None:
    """Different data counts as a change."""
    detector = DataHashChangeDetector()
    detector.mark_stored(_snapshot({"items": [1]}))

    assert detector.has_changed(_snapshot({"items": [2]}))
