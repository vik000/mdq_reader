"""R1.4: the page and its files are served safely, and documents show their images through /doc/.

The page's behaviour in a real browser (rendering, problems list, reload) is checked by R1.6's Playwright tests.
"""
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from mdq_reader.api.app import STATIC_DIR, _image_base, create_app
from mdq_reader.api.security import SECURITY_HEADERS, TOKEN_HEADER, Guard
from mdq_reader.render.html import render

SAMPLES = Path(__file__).parents[1] / "samples"
PORT = 8765
TOKEN = "test-token-0123456789"


def client_for(root: Path, entry: str) -> TestClient:
    return TestClient(create_app(root, entry, Guard(PORT, TOKEN)), base_url=f"http://127.0.0.1:{PORT}")


@pytest.fixture
def client() -> TestClient:
    return client_for(SAMPLES / "02-team-handbook", "handbook/handbook.mdq")


# --- the page ---------------------------------------------------------------------------------------------


def test_index_is_served_without_a_token(client):
    r = client.get("/")
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/html")
    assert '<script type="module" src="/static/main.js"></script>' in r.text
    assert r.headers["Content-Security-Policy"] == SECURITY_HEADERS["Content-Security-Policy"]


@pytest.mark.parametrize(("name", "kind"), [("main.js", "javascript"), ("api.js", "javascript"), ("app.css", "css")])
def test_static_files(client, name, kind):
    r = client.get(f"/static/{name}")
    assert r.status_code == 200 and kind in r.headers["content-type"]
    assert r.headers["X-Content-Type-Options"] == "nosniff"


def test_favicon_is_quiet(client):
    assert client.get("/favicon.ico").status_code == 204


def test_page_needs_no_inline_script_or_style():
    html = (STATIC_DIR / "index.html").read_text()
    assert not re.search(r"<script(?![^>]*\bsrc=)", html)  # every script is a file ('self' in the CSP)
    assert "<style" not in html and " style=" not in html and " on" not in html.replace(" one", "")


def test_nothing_is_loaded_from_the_network():
    for f in STATIC_DIR.iterdir():
        if f.is_dir():
            continue  # vendor/ (R3.5): third-party bundles, checked by the browser tests' no-foreign-request rule
        assert not re.search(r"(https?:)?//[a-z0-9.-]+\.[a-z]{2,}", f.read_text(), re.IGNORECASE), f.name


def test_only_api_js_calls_the_backend():
    callers = sorted(f.name for f in STATIC_DIR.glob("*.js") if re.search(r"\b(fetch|XMLHttpRequest|WebSocket)\b",
                                                                          f.read_text()))
    assert callers == ["api.js"]


def test_document_html_is_never_built_from_diagnostic_text():
    # Messages and paths come from the document; main.js must insert them as text, never as HTML.
    js = (STATIC_DIR / "main.js").read_text()
    assert js.count("innerHTML") == 1 and "ui.doc.innerHTML = html" in js
    assert "insertAdjacentHTML" not in js and "outerHTML" not in js and "document.write" not in js


def test_token_is_read_from_the_fragment_and_removed_from_the_address_bar():
    js = (STATIC_DIR / "api.js").read_text()
    assert "window.location.hash" in js and "history.replaceState" in js and "sessionStorage" in js


# --- images through /doc/ --------------------------------------------------------------------------------


def test_render_points_images_at_doc(client):
    html = client.post("/api/render", json={}, headers={TOKEN_HEADER: TOKEN}).json()["html"]
    assert '<img src="/doc/handbook/chapters/images/team.svg" alt="Team photo">' in html


def test_image_is_served_sandboxed(client):
    r = client.get("/doc/handbook/chapters/images/team.svg")
    assert r.status_code == 200 and r.headers["content-type"] == "image/svg+xml"
    csp = r.headers["Content-Security-Policy"]
    assert "sandbox" in csp and "default-src 'none'" in csp
    assert r.headers["Cross-Origin-Resource-Policy"] == "same-origin"


@pytest.mark.security
@pytest.mark.parametrize(
    "path",
    [
        "handbook/handbook.mdq",  # documents are not files to download
        "data/team.yaml",
        "handbook/missing.png",
        "../01-trip-budget/trip.mdq",
        "..%2F01-trip-budget%2Ftrip.mdq",
        "%2e%2e/%2e%2e/etc/passwd",
        "/etc/passwd",
    ],
)
def test_doc_serves_only_images_under_the_root(client, path):
    assert client.get(f"/doc/{path}").status_code == 404


@pytest.mark.security
def test_doc_refuses_symlinked_image_outside_the_root(tmp_path):
    root = tmp_path / "root"
    root.mkdir()
    (root / "a.md").write_text("# a\n")
    (tmp_path / "secret.png").write_bytes(b"\x89PNG secret")
    try:
        (root / "link.png").symlink_to(tmp_path / "secret.png")
    except OSError:
        pytest.skip("symlinks not available")
    assert client_for(root, "a.md").get("/doc/link.png").status_code == 404


@pytest.mark.security
def test_doc_still_checks_the_host(client):
    assert client.get("/doc/handbook/chapters/images/team.svg", headers={"Host": "evil.example"}).status_code == 400


@pytest.mark.parametrize(
    ("doc", "base"),
    [("a.md", "/doc/"), ("handbook/handbook.mdq", "/doc/handbook/"), ("x/y/z.md", "/doc/x/y/"),
     ("my notes/a.md", "/doc/my%20notes/")],
)
def test_image_base(doc, base):
    assert _image_base(doc) == base


@pytest.mark.security
def test_remote_images_stay_dropped_with_an_image_base():
    html = render("![x](https://tracker.example/p.gif) ![y](pic.png)\n", image_base="/doc/notes/")
    assert "tracker" not in html and 'src="/doc/notes/pic.png"' in html
