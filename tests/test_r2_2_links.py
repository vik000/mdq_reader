"""R2.2: links between documents open in the reader, images are found relative to their document, and
nothing points outside the project root."""
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from mdq_reader.api.app import create_app
from mdq_reader.api.security import TOKEN_HEADER, Guard
from mdq_reader.render.html import render
from mdq_reader.render.links import Target, folder_of, resolve

SAMPLES = Path(__file__).parents[1] / "samples"
WIKI = SAMPLES / "06-wiki"
PORT = 8765
TOKEN = "test-token-0123456789"


def client_for(root: Path, entry: str | None = None) -> TestClient:
    return TestClient(create_app(root, entry, Guard(PORT, TOKEN)), base_url=f"http://127.0.0.1:{PORT}",
                      headers={TOKEN_HEADER: TOKEN})


def hrefs(html: str) -> list[str]:
    return re.findall(r'<a [^>]*?href="([^"]*)"', html)


def srcs(html: str) -> list[str]:
    return re.findall(r'<img [^>]*?src="([^"]*)"', html)


# --- resolve ------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(("document", "folder"), [
    ("index.mdq", ""), ("guides/setup.md", "guides"), ("/guides/setup.md", "guides"), ("a/b/c.md", "a/b"),
])
def test_folder_of(document, folder):
    assert folder_of(document) == folder


@pytest.mark.parametrize(("href", "folder", "expected"), [
    # same document
    ("#first-week", "guides", Target("anchor", fragment="first-week", url="#first-week")),
    ("#caf%C3%A9", "", Target("anchor", fragment="caf%C3%A9", url="#caf%C3%A9")),
    # other documents, relative to the folder of the document holding the link
    ("setup.md", "guides", Target("document", "guides/setup.md", None, "/view/guides/setup.md")),
    ("setup.md#check", "guides", Target("document", "guides/setup.md", "check", "/view/guides/setup.md#check")),
    ("../index.mdq", "guides", Target("document", "index.mdq", None, "/view/index.mdq")),
    ("./a/../b.MD", "", Target("document", "b.MD", None, "/view/b.MD")),
    ("my%20notes.md", "", Target("document", "my notes.md", None, "/view/my%20notes.md")),
    ("setup.md?x=1#y", "g", Target("document", "g/setup.md", "y", "/view/g/setup.md#y")),
    # a leading / is the project root
    ("/guides/setup.md", "reference", Target("document", "guides/setup.md", None, "/view/guides/setup.md")),
    # folders open their index document
    ("guides/", "", Target("document", "guides/", None, "/view/guides/")),
    ("../", "guides", Target("document", "", None, "/view/")),
    # images and other files
    ("img/a.svg", "guides", Target("image", "guides/img/a.svg", None, "/doc/guides/img/a.svg")),
    ("../assets/A.PNG", "reference", Target("image", "assets/A.PNG", None, "/doc/assets/A.PNG")),
    ("data/team.yaml", "", Target("file", "data/team.yaml", None, "/source/data/team.yaml")),  # R2.4
    # external
    ("https://example.com/x", "", Target("external", url="https://example.com/x")),
    ("HTTP://example.com", "", Target("external", url="HTTP://example.com")),
    ("mailto:a@example.com", "", Target("external", url="mailto:a@example.com")),
])
def test_resolve(href, folder, expected):
    assert resolve(href, folder) == expected


@pytest.mark.parametrize("href", [
    "../outside.md", "../../x.md", "a/../../x.md", "/../x.md", "..", "%2e%2e/x.md",
    "javascript:alert(1)", "JaVaScRiPt:alert(1)", "data:text/html,x", "file:///etc/passwd", "vbscript:x",
    "//evil.example/x.md", "a\\..\\..\\x.md", "x%00.md",
])
def test_resolve_drops_what_leaves_the_root_or_is_not_a_web_link(href):
    assert resolve(href, "") == Target("invalid")


# --- render(document=...) ------------------------------------------------------------------------------------


def test_links_and_images_are_rewritten_for_the_reader():
    md = "[a](setup.md#x) [b](../index.mdq) [c](#here) [d](https://example.com) ![i](img/p.png)\n"
    html = render(md, document="guides/deploy.md")
    assert hrefs(html) == ["/view/guides/setup.md#x", "/view/index.mdq", "#here", "https://example.com"]
    assert srcs(html) == ["/doc/guides/img/p.png"]


def test_links_out_of_the_root_lose_their_href_but_keep_their_text():
    html = render("[up](../../etc/passwd.md) [js](javascript:alert(1)) ![x](../../x.png)\n", document="a/b.md")
    assert hrefs(html) == [] and srcs(html) == []
    assert ">up</a>" in html


def test_links_to_other_files_open_the_source_view():  # R2.4 (until then they lost their href)
    html = render("[data](data/team.yaml)\n", document="index.mdq")
    assert hrefs(html) == ["/source/data/team.yaml"]


def test_without_a_document_links_stay_as_written():
    # The standalone page (`mdq-reader render`) keeps relative links; its <base href> resolves them.
    html = render("[a](other.md#x) ![i](img/p.png)\n")
    assert hrefs(html) == ["other.md#x"] and srcs(html) == ["img/p.png"]


def test_remote_images_stay_dropped():
    html = render("![x](https://tracker.example/p.gif) ![y](//cdn.example/p.gif)\n", document="index.mdq")
    assert srcs(html) == []


def test_raw_html_links_are_rewritten_too():
    html = render('<a href="guides/setup.md">x</a> <img src="assets/a.svg">\n', document="index.mdq")
    assert hrefs(html) == ["/view/guides/setup.md"] and srcs(html) == ["/doc/assets/a.svg"]


def test_external_links_get_noopener():
    html = render("[d](https://example.com)\n", document="index.mdq")
    assert 'rel="noopener noreferrer"' in html


# --- the wiki sample through the API --------------------------------------------------------------------------


def test_wiki_index_links_point_at_wiki_documents():
    r = client_for(WIKI, "index.mdq").post("/api/render", json={}).json()
    docs = {h for h in hrefs(r["html"]) if h.startswith("/view/")}
    assert docs == {
        "/view/guides/setup.md", "/view/guides/setup.md#ready", "/view/guides/deploy.md#rolling-back",
        "/view/guides/deploy.md#rolling-forward", "/view/reference/glossary.md#terms",
        "/view/reference/api.md#endpoints",
    }
    # The section imported from reference/api.md keeps working links and image from the index's folder.
    assert srcs(r["html"]) == ["/doc/assets/overview.svg", "/doc/assets/flow.svg"]


def test_images_of_a_document_in_a_subfolder_are_served():
    c = client_for(WIKI)
    r = c.post("/api/render", json={"path": "guides/setup.md"}).json()
    assert srcs(r["html"]) == ["/doc/guides/img/laptop.svg"]
    assert c.get("/doc/guides/img/laptop.svg").status_code == 200
    r = c.post("/api/render", json={"path": "reference/api.md"}).json()
    assert srcs(r["html"]) == ["/doc/assets/flow.svg"]
    assert "/view/guides/deploy.md#rolling-back" in hrefs(r["html"])


def test_a_folder_link_opens_its_index_document():
    r = client_for(WIKI).post("/api/render", json={"path": ""}).json()
    assert r["path"] == "index.mdq" and r["diagnostics"] == []
    r = client_for(WIKI).post("/api/render", json={"path": "/"}).json()
    assert r["path"] == "index.mdq"


def test_a_folder_without_an_index_document_says_so():
    r = client_for(WIKI).post("/api/render", json={"path": "guides/"}).json()
    assert r["path"] == "guides/" and r["html"] == ""
    assert [d["code"] for d in r["diagnostics"]] == ["MDQ_READER_NO_INDEX"]


def test_a_folder_link_cannot_leave_the_root(tmp_path):
    (tmp_path / "index.md").write_text("# outside\n")
    root = tmp_path / "root"
    root.mkdir()
    r = client_for(root).post("/api/render", json={"path": "../"}).json()
    assert r["html"] == "" and [d["code"] for d in r["diagnostics"]] == ["MDQ_READER_NO_INDEX"]
