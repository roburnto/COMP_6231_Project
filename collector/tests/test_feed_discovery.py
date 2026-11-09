"""Tests for discover_feeds."""

from datetime import UTC, datetime
from typing import Any
from unittest.mock import Mock

import pytest

from bixi_collector.domain.feed_descriptor import FeedDescriptor
from bixi_collector.domain.snapshot import Snapshot
from bixi_collector.ports.feed_fetch_error import FeedFetchError
from bixi_collector.services.feed_discovery import discover_feeds


def _fetcher_returning(payload: dict[str, Any]) -> Mock:
    """Build a fetcher that always returns the given payload."""
    fetcher = Mock()
    fetcher.fetch.return_value = Snapshot("gbfs", datetime(2026, 11, 9, tzinfo=UTC), payload)
    return fetcher


def _manifest(*entries: dict[str, str]) -> dict[str, Any]:
    """Build a manifest listing the given English feeds."""
    return {"data": {"en": {"feeds": list(entries)}}}


def test_returns_the_feeds_for_the_language() -> None:
    """Feeds listed for the language are returned."""
    fetcher = _fetcher_returning(_manifest({"name": "station_status", "url": "https://a.test"}))

    feeds = discover_feeds(fetcher, "https://m.test", "en")

    assert feeds == [FeedDescriptor("station_status", "https://a.test")]


def test_rejects_unsafe_feed_names() -> None:
    """Names that could escape the data directory are skipped."""
    manifest = _manifest(
        {"name": "../../etc", "url": "https://bad.test"},
        {"name": "station_status", "url": "https://a.test"},
    )

    feeds = discover_feeds(_fetcher_returning(manifest), "https://m.test", "en")

    assert [feed.name for feed in feeds] == ["station_status"]


def test_raises_when_the_language_is_missing() -> None:
    """A language absent from the manifest is an error."""
    with pytest.raises(FeedFetchError):
        discover_feeds(_fetcher_returning(_manifest()), "https://m.test", "fr")
