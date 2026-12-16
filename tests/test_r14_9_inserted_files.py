"""R14.9 Files it reads: the Data tab lists the files a document imports, embeds and reads data from (what mdq
really read while compiling it, the document itself left out), each shown with one click or edited with its Edit
button. In a package the list names the members the document used."""
from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from r5_helpers import client

REPO = Path(__file__).resolve().parents[1]
SAMPLES = REPO / "samples"
STATIC = REPO / "src" / "mdq_reader" / "static"


@pytest.fixture
def handbook(tmp_path):
    shutil.copytree(SAMPLES / "02-team-handbook", tmp_path / "hb")
    return tmp_path / "hb"


@pytest.fixture
def shelf(tmp_path):
    shutil.copy(SAMPLES / "11-package-shelf" / "recipe.mdq", tmp_path / "recipe.mdq")
    return tmp_path


# --- the render answer ------------------------------------------------------------------------------------------

def test_the_answer_lists_the_files_it_read(handbook):
    r = client(handbook, None).post("/api/render", json={"path": "handbook/handbook.mdq"}).json()
    uses = r["uses"]
    for path in ("handbook/chapters/welcome.md", "handbook/chapters/process.md", "data/team.yaml"):
        assert path in uses
    assert "handbook/handbook.mdq" not in uses  # not the document itself
    assert len(uses) == len(set(uses))  # each once, although process.md is embedded twice
    assert all(path in r["files"] for path in uses)  # all of them are watched too (R13.4)


def test_missing_files_are_not_listed(tmp_path):
    (tmp_path / "doc.md").write_text("# Doc\n\n![[here.md]]\n")
    (tmp_path / "here.md").write_text("Here.\n")
    r = client(tmp_path, None).post("/api/render", json={"path": "doc.md"}).json()
    assert r["uses"] == ["here.md"]  # mdq also looked for settings files that are not there


def test_a_package_lists_the_members_it_used(shelf):
    c = client(shelf, None)
    r = c.post("/api/render", json={"path": "recipe.mdq", "inputs": {"servings": "4"}}).json()
    assert r["html"], r["diagnostics"]
    assert "recipe.mdq/parts/notes.md" in r["uses"]
    assert not any(u.startswith("recipe.mdq/.mdq-reader/") for u in r["uses"])
    assert r["files"] == {"recipe.mdq": r["files"]["recipe.mdq"]}  # still watched as one file


def test_paths_are_shown_as_text_only():
    js = (STATIC / "uses.js").read_text()
    assert "innerHTML" not in js and "insertAdjacentHTML" not in js


# --- in the browser --------------------------------------------------------------------------------------------

@pytest.mark.browser
def test_the_data_tab_shows_and_edits_them(serve, open_page, handbook):
    from playwright.sync_api import expect
    w = open_page(serve(handbook, "handbook/handbook.mdq"))
    p = w.page
    p.locator("#mdqr-tab-data").click()
    uses = p.get_by_role("list", name="Files this document reads")
    expect(uses).to_be_visible()
    row = uses.locator("li", has_text="chapters/welcome.md")
    expect(row.locator(".kind")).to_have_text("document")
    expect(uses.locator("li", has_text="data/team.yaml").locator(".kind")).to_have_text("data")

    row.locator("button.use").click()  # show its source
    expect(p.locator("#mdqr-source")).to_be_visible()
    expect(p.locator("#mdqr-source-path")).to_have_text("handbook/chapters/welcome.md")

    p.locator("#mdqr-tab-data").click()
    row.get_by_role("button", name="Edit handbook/chapters/welcome.md").click()  # edit it
    expect(p.locator("#mdqr-editor .cm-content")).to_be_visible()
    expect(p.locator("#mdqr-edit-file")).to_have_value("handbook/chapters/welcome.md")
    assert w.errors == []
