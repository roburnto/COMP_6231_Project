"""Files the pages load besides themselves: styles, scripts, fonts and the map's parts."""

from importlib.resources.abc import Traversable

# Only these kinds are served, each with its media type.
MEDIA_TYPES = {
    ".css": "text/css; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".woff2": "font/woff2",
    ".json": "application/json",
    ".png": "image/png",
    ".pbf": "application/x-protobuf",
}


class StaticAssets:
    """Holds the page assets in memory, keyed by path, so no request reads the disk."""

    def __init__(self, assets: dict[str, tuple[str, bytes]]) -> None:
        """Keep the assets.

        Args:
            assets: Per file name, its media type and content.
        """
        self._assets = assets

    @classmethod
    def load(cls, folder: Traversable) -> "StaticAssets":
        """Read every servable file in a folder and its subfolders, ignoring other kinds.

        Args:
            folder: The folder holding the assets.

        Returns:
            The assets, keyed by their path inside the folder, such as "map/maplibre-gl.js".
        """
        assets: dict[str, tuple[str, bytes]] = {}
        pending: list[tuple[str, Traversable]] = [("", folder)]
        while pending:
            prefix, current = pending.pop()
            for entry in current.iterdir():
                if entry.is_dir():
                    pending.append((f"{prefix}{entry.name}/", entry))
                    continue
                suffix = "." + entry.name.rsplit(".", 1)[-1] if "." in entry.name else ""
                if entry.is_file() and suffix in MEDIA_TYPES:
                    assets[prefix + entry.name] = (MEDIA_TYPES[suffix], entry.read_bytes())
        return cls(assets)

    def get(self, name: str) -> tuple[str, bytes] | None:
        """Find one asset by its path.

        Args:
            name: The path inside the assets folder, such as "app.js" or "map/maplibre-gl.js".

        Returns:
            Its media type and content, or None if there is no such asset.
        """
        return self._assets.get(name)
