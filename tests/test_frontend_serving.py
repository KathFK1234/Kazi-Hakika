import gzip
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from tests.conftest import make_settings

PUBLIC = Path(__file__).parent.parent / "web" / "public"
INDEX = (
    "<!doctype html><html><head><title>__APP_NAME__</title>"
    '<meta name="description" content="__APP_NAME__: __APP_TAGLINE__"></head>'
    '<body><div id="root"></div></body></html>'
)


@pytest.fixture
def site(tmp_path: Path) -> TestClient:
    static = tmp_path / "static"
    (static / "assets").mkdir(parents=True)
    (static / "index.html").write_text(INDEX)
    (static / "assets" / "app.js").write_text("console.log('hi')")
    (static / "theme.js").write_text("// theme")
    (tmp_path / "secret.txt").write_text("outside the static dir")
    settings = make_settings(app_name='Kazi "<Hakika>"', app_tagline="tag & line")
    return TestClient(create_app(settings, static_dir=static))


def test_index_gets_the_escaped_name(site: TestClient) -> None:
    r = site.get("/")
    assert r.status_code == 200
    assert "<title>Kazi &quot;&lt;Hakika&gt;&quot;</title>" in r.text
    assert "tag &amp; line" in r.text
    assert "__APP_NAME__" not in r.text
    assert r.headers["cache-control"] == "no-cache"
    assert "default-src 'self'" in r.headers["content-security-policy"]


@pytest.mark.parametrize("path", ["/applications/new", "/settings", "/verify-email"])
def test_client_routes_get_index(site: TestClient, path: str) -> None:
    assert '<div id="root">' in site.get(path).text


def test_assets_and_head(site: TestClient) -> None:
    assert site.get("/assets/app.js").text == "console.log('hi')"
    assert site.head("/").status_code == 200
    assert site.head("/settings").status_code == 200


@pytest.mark.parametrize("path", ["/../secret.txt", "/..%2Fsecret.txt", "/assets/../../secret.txt"])
def test_no_escape_from_the_static_dir(site: TestClient, path: str) -> None:
    assert "outside the static dir" not in site.get(path).text


@pytest.mark.parametrize("path", ["/api", "/api/unknown", "/mcp"])
def test_api_paths_never_fall_back_to_index(site: TestClient, path: str) -> None:
    r = site.get(path)
    assert r.status_code == 404
    assert "root" not in r.text


def test_without_a_build_pages_are_404(tmp_path: Path) -> None:
    client = TestClient(create_app(make_settings(), static_dir=tmp_path / "missing"))
    assert client.get("/").status_code == 404
    assert client.get("/health").json() == {"status": "ok"}


def test_hashed_assets_are_cached_for_a_year(site: TestClient) -> None:
    r = site.get("/assets/app.js")
    assert r.headers["cache-control"] == "public, max-age=31536000, immutable"
    missing = site.get("/assets/nope.js")
    assert missing.status_code == 404
    assert "immutable" not in missing.headers.get("cache-control", "")


@pytest.fixture
def packed(site: TestClient, tmp_path: Path) -> TestClient:
    assets = tmp_path / "static" / "assets"
    script = (assets / "app.js").read_bytes()
    (assets / "app.js.gz").write_bytes(gzip.compress(script))
    (assets / "app.js.br").write_bytes(b"as brotli")
    (assets / "font.woff2").write_bytes(b"packed already")
    return site


@pytest.mark.parametrize(
    ("accepts", "sent"),
    [
        ("gzip, deflate, br, zstd", "br"),
        ("gzip, deflate", "gzip"),
        ("GZIP;q=0.5, br;q=0", "gzip"),
        ("br; q=0.0, gzip;q=0", None),
        ("identity", None),
        ("", None),
        ("xbr, gzipped", None),
    ],
)
def test_scripts_are_sent_packed_as_the_browser_can_read(
    packed: TestClient, accepts: str, sent: str | None
) -> None:
    with packed.stream("GET", "/assets/app.js", headers={"accept-encoding": accepts}) as r:
        body = b"".join(r.iter_raw())
    plain = b"console.log('hi')"
    unpacked = gzip.decompress(body) if sent == "gzip" else body
    assert unpacked == (b"as brotli" if sent == "br" else plain)
    assert r.headers.get("content-encoding") == sent
    assert r.headers["content-type"] == "text/javascript; charset=utf-8"
    assert int(r.headers["content-length"]) == len(body)
    assert r.headers["cache-control"] == "public, max-age=31536000, immutable"
    # A cache in between mustn't hand one browser's copy to another.
    assert "accept-encoding" in r.headers["vary"].lower()


def test_packed_files_are_not_sent_twice(packed: TestClient) -> None:
    first = packed.get("/assets/app.js", headers={"accept-encoding": "gzip"})
    again = packed.get(
        "/assets/app.js",
        headers={"accept-encoding": "gzip", "if-none-match": first.headers["etag"]},
    )
    assert again.status_code == 304
    plain = packed.get("/assets/app.js", headers={"accept-encoding": "identity"})
    assert plain.headers["etag"] != first.headers["etag"]


def test_only_public_files_are_packed(packed: TestClient) -> None:
    font = packed.get("/assets/font.woff2", headers={"accept-encoding": "br, gzip"})
    assert font.content == b"packed already"
    for path in ("/api/meta", "/", "/assets/nope.js"):
        r = packed.get(path, headers={"accept-encoding": "br, gzip"})
        assert "content-encoding" not in r.headers


def test_unhashed_root_files_are_revalidated(site: TestClient) -> None:
    r = site.get("/theme.js")
    assert r.status_code == 200
    assert r.text == "// theme"
    assert r.headers["content-type"].startswith("text/javascript")
    assert r.headers["cache-control"] == "no-cache"


def test_a_nul_in_the_path_is_not_found(client: TestClient) -> None:
    for path in ("/%00", "/theme.js%00", "/a/%00/b"):
        assert client.get(path).status_code == 404, path


@pytest.mark.parametrize(
    ("name", "kind"),
    [
        ("favicon.svg", "image/svg+xml"),
        ("favicon.ico", "image/"),
        ("apple-touch-icon.png", "image/png"),
    ],
)
def test_the_site_icon_is_served_as_an_image(tmp_path: Path, name: str, kind: str) -> None:
    icon = PUBLIC / name
    (tmp_path / name).write_bytes(icon.read_bytes())
    r = TestClient(create_app(make_settings(), static_dir=tmp_path)).get(f"/{name}")
    assert r.status_code == 200
    assert r.content == icon.read_bytes()
    assert r.headers["content-type"].startswith(kind)
    assert "img-src 'self'" in r.headers["content-security-policy"]


def test_the_site_icon_has_the_sizes_asked_for() -> None:
    ico = (PUBLIC / "favicon.ico").read_bytes()
    assert 32 in {ico[6 + i * 16] for i in range(int.from_bytes(ico[4:6], "little"))}
    png = (PUBLIC / "apple-touch-icon.png").read_bytes()
    assert (int.from_bytes(png[16:20]), int.from_bytes(png[20:24])) == (180, 180)


def test_the_sign_in_return_page_is_its_own_and_only_while_the_chat_is_on(tmp_path: Path) -> None:
    (tmp_path / "aiconnect").mkdir()
    (tmp_path / "aiconnect" / "callback.html").write_text("<p>closing</p>")
    (tmp_path / "index.html").write_text(INDEX)
    returned = "/aiconnect/callback?code=abc&state=def"
    off = TestClient(create_app(make_settings(), static_dir=tmp_path))
    assert '<div id="root">' in off.get(returned).text
    assert "closing" not in off.get("/aiconnect/callback.html").text
    on = TestClient(create_app(make_settings(assistant_enabled=True), static_dir=tmp_path))
    r = on.get(returned)
    assert r.status_code == 200 and "closing" in r.text
    assert r.headers["content-type"].startswith("text/html")
    assert r.headers["cache-control"] == "no-cache"
    assert r.headers["cross-origin-opener-policy"] == "same-origin"
    assert '<div id="root">' in on.get("/aiconnect/other").text
