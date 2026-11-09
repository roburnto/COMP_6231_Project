"""Interface for retrieving feeds."""

from typing import Protocol

from bixi_collector.domain.feed_descriptor import FeedDescriptor
from bixi_collector.domain.snapshot import Snapshot


class FeedFetcher(Protocol):
    """Retrieves the current state of a feed."""

    def fetch(self, feed: FeedDescriptor) -> Snapshot:
        """Retrieve a feed.

        Args:
            feed: The feed to retrieve.

        Returns:
            The feed's current snapshot.

        Raises:
            FeedFetchError: If the feed cannot be retrieved or is not valid.
        """
        ...
