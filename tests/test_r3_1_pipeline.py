"""R3.1: two renderers. "rich" renders MDQ's rich constructs (compiled with mdq's `rich` export profile when this
mdq has it); "plain" shows mdq's plain-Markdown fallbacks (profile `gfm`). API: `POST /api/render {mode}`; page: the
Plain button (P); dev tool: `mdq-reader render --plain`."""
import pytest
from fastapi.testclient import TestClient

import r3_fixtures
from mdq_reader.api.app import create_app
from mdq_reader.api.security import Guard
from mdq_reader.cli import main
from mdq_reader.host import mdq_adapter
from mdq_reader.host.mdq_adapter import compile_file, rich_profile_supported
from mdq_reader.render.html import render

TOKEN = "t" * 43
RICH_DOC = """---
mdq: "0.1"
---
> [!TIP]
> ==Try== it.

:::details {title="More"}
Body
:::
"""


@pytest.fixture
def project(tmp_path):
    (tmp_path / "doc.mdq").write_text(RICH_DOC, encoding="utf-8")
    return tmp_path


def client_for(root, entry="doc.mdq"):
    return TestClient(create_app(root, entry, Guard(8000, TOKEN)), base_url="http://127.0.0.1:8000",
                      headers={"X-MDQ-Token": TOKEN})


@pytest.mark.parametrize("fixture", r3_fixtures.load("r3_1"), ids=lambda f: f.file)
def test_shared_fixtures(fixture):
    r3_fixtures.check(fixture)


def test_plain_mode_uses_mdq_fallbacks(project):
    out = compile_file(project, "doc.mdq", rich=False)
    assert out.profile == "gfm"
    assert "> **Tip**" in out.markdown and "## More" in out.markdown and "==" not in out.markdown


def test_rich_mode_keeps_constructs_when_mdq_can(project):
    out = compile_file(project, "doc.mdq", rich=True)
    if rich_profile_supported():
        assert out.profile == "rich"
        assert "> [!TIP]" in out.markdown and ":::details" in out.markdown
    else:
        assert out.profile == "gfm"


def test_old_mdq_falls_back_to_gfm(project, monkeypatch):
    monkeypatch.setattr(mdq_adapter, "rich_profile_supported", lambda: False)
    out = compile_file(project, "doc.mdq", rich=True)
    assert out.profile == "gfm" and "> **Tip**" in out.markdown


def test_failed_compile_reports_profile(tmp_path):
    (tmp_path / "bad.md").write_text("{{nope}}\n")
    out = compile_file(tmp_path, "bad.md", rich=True)
    assert not out.ok and out.profile in ("rich", "gfm")


def test_plain_renderer_is_unchanged_from_r2():
    md = "# T\n\n> q\n\n:::details\nx\n:::\n\n==y== $z$\n"
    html = render(md, rich=False)
    assert ":::details" in html and "==y==" in html and "$z$" in html


def test_api_mode(project):
    c = client_for(project)
    rich = c.post("/api/render", json={}).json()
    plain = c.post("/api/render", json={"mode": "plain"}).json()
    assert rich["mode"] == "rich" and plain["mode"] == "plain"
    assert plain["rich_profile"] is False
    assert rich["rich_profile"] is rich_profile_supported()
    assert "<strong>Tip</strong>" in plain["html"]
    assert rich["diagnostics"] == plain["diagnostics"] == []
    assert c.get("/api/health").json()["rich_profile"] is rich_profile_supported()


@pytest.mark.parametrize("mode", ["fancy", "", None, 1])
def test_api_rejects_unknown_mode(project, mode):
    assert client_for(project).post("/api/render", json={"mode": mode}).status_code == 422


def test_dev_tool_plain_flag(project, tmp_path, capsys):
    out = tmp_path / "out.html"
    assert main(["render", str(project / "doc.mdq"), "-o", str(out), "--plain"]) == 0
    assert "<strong>Tip</strong>" in out.read_text()


@pytest.mark.browser
def test_page_plain_toggle(project, serve, open_page):
    from playwright.sync_api import expect

    w = open_page(serve(project, "doc.mdq"))
    page = w.page
    plain = page.locator("#mdqr-view")  # R11.2: the view switcher (Rendered -> Plain -> Source)
    expect(plain).to_have_attribute("data-view", "rendered")
    page.keyboard.press("p")
    expect(plain).to_have_attribute("data-view", "plain")
    expect(page.locator("#mdqr-document strong", has_text="Tip")).to_be_visible()
    expect(page.locator("#mdqr-document h2", has_text="More")).to_be_visible()  # details -> heading (fallback)
    page.keyboard.press("p")
    expect(plain).to_have_attribute("data-view", "rendered")
    assert w.errors == [] and w.foreign == []
