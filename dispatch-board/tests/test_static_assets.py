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


def test_load_reads_subfolders_by_path(tmp_path: Path) -> None:
    """The map's scripts, glyphs and sprites live in subfolders and are found by their path."""
    glyphs = tmp_path / "map" / "glyphs" / "Noto Sans Regular"
    glyphs.mkdir(parents=True)
    (glyphs / "0-255.pbf").write_bytes(b"pbf")
    (tmp_path / "map" / "dark.json").write_text("{}")

    assets = StaticAssets.load(tmp_path)

    assert assets.get("map/glyphs/Noto Sans Regular/0-255.pbf") == (
        "application/x-protobuf",
        b"pbf",
    )
    assert assets.get("map/dark.json") == ("application/json", b"{}")


def test_the_demo_page_ships_its_map_library_and_style_parts() -> None:
    """The map library, its style and the glyphs it asks for are bundled, for a demo offline."""
    static = files("bixi_dispatch_board").joinpath("static")
    assets = StaticAssets.load(static.joinpath("assets"))
    html = static.joinpath("demo.html").read_text()
    for name in ("map/maplibre-gl.js", "map/maplibre-gl.css", "map/pmtiles.js", "map/basemaps.js"):
        assert f"/assets/{name}" in html
        assert assets.get(name) is not None
    for font in ("Noto Sans Regular", "Noto Sans Medium", "Noto Sans Italic"):
        assert assets.get(f"map/glyphs/{font}/0-255.pbf") is not None
    for flavor in ("dark", "light"):
        assert assets.get(f"map/sprites/{flavor}.json") is not None
