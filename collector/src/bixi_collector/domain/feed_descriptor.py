"""Identity and location of a feed."""

from dataclasses import dataclass


@dataclass(frozen=True)
class FeedDescriptor:
    """A named feed and where it is served from.

    Attributes:
        name: Feed name from the manifest, also used as its directory name.
        url: URL the feed is served from.
    """

    name: str
    url: str
