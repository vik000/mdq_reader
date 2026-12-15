"""R12.8 (Victor: full copies bloat the history): only the original, the latest version and every 20th are kept
whole; the versions between are diffs from the next one. Every version still comes back byte for byte, checked
against its SHA-256; a damaged diff spoils only the versions behind it, up to the previous whole copy."""
from __future__ import annotations

import json
import os
import shutil
from pathlib import Path

import pytest

from mdq_reader.host import versions as versions_module
from mdq_reader.host.versions import (
    CHECKPOINT,
    ORIGINAL,
    VersionError,
    VersionStore,
    apply_patch,
    make_patch,
    sha256,
    versions_folder,
)

SAMPLES = Path(__file__).resolve().parents[1] / "samples"


def big_text(i: int) -> bytes:
    """A document of ~200 lines where version i changes one line and adds one."""
    lines = [f"Line {n}: some words that stay the same from version to version.\n" for n in range(200)]
    lines[i % 200] = f"Line {i % 200}: changed in version {i}.\n"
    lines.append(f"Added in version {i}.\n")
    return "".join(lines).encode()


@pytest.fixture
def store(tmp_path):
    (tmp_path / "doc.md").write_bytes(big_text(0))
    return VersionStore(tmp_path, lambda: "2026-12-15T22:00:00Z")


def kinds(store):
    return {v.id: v.stored for v in store.history("doc.md").versions}


@pytest.mark.parametrize(("base", "target"), [
    (b"a\nb\nc\n", b"a\nB\nc\nd\n"), (b"a\r\nb\r\n", b"a\r\nc\r\n"), (b"no newline", b"no newline at end"),
    (b"", b"x\n"), (b"x\n", b""), ("café — \U0001F600\n".encode(), b"cafe\n"),
])
def test_patches_round_trip_exactly(base, target):
    patch = make_patch(base, target)
    if patch is not None:  # a tiny file may not be worth a diff
        assert apply_patch(base, patch) == target


def test_binary_is_never_diffed():
    zipped = (SAMPLES / "10-packages" / "report.mdq").read_bytes()
    assert make_patch(zipped, zipped + b"x") is None


def test_a_patch_for_another_base_is_refused():
    patch = make_patch(big_text(1), big_text(2))
    with pytest.raises(ValueError):
        apply_patch(big_text(3), patch)


def test_only_original_latest_and_checkpoints_stay_whole(store, tmp_path):
    for i in range(1, 45):
        store.save("doc.md", big_text(i), base=None)
    k = kinds(store)
    assert k[ORIGINAL] == "full" and k["v0044"] == "full"
    assert k[f"v{CHECKPOINT:04d}"] == "full" and k[f"v{2 * CHECKPOINT:04d}"] == "full"
    assert all(k[f"v{n:04d}"] == "diff" for n in range(1, 44) if n % CHECKPOINT)
    folder = tmp_path / versions_folder("doc.md")
    assert not (folder / "v0001").exists() and (folder / "v0001.diff").exists()


def test_every_version_comes_back_byte_for_byte(store):
    for i in range(1, 45):
        store.save("doc.md", big_text(i), base=None)
    assert store.read("doc.md", ORIGINAL) == big_text(0)
    for i in range(1, 45):
        assert store.read("doc.md", f"v{i:04d}") == big_text(i), i


def test_the_history_is_much_smaller(store, tmp_path):
    for i in range(1, 45):
        store.save("doc.md", big_text(i), base=None)
    folder = tmp_path / versions_folder("doc.md")
    stored = sum(p.stat().st_size for p in folder.iterdir())
    whole = len(big_text(0)) * 45
    assert stored < whole / 5, (stored, whole)


def test_restore_from_a_diff_is_a_new_whole_latest(store, tmp_path):
    for i in range(1, 6):
        store.save("doc.md", big_text(i), base=None)
    v = store.restore("doc.md", "v0002", base=None)
    assert (tmp_path / "doc.md").read_bytes() == big_text(2)
    assert v.id == "v0006" and kinds(store)["v0006"] == "full" and kinds(store)["v0005"] == "diff"
    assert store.read("doc.md", "v0005") == big_text(5)


def test_a_damaged_diff_spoils_only_the_versions_behind_it(store, tmp_path):
    for i in range(1, 26):
        store.save("doc.md", big_text(i), base=None)
    diff = tmp_path / versions_folder("doc.md") / "v0023.diff"
    os.chmod(diff, 0o644)
    data = json.loads(diff.read_text())
    data["ops"].insert(0, ["+", ["injected\n"]])
    diff.write_text(json.dumps(data))
    for vid in ("v0023", "v0021"):
        with pytest.raises(VersionError) as e:
            store.read("doc.md", vid)
        assert e.value.code == "MDQ_READER_BAD_VERSIONS"
    assert store.read("doc.md", "v0024") == big_text(24)  # after it: fine
    assert store.read("doc.md", "v0020") == big_text(20)  # the checkpoint before it: fine
    assert store.read("doc.md", "v0019") == big_text(19)
    assert store.read("doc.md", ORIGINAL) == big_text(0)


@pytest.mark.parametrize("junk", [b"", b"{", b'{"version": 1, "base": "x", "ops": []}', b"\xff\xfe",
                                  b'{"version": 1, "base": "%s", "ops": [["=", 0, 99999]]}'])
def test_malformed_diffs_are_reported(store, tmp_path, junk):
    for i in range(1, 4):
        store.save("doc.md", big_text(i), base=None)
    diff = tmp_path / versions_folder("doc.md") / "v0002.diff"
    os.chmod(diff, 0o644)
    diff.write_bytes(junk.replace(b"%s", sha256(big_text(3)).encode()))
    with pytest.raises(VersionError):
        store.read("doc.md", "v0002")


def test_index_cannot_say_the_latest_is_a_diff(store, tmp_path):
    store.save("doc.md", big_text(1), base=None)
    index = tmp_path / versions_folder("doc.md") / "index.json"
    data = json.loads(index.read_text())
    data["entries"][-1]["stored"] = "diff"
    index.write_text(json.dumps(data))
    assert "damaged" in store.history("doc.md").problem


def test_crash_after_the_diff_but_before_the_index_keeps_the_whole_copy(store, tmp_path, monkeypatch):
    store.save("doc.md", big_text(1), base=None)
    real = os.replace

    def crash(src, dst, *a, **k):
        if Path(dst).name == "index.json" and (tmp_path / versions_folder("doc.md") / "v0001.diff").exists():
            raise KeyboardInterrupt("killed")
        return real(src, dst, *a, **k)

    monkeypatch.setattr(versions_module.os, "replace", crash)
    with pytest.raises(KeyboardInterrupt):
        store.save("doc.md", big_text(2), base=None)
    monkeypatch.setattr(versions_module.os, "replace", real)
    # the index still lists v0001 whole, and its whole copy is still there
    assert kinds(store) == {ORIGINAL: "full", "v0001": "full"}
    assert store.read("doc.md", "v0001") == big_text(1)
    store.save("doc.md", big_text(3), base=None)  # carries on
    assert store.read("doc.md", "v0001") == big_text(1)


def test_histories_from_before_r12_8_still_read(store, tmp_path):
    """An index without "stored" (R12.1-R12.7) means every copy is whole."""
    store.save("doc.md", big_text(1), base=None)
    index = tmp_path / versions_folder("doc.md") / "index.json"
    data = json.loads(index.read_text())
    for e in data["entries"]:
        del e["stored"]
    index.write_text(json.dumps(data))
    store.save("doc.md", big_text(2), base=None)
    assert store.read("doc.md", "v0001") == big_text(1) and kinds(store)["v0001"] == "diff"


def test_a_package_is_always_whole(tmp_path):
    shutil.copy(SAMPLES / "10-packages" / "report.mdq", tmp_path / "report.mdq")
    store = VersionStore(tmp_path, lambda: "2026-12-15T22:00:00Z")
    data = (tmp_path / "report.mdq").read_bytes()
    for n in range(3):
        store.save("report.mdq", data + bytes([n]), base=None)
    assert {v.stored for v in store.history("report.mdq").versions} == {"full"}
