"""Files the pages load besides themselves: the stylesheet, the script and the fonts."""

from importlib.resources.abc import Traversable

# Only these kinds are served, each with its media type.
MEDIA_TYPES = {
    ".css": "text/css; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".woff2": "font/woff2",
}


class StaticAssets:
    """Holds the page assets in memory, keyed by file name, so no request reads the disk."""

    def __init__(self, assets: dict[str, tuple[str, bytes]]) -> None:
        """Keep the assets.

        Args:
            assets: Per file name, its media type and content.
        """
        self._assets = assets

    @classmethod
    def load(cls, folder: Traversable) -> "StaticAssets":
        """Read every servable file in a folder, ignoring other kinds.

        Args:
            folder: The folder holding the assets.

        Returns:
            The assets.
        """
        assets: dict[str, tuple[str, bytes]] = {}
        for entry in folder.iterdir():
            suffix = "." + entry.name.rsplit(".", 1)[-1] if "." in entry.name else ""
            if entry.is_file() and suffix in MEDIA_TYPES:
                assets[entry.name] = (MEDIA_TYPES[suffix], entry.read_bytes())
        return cls(assets)

    def get(self, name: str) -> tuple[str, bytes] | None:
        """Find one asset by its file name.

        Args:
            name: The file name, with no folder.

        Returns:
            Its media type and content, or None if there is no such asset.
        """
        return self._assets.get(name)
