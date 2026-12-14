"""R9.8 (from Victor's WebKit run): a dropped FILE is read with getAsFile(), never through its file-system entry,
which WebKit can give without a file behind it ("Path does not exist"). Folders still use entries."""
from __future__ import annotations

import re

import pytest
from playwright.sync_api import expect

from test_r9_5_drop_explorer import project  # noqa: F401  (fixture)

ROOTS = """async () => {
  const { droppedRoots } = await import("/static/drop.js");
  const broken = { isDirectory: false, isFile: true, name: "a.md", file: (ok, fail) => fail(new Error("Path does not exist")) };
  const folder = { isDirectory: true, isFile: false, name: "dir", createReader: () => ({ readEntries: (ok) => ok([]) }) };
  const file = new File(["x"], "a.md");
  const items = [
    { kind: "file", webkitGetAsEntry: () => broken, getAsFile: () => file },
    { kind: "file", webkitGetAsEntry: () => folder, getAsFile: () => null },
    { kind: "file", webkitGetAsEntry: () => broken, getAsFile: () => null },
    { kind: "string", webkitGetAsEntry: () => null, getAsFile: () => null },
  ];
  const roots = droppedRoots({ items, files: [] });
  return roots.map((r) => (r.file ? "file:" + r.file.name : "entry:" + r.entry.name));
}"""


@pytest.mark.browser
def test_files_are_taken_as_files_and_folders_as_entries(serve, open_page, project):  # noqa: F811
    w = open_page(serve(project, "index.mdq"))
    expect(w.page.locator("#mdqr-status")).to_have_text(re.compile(r"^Rendered"))
    assert w.page.evaluate(ROOTS) == ["file:a.md", "entry:dir", "entry:a.md"]
