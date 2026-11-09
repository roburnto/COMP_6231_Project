"""Discovery of the feeds published in a GBFS manifest."""

import logging
import re

from bixi_collector.domain.feed_descriptor import FeedDescriptor
from bixi_collector.ports.feed_fetch_error import FeedFetchError
from bixi_collector.ports.feed_fetcher import FeedFetcher

logger = logging.getLogger(__name__)

# Feed names become directory names, so path characters must be rejected.
_SAFE_FEED_NAME = re.compile(r"^[A-Za-z0-9_-]+$")


def discover_feeds(
    fetcher: FeedFetcher,
    manifest_url: str,
    language: str,
) -> list[FeedDescriptor]:
    """List the feeds a manifest publishes for one language.

    Args:
        fetcher: Fetcher used to retrieve the manifest.
        manifest_url: URL of the GBFS manifest.
        language: Manifest language to read.

    Returns:
        The usable feeds. Entries with unsafe names are skipped.

    Raises:
        FeedFetchError: If the manifest cannot be retrieved or has no usable
            feeds for the language.
    """
    manifest = fetcher.fetch(FeedDescriptor(name="gbfs", url=manifest_url))
    try:
        entries = manifest.payload["data"][language]["feeds"]
        candidates = [(entry["name"], entry["url"]) for entry in entries]
    except (KeyError, TypeError) as error:
        raise FeedFetchError(f"manifest has no feeds for {language!r}") from error

    feeds = []
    for name, url in candidates:
        if isinstance(name, str) and isinstance(url, str) and _SAFE_FEED_NAME.match(name):
            feeds.append(FeedDescriptor(name=name, url=url))
        else:
            logger.warning("Ignoring invalid manifest entry: %r", name)

    if not feeds:
        raise FeedFetchError(f"manifest has no usable feeds for {language!r}")
    return feeds
