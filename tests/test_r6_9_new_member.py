"""R6.9 New file in a package. Victor (2026-12-17): add new files to a package and edit them. The Explorer's unfolded
package ends with "New file…": a name (a document `.md` unless another ending is typed; `/` makes folders) adds the
member through the reader-side package writer, mdq opens the new package and reads the file back before anything is
written, and the new file opens. A taken or unsafe name is refused and nothing changes."""
import io
import shutil
import zipfile

import pytest

from mdq_reader.host.package_writer import PackageWriteError, add_member, member_name
from r5_helpers import SAMPLES, client, serve5  # noqa: F401
from r6_helpers import REPORT, report


@pytest.fixture
def root(tmp_path):
    (tmp_path / "report.mdq").write_bytes(report())
    (tmp_path / "plain.md").write_text("# Plain\n")
    return tmp_path


def members(data: bytes) -> dict[str, bytes]:
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        return {i.filename: z.read(i) for i in z.infolist()}


# --- the writer ---------------------------------------------------------------------------------------------------

def test_add_member_keeps_everything_else():
    before = report()
    after = add_member(before, "notes/day1.md", b"# Day 1\n")
    old, new = members(before), members(after)
    assert list(new) == [*old, "notes/day1.md"]
    assert all(new[n] == b for n, b in old.items())
    assert new["notes/day1.md"] == b"# Day 1\n"


@pytest.mark.parametrize("name", ["document.md", "DOCUMENT.MD", "sections", "sections/team.md/x.md",
                                  "manifest.yaml", "Manifest.YAML"])
def test_taken_names_are_refused(name):
    with pytest.raises(PackageWriteError):
        add_member(report(), name, b"")


@pytest.mark.parametrize("name", ["", "/abs.md", "../up.md", "a/../b.md", "a//b.md", "./a.md", "a\\b.md", "c:x.md",
                                  "a\x00.md", "a\n.md", "a/ lead.md", "trail /b.md", "dot.", ".mdq-reader/h.json",
                                  ".mdq-reader", "x" * 256 + ".md", "a?.md", "a*.md", "a|b.md"])
def test_unsafe_names_are_refused(name):
    with pytest.raises(PackageWriteError) as e:
        member_name(name)
    assert e.value.code in ("MDQ_READER_BAD_NAME",)


def test_good_names():
    assert member_name("notes.md") == "notes.md"
    assert member_name("  data/prices.yaml ") == "data/prices.yaml"
    assert member_name("Día 1 — notas.md") == "Día 1 — notas.md"


# --- the API ------------------------------------------------------------------------------------------------------

def test_new_document_member(root):
    c = client(root, None)
    r = c.post("/api/packages/members", json={"path": "report.mdq", "name": "Field notes"})
    assert r.status_code == 201
    body = r.json()
    assert body["path"] == "report.mdq/Field notes.md"
    assert "Field notes.md" in [f["name"] for f in body["package"]["files"]]
    new = members((root / "report.mdq").read_bytes())
    assert new["Field notes.md"] == b"# Field notes\n\n"
    assert all(new[n] == (b.encode() if isinstance(b, str) else b) for n, b in REPORT.items())
    # it opens and renders like any member
    page = c.post("/api/render", json={"path": "report.mdq/Field notes.md"}).json()
    assert "Field notes" in page["html"]


def test_new_text_member_from_a_member_path(root):
    c = client(root, None)
    r = c.post("/api/packages/members", json={"path": "report.mdq/sections/costs.md", "name": "data/extra.yaml"})
    assert r.status_code == 201 and r.json()["path"] == "report.mdq/data/extra.yaml"
    assert members((root / "report.mdq").read_bytes())["data/extra.yaml"] == b""


def test_refusals_write_nothing(root):
    c = client(root, None)
    before = (root / "report.mdq").read_bytes()
    taken = c.post("/api/packages/members", json={"path": "report.mdq", "name": "document.md"})
    assert taken.status_code == 409 and taken.json()["error"]["code"] == "MDQ_READER_NAME_TAKEN"
    bad = c.post("/api/packages/members", json={"path": "report.mdq", "name": "../escape.md"})
    assert bad.status_code == 400 and bad.json()["error"]["code"] == "MDQ_READER_BAD_NAME"
    ours = c.post("/api/packages/members", json={"path": "report.mdq", "name": ".mdq-reader/history/x.json"})
    assert ours.status_code == 400
    assert c.post("/api/packages/members", json={"path": "plain.md", "name": "x.md"}).status_code == 404
    assert c.post("/api/packages/members", json={"path": "../report.mdq", "name": "x.md"}).status_code == 404
    assert (root / "report.mdq").read_bytes() == before


def test_the_project_keeps_the_original(root):
    import json
    c = client(root, None)
    assert c.post("/api/packages/members", json={"path": "report.mdq", "name": "a.md"}).status_code == 201
    assert c.post("/api/packages/members", json={"path": "report.mdq", "name": "b.md"}).status_code == 201
    assert {"a.md", "b.md"} <= set(members((root / "report.mdq").read_bytes()))
    # like a member save (R14): the project folder keeps the package's original only
    index = json.loads((root / ".mdq-reader/versions/report.mdq/index.json").read_text())
    assert [e["id"] for e in index["entries"]] == ["original"]


def test_a_locked_package_is_refused(tmp_path):
    shutil.copytree(SAMPLES / "10-packages", tmp_path / "s")
    c = client(tmp_path / "s", None)
    before = (tmp_path / "s" / "secret.mdq.age").read_bytes()
    r = c.post("/api/packages/members", json={"path": "secret.mdq.age", "name": "x.md"})
    assert r.status_code == 423
    assert (tmp_path / "s" / "secret.mdq.age").read_bytes() == before


# --- the page ----------------------------------------------------------------------------------------------------

playwright_api = pytest.importorskip("playwright.sync_api")
expect = playwright_api.expect


@pytest.mark.browser
def test_new_file_from_the_explorer(serve5, open_page, tmp_path):  # noqa: F811
    root = tmp_path / "s"
    shutil.copytree(SAMPLES / "10-packages", root)
    w = open_page(serve5(root, "index.md"))
    p = w.page
    row = p.locator(".tree li.package", has=p.locator(".row .file", has_text="report.mdq"))
    row.locator(".fold").click()
    row.get_by_role("button", name="New file…").click()
    box = row.get_by_role("textbox", name="Name of the new file in report.mdq")
    box.fill("document.md")
    box.press("Enter")
    expect(row.locator(".new-member")).to_contain_text("Not added")  # taken
    box.fill("Field notes")
    box.press("Enter")
    expect(p.locator("#mdqr-path")).to_have_text("report.mdq/Field notes.md")
    expect(p.locator("#mdqr-document h1")).to_have_text("Field notes")
    expect(row.locator(".members .file", has_text="Field notes.md")).to_have_attribute("aria-current", "page")
    assert "Field notes.md" in members((root / "report.mdq").read_bytes())
    # a text file opens in the source view
    row.get_by_role("button", name="New file…").click()
    box = row.get_by_role("textbox", name="Name of the new file in report.mdq")
    box.fill("data/extra.csv")
    box.press("Enter")
    expect(row.locator(".members .data-file", has_text="data/extra.csv")).to_be_visible()
    # Escape closes the name box without adding anything
    row.get_by_role("button", name="New file…").click()
    row.get_by_role("textbox", name="Name of the new file in report.mdq").press("Escape")
    expect(row.get_by_role("button", name="New file…")).to_be_visible()
    assert [e for e in w.errors if "409" not in e] == []  # the taken name's answer is a 409, shown as a note
    assert w.foreign == [] and w.dialogs == []


@pytest.mark.browser
def test_a_new_member_can_be_edited_and_saved(serve5, open_page, tmp_path):  # noqa: F811
    root = tmp_path / "s"
    root.mkdir()
    (root / "index.md").write_text("# Home\n")
    (root / "report.mdq").write_bytes(report())
    w = open_page(serve5(root, "index.md"))
    p = w.page
    row = p.locator(".tree li.package", has=p.locator(".row .file", has_text="report.mdq"))
    row.locator(".fold").click()
    row.get_by_role("button", name="New file…").click()
    box = row.get_by_role("textbox", name="Name of the new file in report.mdq")
    box.fill("todo.md")
    box.press("Enter")
    expect(p.locator("#mdqr-path")).to_have_text("report.mdq/todo.md")
    p.get_by_role("button", name="Source").click()
    p.keyboard.press("e")
    content = p.locator("#mdqr-editor .cm-content")
    expect(content).to_be_visible()
    content.click()
    p.keyboard.press("ControlOrMeta+End")
    p.keyboard.type("- milk")
    p.keyboard.press("ControlOrMeta+s")
    expect(p.locator("#mdqr-status")).to_contain_text("Saved")
    assert b"- milk" in members((root / "report.mdq").read_bytes())["todo.md"]
    assert w.errors == []


def test_an_unlocked_encrypted_package_stays_encrypted(tmp_path):
    from mdq_reader.host.mdq_adapter import age_decrypt
    shutil.copy(SAMPLES / "10-packages" / "secret.mdq.age", tmp_path / "secret.mdq.age")
    c = client(tmp_path, None)
    assert c.post("/api/unlock", json={"path": "secret.mdq.age", "passphrase": "harbour cafe"}).json()["unlocked"]
    r = c.post("/api/packages/members", json={"path": "secret.mdq.age", "name": "private notes"})
    assert r.status_code == 201 and r.json()["path"] == "secret.mdq.age/private notes.md"
    data = (tmp_path / "secret.mdq.age").read_bytes()
    assert b"private notes" not in data  # written encrypted
    inner = members(age_decrypt(data, passphrase="harbour cafe"))
    assert inner["private notes.md"] == b"# private notes\n\n"


@pytest.mark.browser
def test_new_file_from_the_data_pane(serve5, open_page, tmp_path):  # noqa: F811
    """Victor (2026-12-18): "create file there", in the Package section of the Data pane on the right."""
    root = tmp_path / "s"
    root.mkdir()
    (root / "report.mdq").write_bytes(report())
    w = open_page(serve5(root, "report.mdq"))
    p = w.page
    section = p.locator(".mdqr-data-section", has=p.get_by_role("heading", name="Package"))
    expect(section.locator(".mdqr-members li")).to_have_count(5)  # the files; New file is below them
    section.get_by_role("button", name="New file…").click()
    box = section.get_by_role("textbox", name="Name of the new file in report.mdq")
    box.fill("ideas")
    box.press("Enter")
    expect(p.locator("#mdqr-path")).to_have_text("report.mdq/ideas.md")
    expect(p.locator("#mdqr-document h1")).to_have_text("ideas")
    section = p.locator(".mdqr-data-section", has=p.get_by_role("heading", name="Package"))
    expect(section.locator(".mdqr-members li")).to_have_count(6)
    expect(section.get_by_role("button", name="ideas.md")).to_have_attribute("aria-current", "page")
    assert "ideas.md" in members((root / "report.mdq").read_bytes())
    # the Explorer's list follows
    row = p.locator(".tree li.package", has=p.locator(".row .file", has_text="report.mdq"))
    expect(row.locator(".members .file", has_text="ideas.md")).to_be_visible()
    assert w.errors == [] and w.foreign == [] and w.dialogs == []
