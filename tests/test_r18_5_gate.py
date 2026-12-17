"""R18.5 Gate. Every document of the samples can be read by the Properties tab, and a property set then removed, or a
key renamed and named back, gives the file back byte for byte (mdq changes only the key's lines). Nothing is written
by the API. The Properties tab of the sources sample opens with no request leaving the page's own server."""
from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from mdq_reader.host.mdq_adapter import read_metadata
from r5_helpers import SAMPLES, client


def documents() -> list[Path]:
    found = []
    for f in sorted(SAMPLES.rglob("*")):
        if not f.is_file() or f.suffix.lower() not in (".md", ".mdq"):
            continue
        data = f.read_bytes()
        if data.startswith((b"PK\x03\x04", b"age-encryption")):
            continue  # packages: one page each, saved through the package writer (R13.7)
        try:
            data.decode("utf-8")
        except UnicodeDecodeError:
            continue  # not UTF-8 (a problem sample): the editor does not open it either
        found.append(f)
    return found


DOCS = documents()


def test_there_are_samples():
    assert len(DOCS) >= 20


@pytest.mark.parametrize("doc", DOCS, ids=[str(d.relative_to(SAMPLES)) for d in DOCS])
def test_set_then_remove_is_byte_exact(tmp_path, doc):
    folder = tmp_path / "s"
    shutil.copytree(doc.parent, folder)
    name = doc.name
    original = (folder / name).read_text(encoding="utf-8")
    c = client(folder, name)

    def post(**body):
        r = c.post("/api/metadata", json={"path": name, "text": original, **body})
        assert r.status_code == 200, r.text
        return r.json()

    read = post()
    if read["metadata"] is None:  # mdq cannot read its front matter (a problem sample): nothing is offered
        assert read["problem"] is not None
        return
    key = "r18_gate_key"
    assert key not in read["metadata"]
    added = post(op="set", key=[key], value="Gate")["text"]
    assert f"{key}: Gate" in added
    back = c.post("/api/metadata", json={"path": name, "text": added, "op": "remove", "key": [key]}).json()["text"]
    assert back == original
    if read["metadata"]:
        first = next(iter(read["metadata"]))
        renamed = post(op="rename", key=[first], new_name=key)
        if renamed["changed"]:
            again = c.post("/api/metadata", json={"path": name, "text": renamed["text"], "op": "rename",
                                                  "key": [key], "new_name": first}).json()
            assert again["text"] == original
    meta, problem = read_metadata(original)
    assert problem is None and meta == read["metadata"]
    assert (folder / name).read_text(encoding="utf-8") == original  # the API never writes


@pytest.mark.browser
def test_the_sources_sample_stays_offline(serve, open_page, tmp_path):
    from playwright.sync_api import expect
    # a copy without .mdq-reader/: values recorded by a Refresh in the checkout (ignored by git) are not the sample's
    folder = tmp_path / "s"
    shutil.copytree(SAMPLES / "09-sources", folder, ignore=shutil.ignore_patterns(".mdq-reader"))
    w = open_page(serve(folder, "index.mdq"))
    p = w.page
    expect(p.locator(".mdqr-needs-refresh")).to_be_visible()
    p.keyboard.press("i")
    rows = p.locator("#mdqr-properties").get_by_role("list", name="Sources").locator("li")
    expect(rows).to_have_count(4)
    expect(rows.first).to_contain_text("json from crates.io")
    expect(p.locator("#mdqr-properties input[name=title]")).to_have_value("Crate watch")
    assert w.errors == [] and w.foreign == []


@pytest.mark.browser
def test_two_quick_changes_never_race(serve, open_page, tmp_path):
    """WebKit run: a field emptied and typed again at once removed the key AFTER setting it. Changes now run one after
    the other, each on the text the one before left."""
    from playwright.sync_api import expect
    (tmp_path / "d.md").write_text("---\ntitle: Notes\nauthor: Ana\n---\n# Notes\n")
    w = open_page(serve(tmp_path, "d.md"))
    p = w.page
    expect(p.locator("#mdqr-document h1")).to_have_text("Notes")
    p.keyboard.press("i")
    p.locator("#mdqr-lock").click()
    panel = p.locator("#mdqr-properties")
    expect(panel.locator("input[name=title]")).not_to_have_attribute("readonly", "")
    p.evaluate("""() => {
      const set = (name, value) => {
        const input = document.querySelector(`#mdqr-properties input[name=${name}]`);
        input.value = value;
        input.dispatchEvent(new Event("change"));
      };
      set("title", "");  // removed...
      set("title", "Field notes");  // ...and set again at once (the old input still in the page)
      set("lang", "en");
    }""")
    expect(p.locator("#mdqr-status")).to_have_text("Language changed")  # the last of the three, after the others
    expect(panel.locator("input[name=lang]")).to_have_value("en")
    expect(panel.locator("input[name=title]")).to_have_value("Field notes")
    p.keyboard.press("ControlOrMeta+s")
    expect(p.locator("#mdqr-status")).to_have_text("Saved as Version 1")
    text = (tmp_path / "d.md").read_text()
    assert "title: Field notes\n" in text and "lang: en\n" in text and "author: Ana\n" in text
    assert w.errors == []
