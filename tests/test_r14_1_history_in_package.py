"""R14.1 History inside the package: saving a member of a `.mdq` package records the save in the package's own
history, `.mdq-reader/history/<member>.json` inside the ZIP (R12.8 rules: the original, the latest and every 20th
version whole, the rest diffs). The project folder keeps only the package's original. mdq still opens the package,
and the reader's own data is not listed as one of the package's files."""
from __future__ import annotations

import hashlib
import io
import json
import shutil
import zipfile
from itertools import count
from pathlib import Path

import pytest

from mdq_reader.host import package_history as ph
from mdq_reader.host.package_writer import PackageWriteError, rewrite, strip_reader_data
from mdq_reader.host.versions import VersionError
from r5_helpers import client

REPO = Path(__file__).resolve().parents[1]
REPORT = REPO / "samples" / "10-packages" / "report.mdq"
DOC = "report.mdq/document.md"
HISTORY = ".mdq-reader/history/document.md.json"


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def clock():
    n = count()
    return lambda: f"2026-12-16T10:{next(n) // 60:02d}:{next(n) % 60:02d}Z"


@pytest.fixture
def project(tmp_path):
    shutil.copy(REPORT, tmp_path / "report.mdq")
    return tmp_path


def put(c, path, body, base, note=""):
    return c.put("/api/file", params={"path": path, "base": base, "note": note}, content=body)


def members(data: bytes) -> dict[str, bytes]:
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        return {i.filename: z.read(i) for i in z.infolist()}


# --- the history itself -----------------------------------------------------------------------------------------

def text(n: int) -> bytes:
    return "".join(f"line {i}{' changed' if i == n % 40 else ''}\n" for i in range(40)).encode()


def test_every_version_is_rebuilt_exactly_and_checkpoints_stay_whole():
    entries, tick = [], clock()
    for n in range(1, 46):
        entries, v = ph.record(entries, "a.md", text(n - 1), text(n), f"save {n}", tick)
        assert v.id == f"v{n:04d}"
    assert [e.version.id for e in entries][:2] == ["original", "v0001"]
    whole = [e.version.id for e in entries if e.version.stored == "full"]
    assert whole == ["original", "v0020", "v0040", "v0045"]
    for e in entries:
        assert ph.read(entries, e.version.id, "a.md") == (text(0) if e.version.id == "original"
                                                          else text(e.version.number))
    again = ph.parse(ph.dump("a.md", entries), "a.md")
    assert again == entries


def test_changed_outside_the_reader_is_kept():
    entries, _ = ph.record([], "a.md", b"one\n", b"two\n", "", clock())
    entries, v = ph.record(entries, "a.md", b"edited elsewhere\n", b"three\n", "", clock())
    assert [e.version.note for e in entries] == ["before the first change", "", "changed outside the reader", ""]
    assert ph.read(entries, "v0002", "a.md") == b"edited elsewhere\n" and v.id == "v0003"


def test_only_text_keeps_a_history():
    with pytest.raises(VersionError, match="UTF-8"):
        ph.record([], "a.md", b"ok\n", b"\xff\xfe", "", clock())


@pytest.mark.parametrize("damage", [
    lambda d: d.replace(b'"member": "a.md"', b'"member": "b.md"'),
    lambda d: d.replace(b"two", b"TWO"),  # text no longer matches its hash
    lambda d: d.replace(b'"version": 1', b'"version": 2', 1),
    lambda d: b"not json",
    lambda d: d.replace(b'"text": "two', b'"nottext": "two', 1),
])
def test_a_damaged_history_is_reported_never_shown(damage):
    entries, _ = ph.record([], "a.md", b"one\n", b"two\n", "", clock())
    raw = damage(ph.dump("a.md", entries))
    with pytest.raises(VersionError) as e:
        ph.read(ph.parse(raw, "a.md"), "v0001", "a.md")
    assert e.value.code == "MDQ_READER_BAD_VERSIONS" and "Share without history" in str(e.value)


def test_a_damaged_diff_is_reported():
    entries, tick = [], clock()
    for n in range(1, 4):
        entries, _ = ph.record(entries, "a.md", text(n - 1), text(n), "", tick)
    assert entries[1].version.stored == "diff"
    raw = json.loads(ph.dump("a.md", entries))
    raw["entries"][1]["diff"]["ops"] = [["=", 0, 999]]
    with pytest.raises(VersionError, match="cannot be rebuilt"):
        ph.read(ph.parse(json.dumps(raw).encode(), "a.md"), "v0001", "a.md")


# --- the writer -------------------------------------------------------------------------------------------------

def test_reader_data_is_added_replaced_and_removed_only_under_its_folder():
    data = REPORT.read_bytes()
    added = rewrite(data, {HISTORY: b"{}"})
    assert list(members(added))[-1] == HISTORY and members(added)[HISTORY] == b"{}"
    assert members(rewrite(added, {HISTORY: b"[]"}))[HISTORY] == b"[]"
    assert HISTORY not in members(rewrite(added, {HISTORY: None}))
    assert strip_reader_data(added) == rewrite(added, {HISTORY: None})
    with pytest.raises(PackageWriteError, match="no member"):
        rewrite(data, {"new.md": b"x"})
    with pytest.raises(PackageWriteError, match="reader's own"):
        rewrite(data, {"document.md": None})


def test_very_compressible_history_is_stored_uncompressed():
    data = rewrite(REPORT.read_bytes(), {HISTORY: b"a" * 200_000, ".mdq-reader/history/x.json": b"{}"})
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        assert z.getinfo(HISTORY).compress_type == zipfile.ZIP_STORED
        assert z.getinfo(".mdq-reader/history/x.json").compress_type == zipfile.ZIP_DEFLATED


# --- saving through the API -------------------------------------------------------------------------------------

def save(c, project, change, note=""):
    base = sha((project / "report.mdq").read_bytes())
    src = c.post("/api/source", json={"path": DOC}).json()
    r = put(c, DOC, change(src["text"]).encode(), base, note)
    assert r.status_code == 200, r.text
    return r.json()


def test_saves_are_recorded_inside_the_package(project):
    c = client(project, None)
    first = save(c, project, lambda t: t + "\nOne.\n", "first")
    second = save(c, project, lambda t: t + "Two.\n", "second")
    assert (first["version"]["label"], second["version"]["label"]) == ("Version 1", "Version 2")
    saved = (project / "report.mdq").read_bytes()
    assert second["sha256"] == sha(saved)
    inside = members(saved)
    assert len(inside) == len(members(REPORT.read_bytes())) + 1  # one history member, however many saves
    history = ph.parse(inside[HISTORY], "document.md")
    assert [e.version.note for e in history] == ["before the first change", "first", "second"]
    assert ph.read(history, "original", "document.md") == members(REPORT.read_bytes())["document.md"]
    assert ph.read(history, "v0002", "document.md") == inside["document.md"]
    # the project folder keeps the package's original only
    index = json.loads((project / ".mdq-reader/versions/report.mdq/index.json").read_text())
    assert [e["id"] for e in index["entries"]] == ["original"]


def test_mdq_still_opens_it_and_the_history_is_not_a_package_file(project):
    c = client(project, None)
    save(c, project, lambda t: t + "\nOne.\n")
    r = c.post("/api/render", json={"path": DOC}).json()
    assert "One." in r["html"] and not [d for d in r["diagnostics"] if d["severity"] == "error"]
    assert not [f for f in r["package"]["files"] if f["name"].startswith(".mdq-reader/")]


def test_a_member_changed_by_another_program_is_kept(project):
    c = client(project, None)
    save(c, project, lambda t: t + "\nOne.\n")
    data = (project / "report.mdq").read_bytes()
    (project / "report.mdq").write_bytes(rewrite(data, {"document.md": members(data)["document.md"] + b"Else.\n"}))
    save(c, project, lambda t: t + "Mine.\n")
    history = ph.parse(members((project / "report.mdq").read_bytes())[HISTORY], "document.md")
    assert [e.version.note for e in history][-2:] == ["changed outside the reader", ""]


def test_the_history_member_itself_is_never_saved_directly(project):
    c = client(project, None)
    save(c, project, lambda t: t + "\nOne.\n")
    base = sha((project / "report.mdq").read_bytes())
    r = put(c, f"report.mdq/{HISTORY}", b"{}", base)
    assert r.status_code == 403


def test_many_saves_keep_one_history_member(project):
    c = client(project, None)
    for n in range(25):
        save(c, project, lambda t, n=n: t + f"Line {n}.\n")
    inside = members((project / "report.mdq").read_bytes())
    history = ph.parse(inside[HISTORY], "document.md")
    assert len(history) == 26 and history[-1].version.id == "v0025"
    assert {e.version.id for e in history if e.version.stored == "full"} == {"original", "v0020", "v0025"}
