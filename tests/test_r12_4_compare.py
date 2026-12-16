"""R12.4: compare two versions. Tick two in the Versions tab and Compare: a line diff of their text (difflib),
added and removed lines coloured. A package is compared member by member. Comparing writes nothing."""
from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from mdq_reader.host.compare import diff_files, diff_text
from mdq_reader.host.versions import VersionStore
from r5_helpers import client

SAMPLES = Path(__file__).resolve().parents[1] / "samples"

ONE = b"# Plan\n\nalpha\nbeta\ngamma\n"
TWO = b"# Plan\n\nalpha\nBETA\ngamma\ndelta\n"


def ops(lines):
    return [(x["op"], x["text"]) for x in lines]


def test_diff_of_a_known_pair():
    assert ops(diff_text(ONE, TWO)) == [
        ("@", "@@ -1,5 +1,6 @@"), (" ", "# Plan"), (" ", ""), (" ", "alpha"), ("-", "beta"), ("+", "BETA"),
        (" ", "gamma"), ("+", "delta")]


def test_identical_texts_have_no_diff():
    assert diff_text(ONE, ONE) == []


def test_line_endings_do_not_count_as_changes():
    assert diff_text(b"a\nb\n", b"a\r\nb\r\n") == []


def test_lines_that_look_like_headers_are_kept():
    assert ops(diff_text(b"x\n-- a\n", b"x\n++ b\n"))[1:] == [(" ", "x"), ("-", "-- a"), ("+", "++ b")]


def test_files_added_removed_and_binary():
    diffs, truncated = diff_files({"a.md": b"1\n", "b.png": b"\x89", "gone.md": b"x\n", "same.md": b"s\n"},
                                  {"a.md": b"2\n", "b.png": b"\x88", "new.md": b"y\n", "same.md": b"s\n"},
                                  lambda n: n.endswith(".md"))
    assert [(d.name, d.status) for d in diffs] == [("a.md", "changed"), ("b.png", "binary"), ("gone.md", "removed"),
                                                   ("new.md", "added")]
    assert not truncated and diffs[1].lines == []


def test_a_huge_diff_is_cut_short(monkeypatch):
    from mdq_reader.host import compare
    monkeypatch.setattr(compare, "MAX_LINES", 50)
    diffs, truncated = compare.diff_files({"a.md": b"".join(b"%d\n" % i for i in range(500))}, {"a.md": b""},
                                          lambda n: True)
    assert truncated and len(diffs[0].lines) == 50


@pytest.fixture
def project(tmp_path):
    (tmp_path / "plan.md").write_bytes(ONE)
    store = VersionStore(tmp_path, lambda: "2026-12-15T10:00:00Z")
    store.save("plan.md", TWO, base=None)
    return tmp_path


def test_compare_api(project):
    c = client(project, "plan.md")
    before = (project / "plan.md").read_bytes()
    r = c.post("/api/versions/compare", json={"path": "plan.md", "a": "original", "b": "v0001"}).json()
    assert r["a"] == {"id": "original", "label": "Original"} and r["b"] == {"id": "v0001", "label": "Version 1"}
    assert not r["identical"] and len(r["files"]) == 1 and r["files"][0]["name"] == "plan.md"
    assert ("-", "beta") in ops(r["files"][0]["lines"]) and ("+", "delta") in ops(r["files"][0]["lines"])
    same = c.post("/api/versions/compare", json={"path": "plan.md", "a": "v0001", "b": "current"}).json()
    assert same["identical"] is True and same["files"] == []
    assert (project / "plan.md").read_bytes() == before


def test_compare_refuses_unknown_versions(project):
    c = client(project, "plan.md")
    r = c.post("/api/versions/compare", json={"path": "plan.md", "a": "original", "b": "v0009"})
    assert r.status_code == 404
    for bad in ["../x", "v1", "index.json"]:
        assert c.post("/api/versions/compare", json={"path": "plan.md", "a": bad, "b": "current"}).status_code == 422
    r = c.post("/api/versions/compare", json={"path": "../plan.md", "a": "original", "b": "current"})
    assert r.status_code in (403, 404)


def test_a_package_is_compared_member_by_member(tmp_path):
    shutil.copy(SAMPLES / "10-packages" / "report.mdq", tmp_path / "report.mdq")
    shutil.copy(SAMPLES / "11-package-shelf" / "field-guide.mdq", tmp_path / "other.mdq")
    VersionStore(tmp_path, lambda: "2026-12-15T10:00:00Z").save(
        "report.mdq", (tmp_path / "other.mdq").read_bytes(), base=None)
    c = client(tmp_path, None)
    r = c.post("/api/versions/compare", json={"path": "report.mdq", "a": "original", "b": "current"}).json()
    names = {f["name"] for f in r["files"]}
    assert "manifest.yaml" in names and r["file"] == "report.mdq"
    assert all(f["status"] in ("changed", "added", "removed", "binary") for f in r["files"])
    # R14.2: a member's path compares that member alone, here from the project folder's whole-package version
    inside = c.post("/api/versions/compare", json={"path": "report.mdq/manifest.yaml", "a": "project:original",
                                                     "b": "current"}).json()
    assert [f for f in r["files"] if f["name"] == "manifest.yaml"] == inside["files"]


def test_a_locked_encrypted_package_cannot_be_compared(tmp_path):
    shutil.copy(SAMPLES / "10-packages" / "secret.mdq.age", tmp_path / "secret.mdq.age")
    data = (tmp_path / "secret.mdq.age").read_bytes()
    VersionStore(tmp_path, lambda: "2026-12-15T10:00:00Z").save("secret.mdq.age", data, base=None)
    c = client(tmp_path, None)
    r = c.post("/api/versions/compare", json={"path": "secret.mdq.age", "a": "original", "b": "v0001"})
    assert r.status_code == 409
    assert c.post("/api/unlock", json={"path": "secret.mdq.age", "passphrase": "harbour cafe"}).status_code == 200
    r = c.post("/api/versions/compare", json={"path": "secret.mdq.age", "a": "original", "b": "v0001"}).json()
    assert r["identical"] is True


@pytest.mark.browser
def test_compare_in_the_page(serve, open_page, project):
    from playwright.sync_api import expect
    VersionStore(project, lambda: "2026-12-15T11:00:00Z").save("plan.md", b"# Plan\n\nomega\n", base=None)
    w = open_page(serve(project, "plan.md"))
    p = w.page
    p.keyboard.press("v")
    panel = p.locator("#mdqr-versions")
    button = panel.locator("button.compare-picked")
    expect(button).to_be_disabled()
    panel.locator("li[data-version=original] input.pick").check()
    expect(button).to_be_disabled()
    panel.locator("li[data-version=v0001] input.pick").check()
    expect(button).to_be_enabled()
    button.click()
    view = p.locator("#mdqr-compare")
    expect(view).to_be_visible()
    expect(p.locator("#mdqr-document")).to_be_hidden()
    expect(p.locator("#mdqr-compare-title")).to_have_text("plan.md: Original → Version 1")
    expect(view.locator("pre.diff .del")).to_have_text(["- beta"])
    expect(view.locator("pre.diff .add")).to_have_text(["+ BETA", "+ delta"])
    p.keyboard.press("Escape")
    expect(view).to_be_hidden()
    expect(p.locator("#mdqr-document h1")).to_have_text("Plan")

    panel.locator("li[data-version=v0001] input.pick").uncheck()
    panel.locator("li[data-version=current] input.pick").check()
    panel.locator("li[data-version=v0002] input.pick").check()
    panel.locator("li[data-version=original] input.pick").uncheck()
    button.click()
    expect(p.locator("#mdqr-compare-note")).to_have_text("identical")
    p.click("#mdqr-compare-close")
    expect(view).to_be_hidden()
    assert w.errors == [] and w.foreign == []
