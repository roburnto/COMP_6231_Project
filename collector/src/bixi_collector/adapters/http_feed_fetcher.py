"""Feed retrieval over HTTP."""

import http.client
import json
from datetime import UTC, datetime
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

from bixi_collector.domain.feed_descriptor import FeedDescriptor
from bixi_collector.domain.snapshot import Snapshot
from bixi_collector.ports.feed_fetch_error import FeedFetchError


class HttpFeedFetcher:
    """Retrieves JSON feeds over HTTP or HTTPS."""

    def __init__(
        self,
        timeout_seconds: int,
        user_agent: str,
        max_response_bytes: int,
    ) -> None:
        """Initialize the fetcher.

        Args:
            timeout_seconds: Timeout for each request.
            user_agent: User-Agent header sent with each request.
            max_response_bytes: Largest accepted response.
        """
        self._timeout_seconds = timeout_seconds
        self._user_agent = user_agent
        self._max_response_bytes = max_response_bytes

    def fetch(self, feed: FeedDescriptor) -> Snapshot:
        """Retrieve a feed and parse its JSON body.

        Args:
            feed: The feed to retrieve.

        Returns:
            The feed's current snapshot.

        Raises:
            FeedFetchError: If the URL is unsupported, the request fails, or
                the response is not a JSON object within the size limit.
        """
        # urlopen also accepts schemes such as file://, which a feed URL must never use.
        if urlsplit(feed.url).scheme not in ("http", "https"):
            raise FeedFetchError(f"{feed.name}: unsupported URL {feed.url!r}")

        body = self._download(feed)
        try:
            payload = json.loads(body)
        except ValueError as error:
            raise FeedFetchError(f"{feed.name}: response is not valid JSON") from error
        if not isinstance(payload, dict):
            raise FeedFetchError(f"{feed.name}: response is not a JSON object")

        return Snapshot(feed=feed.name, fetched_at=datetime.now(UTC), payload=payload)

    def _download(self, feed: FeedDescriptor) -> bytes:
        """Download a feed's response body.

        Args:
            feed: The feed to download.

        Returns:
            The raw response body.

        Raises:
            FeedFetchError: If the request fails or the body exceeds the size limit.
        """
        request = Request(
            feed.url,
            headers={"User-Agent": self._user_agent, "Accept": "application/json"},
        )
        try:
            with urlopen(request, timeout=self._timeout_seconds) as response:
                body = response.read(self._max_response_bytes + 1)
        except (OSError, http.client.HTTPException) as error:
            raise FeedFetchError(f"{feed.name}: request failed: {error}") from error

        if len(body) > self._max_response_bytes:
            raise FeedFetchError(f"{feed.name}: response exceeds size limit")
        return body
