"""R15.1 The block surface. Victor (2026-12-16): "Any view should be allowed split pane and editing, even rendered."
Unlocked, a rendered view (Rendered or MD native) shows the file as blocks on the left, built from mdq's outline of
the editor's text (POST /api/blocks); Source shows the editor. Split adds the live rendered result on the right."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from mdq_reader.api.app import create_app
from mdq_reader.api.security import Guard
from r5_helpers import TOKEN
from r5_helpers import client as make_client

DOC = """---
title: Notes
---
# Notes

Some *text* with {{document.title}}.

:::details{summary="More"}
Inside.
:::

- one
- two
"""


@pytest.fixture
def project(tmp_path):
    (tmp_path / "index.md").write_text(DOC)
    (tmp_path / "data.yaml").write_text("a: 1\n")
    return tmp_path


@pytest.fixture
def client(project):
    return make_client(project, "index.md")


def blocks(client, text, **extra):
    r = client.post("/api/blocks", json={"path": "index.md", "text": text, **extra})
    assert r.status_code == 200, r.text
    return r.json()


def test_each_block_has_its_lines_and_html(client):
    answer = blocks(client, DOC)
    assert answer["problem"] is None
    kinds = [(b["kind"], b["start_line"], b["end_line"], b["parent"]) for b in answer["blocks"]]
    assert kinds[0] == ("front_matter", 1, 3, None)
    assert kinds[1] == ("heading", 4, 4, None)
    assert kinds[2] == ("paragraph", 6, 6, None)
    container = answer["blocks"][3]
    assert (container["kind"], container["name"], container["html"]) == ("container", "details", None)
    assert ["summary", "More"] in container["attrs"]
    inside = answer["blocks"][4]
    assert inside["parent"] == 3 and "Inside." in inside["html"]
    assert answer["blocks"][1]["html"].startswith("<h1")
    assert "<em>text</em>" in answer["blocks"][2]["html"]


def test_nothing_is_evaluated_and_front_matter_is_text(client):
    answer = blocks(client, DOC)
    assert answer["blocks"][0]["source"] == "---\ntitle: Notes\n---"
    assert answer["blocks"][0]["html"] is None
    assert "{{document.title}}" in answer["blocks"][2]["html"]  # as written, not compiled


def test_block_html_is_sanitised(client):
    answer = blocks(client, "Hi <script>alert(1)</script><img src=x onerror=alert(1)>\n")
    html = answer["blocks"][0]["html"]
    assert "<script" not in html and "onerror" not in html


def test_a_text_mdq_cannot_outline_is_a_problem(client):
    answer = blocks(client, ":::details\nnever closed\n")
    assert answer["blocks"] == []
    assert answer["problem"]["code"].startswith("MDQ_")


def test_the_request_is_checked(client, project):
    assert client.post("/api/blocks", json={"path": "index.md"}).status_code in (400, 422)
    assert client.post("/api/blocks", json={"path": "index.md", "text": "", "x": 1}).status_code in (400, 422)
    app = create_app(project, "index.md", Guard(8765, TOKEN))
    body = {"path": "index.md", "text": "# Hi\n"}
    assert TestClient(app, base_url="http://127.0.0.1:8765").post("/api/blocks", json=body).status_code == 401
    wrong = TestClient(app, base_url="http://evil.example:8765", headers={"X-MDQ-Token": TOKEN})
    assert wrong.post("/api/blocks", json=body).status_code == 400


def test_plain_mode_renders_with_the_fallbacks(client):
    rich = blocks(client, "Some ==marked== text\n", mode="rich")["blocks"][0]["html"]
    plain = blocks(client, "Some ==marked== text\n", mode="plain")["blocks"][0]["html"]
    assert isinstance(rich, str) and isinstance(plain, str)


@pytest.mark.browser
def test_unlocking_rendered_shows_blocks(serve, open_page, project):
    from playwright.sync_api import expect
    w = open_page(serve(project, "index.md"))
    p = w.page
    expect(p.locator("#mdqr-document h1")).to_have_text("Notes")
    p.locator("#mdqr-lock").click()
    surface = p.locator("#mdqr-blocks")
    expect(surface).to_be_visible()
    expect(p.locator("#mdqr-editor")).to_be_hidden()
    expect(p.locator("#mdqr-view")).to_have_attribute("data-view", "rendered")  # the view stays
    expect(surface.locator("[data-mdq-block] h1")).to_have_text("Notes")
    expect(surface.locator(".kind-front_matter pre")).to_contain_text("title: Notes")
    expect(surface.locator(".kind-container .container-body [data-mdq-block]")).to_contain_text("Inside.")
    expect(p.locator("#mdqr-document")).to_be_hidden()  # no split: the blocks alone
    assert w.errors == []


@pytest.mark.browser
def test_split_shows_the_live_result_beside_the_blocks(serve, open_page, project):
    from playwright.sync_api import expect
    w = open_page(serve(project, "index.md"))
    p = w.page
    p.locator("#mdqr-lock").click()
    expect(p.locator("#mdqr-blocks [data-mdq-block]").first).to_be_visible()
    p.locator("#mdqr-split").click()
    expect(p.locator("#mdqr-content, .content").first).to_have_class("content editing split")
    expect(p.locator("#mdqr-blocks")).to_be_visible()
    expect(p.locator("#mdqr-document h1")).to_have_text("Notes")
    # the compiled result: the variable is evaluated there, not in the blocks
    expect(p.locator("#mdqr-document")).to_contain_text("Some text with Notes")
    expect(p.locator("#mdqr-blocks")).to_contain_text("{{document.title}}")
    assert w.errors == []


@pytest.mark.browser
def test_the_switch_moves_between_blocks_and_editor_while_editing(serve, open_page, project):
    from playwright.sync_api import expect
    w = open_page(serve(project, "index.md"))
    p = w.page
    p.locator("#mdqr-lock").click()
    expect(p.locator("#mdqr-blocks")).to_be_visible()
    p.get_by_role("button", name="Source").click()
    expect(p.locator("#mdqr-editor .cm-content")).to_be_visible()
    expect(p.locator("#mdqr-blocks")).to_be_hidden()
    expect(p.locator("#mdqr-lock")).to_have_attribute("aria-pressed", "true")  # still editing
    # an edit in the source shows in the blocks
    p.locator("#mdqr-editor .cm-content").click()
    p.keyboard.press("ControlOrMeta+End")
    p.keyboard.type("\nA new line\n")
    p.get_by_role("button", name="MD native").click()
    expect(p.locator("#mdqr-view")).to_have_attribute("data-view", "plain")
    expect(p.locator("#mdqr-blocks")).to_contain_text("A new line")
    p.get_by_role("button", name="Rendered").click()
    expect(p.locator("#mdqr-blocks")).to_contain_text("A new line")
    assert w.errors == []


@pytest.mark.browser
def test_locking_a_rendered_view_shows_the_document(serve, open_page, project):
    from playwright.sync_api import expect
    w = open_page(serve(project, "index.md"))
    p = w.page
    p.locator("#mdqr-lock").click()
    expect(p.locator("#mdqr-blocks")).to_be_visible()
    p.locator("#mdqr-lock").click()
    expect(p.locator("#mdqr-lock")).to_have_attribute("aria-pressed", "false")
    expect(p.locator("#mdqr-edit")).to_be_hidden()
    expect(p.locator("#mdqr-source")).to_be_hidden()
    expect(p.locator("#mdqr-document h1")).to_have_text("Notes")
    expect(p.locator("#mdqr-view")).to_have_attribute("data-view", "rendered")
    assert w.errors == []


@pytest.mark.browser
def test_a_data_file_or_a_broken_text_is_edited_as_source(serve, open_page, project):
    from playwright.sync_api import expect
    (project / "broken.md").write_text(":::details\nnever closed\n")
    w = open_page(serve(project, "broken.md"))
    p = w.page
    p.locator("#mdqr-lock").click()
    expect(p.locator("#mdqr-blocks-note")).to_contain_text("Shown as source")
    expect(p.locator("#mdqr-editor .cm-content")).to_be_visible()
    expect(p.locator("#mdqr-blocks")).to_be_hidden()
    # fixed in the editor: the blocks come back
    p.locator("#mdqr-editor .cm-content").click()
    p.keyboard.press("ControlOrMeta+End")
    p.keyboard.type(":::\n")
    expect(p.locator("#mdqr-blocks")).to_be_visible()
    expect(p.locator("#mdqr-blocks-note")).to_be_hidden()
    assert w.errors == []
