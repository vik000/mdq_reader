"""R17.13 An embed's card shows the embedded file's unsaved edits, as the preview does. On Victor's Mac a formula
typed (not yet saved) in the embedded file showed in the preview but not on the card, which read the file on disk."""
from __future__ import annotations

import pytest

DOC = "# Notes\n\n![[part.md]]\n\nEnd.\n"


@pytest.fixture
def project(tmp_path):
    (tmp_path / "index.md").write_text(DOC)
    (tmp_path / "part.md").write_text("Part on disk.\n")
    return tmp_path


@pytest.fixture
def client(project):
    from fastapi.testclient import TestClient

    from mdq_reader.api.app import create_app
    from mdq_reader.api.security import Guard
    token = "t" * 43
    app = create_app(project, "index.md", Guard(8765, token))
    return TestClient(app, base_url="http://127.0.0.1:8765", headers={"X-MDQ-Token": token})


def test_the_api_takes_the_unsaved_text(client, project):
    r = client.post("/api/embed", json={"path": "part.md", "text": "# Typed\n\nNot saved.\n"})
    got = r.json()
    assert got["text"] == "# Typed\n\nNot saved." and "Not saved." in got["html"]
    assert [h["title"] for h in got["headings"]] == ["Typed"]
    assert (project / "part.md").read_text() == "Part on disk.\n"  # nothing written
    r = client.post("/api/embed", json={"path": "part.md", "heading": "Typed", "text": "# Typed\n\nNot saved.\n"})
    assert r.json()["text"] == "# Typed\n\nNot saved."
    assert client.post("/api/embed", json={"path": "part.md"}).json()["text"] == "Part on disk."
    # a file that is not there is still refused, whatever text comes with it
    missing = client.post("/api/embed", json={"path": "nowhere.md", "text": "x"}).json()
    assert missing["problem"] is not None and missing["text"] is None
    r = client.post("/api/embed", json={"path": "part.md", "text": "x" * 5_000_000})
    assert r.status_code == 422


@pytest.mark.browser
def test_the_card_shows_unsaved_edits(serve, open_page, project):
    from playwright.sync_api import expect
    w = open_page(serve(project, "index.md"))
    p = w.page
    expect(p.locator("#mdqr-document h1")).to_have_text("Notes")
    p.get_by_role("button", name="Source").click()
    p.keyboard.press("e")
    editor = p.locator("#mdqr-editor .cm-content")
    expect(editor).to_be_visible()
    picker = p.locator("#mdqr-edit-file")
    picker.select_option("part.md")
    expect(editor).to_have_text("Part on disk.")
    editor.click()
    p.keyboard.press("ControlOrMeta+End")
    p.keyboard.type("Typed, not saved.")
    picker.select_option("index.md")
    expect(editor).to_contain_text("# Notes")
    p.get_by_role("button", name="Rendered").click()  # the blocks: the embed is a card
    card = p.locator("#mdqr-blocks .embed-card")
    expect(card.locator(".embed-body")).to_contain_text("Typed, not saved.")
    assert (project / "part.md").read_text() == "Part on disk.\n"
    assert w.errors == []
