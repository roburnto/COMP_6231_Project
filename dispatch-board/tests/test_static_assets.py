"""Tests for the assets the pages load."""

from importlib.resources import files
from pathlib import Path

from bixi_dispatch_board.adapters.static_assets import StaticAssets


def test_load_keeps_servable_files_with_their_media_types(tmp_path: Path) -> None:
    """Stylesheets, scripts and fonts are served, and other files are not."""
    (tmp_path / "app.css").write_text("body {}")
    (tmp_path / "app.js").write_text("// script")
    (tmp_path / "font.woff2").write_bytes(b"wOF2")
    (tmp_path / "README.md").write_text("# notes")

    assets = StaticAssets.load(tmp_path)

    assert assets.get("app.css") == ("text/css; charset=utf-8", b"body {}")
    assert assets.get("app.js") == ("text/javascript; charset=utf-8", b"// script")
    assert assets.get("font.woff2") == ("font/woff2", b"wOF2")
    assert assets.get("README.md") is None
    assert assets.get("../app.css") is None


def test_packaged_pages_only_load_assets_that_ship() -> None:
    """Every asset a page links to is in the package, so the pages work with no internet."""
    static = files("bixi_dispatch_board").joinpath("static")
    assets = StaticAssets.load(static.joinpath("assets"))
    for page in ("board.html", "cluster.html", "agents.html", "demo.html"):
        html = static.joinpath(page).read_text()
        for name in ("tabler.min.css", "app.css", "app.js"):
            assert f"/assets/{name}" in html
            assert assets.get(name) is not None
        assert "https://" not in html.split("<script>")[0]
    css = assets.get("app.css")[1].decode()
    for weight in (400, 500, 600, 700):
        assert f"plex-sans-{weight}.woff2" in css
        assert assets.get(f"plex-sans-{weight}.woff2") is not None
