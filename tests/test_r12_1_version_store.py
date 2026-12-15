"""R12.1: the version store. The original is copied once and never touched again; every save is a numbered
version; every write is temp file, fsync, rename; a package is versioned as whole bytes."""
import json
import os
import shutil
import stat
import threading
from pathlib import Path

import pytest

from mdq_reader.host import versions as versions_module
from mdq_reader.host.versions import (
    ORIGINAL,
    SAVE_TEMP_PREFIX,
    VERSIONS_DIR,
    VersionError,
    VersionStore,
    sha256,
    versions_folder,
)

SAMPLES = Path(__file__).resolve().parent.parent / "samples"


class Clock:
    def __init__(self):
        self.n = 0

    def __call__(self):
        self.n += 1
        return f"2026-12-15T10:00:{self.n:02d}Z"


@pytest.fixture
def project(tmp_path):
    (tmp_path / "notes").mkdir()
    (tmp_path / "notes" / "today.md").write_bytes(b"# Today\n\nfirst\n")
    (tmp_path / "data.yaml").write_bytes(b"a: 1\n")
    return tmp_path


@pytest.fixture
def store(project):
    return VersionStore(project, Clock())


def folder(project, rel="notes/today.md"):
    return project / versions_folder(rel)


def test_first_save_copies_the_original_then_writes_v0001(project, store):
    before = (project / "notes/today.md").read_bytes()
    v = store.save("notes/today.md", b"# Today\n\nsecond\n", base=sha256(before), note="typo")
    assert v.id == "v0001" and v.label == "Version 1" and v.note == "typo"
    assert (project / "notes/today.md").read_bytes() == b"# Today\n\nsecond\n"
    f = folder(project)
    assert (f / ORIGINAL).read_bytes() == before  # byte-identical
    assert (f / "v0001").read_bytes() == b"# Today\n\nsecond\n"
    h = store.history("notes/today.md")
    assert [x.id for x in h.versions] == ["original", "v0001"]
    assert h.versions[0].sha256 == sha256(before) and h.versions[0].size == len(before)
    assert h.current == v.sha256 and not h.changed_outside and h.problem is None


def test_the_original_is_copied_exactly_once(project, store):
    original = (project / "notes/today.md").read_bytes()
    for i in range(5):
        store.save("notes/today.md", f"v{i}\n".encode(), base=None)
    f = folder(project)
    assert (f / ORIGINAL).read_bytes() == original
    ids = [v.id for v in store.history("notes/today.md").versions]
    assert ids == ["original", "v0001", "v0002", "v0003", "v0004", "v0005"]
    assert sum(1 for v in ids if v == "original") == 1


def test_copies_are_read_only(project, store):
    store.save("notes/today.md", b"x\n", base=None)
    for name in (ORIGINAL, "v0001"):
        mode = stat.S_IMODE((folder(project) / name).stat().st_mode)
        assert not mode & 0o222


def test_index_records_time_size_hash_and_note(project, store):
    store.save("notes/today.md", b"hello\n", base=None, note="a note")
    data = json.loads((folder(project) / "index.json").read_text())
    assert data["version"] == 1 and data["file"] == "notes/today.md"
    last = data["entries"][-1]
    assert last == {"id": "v0001", "at": last["at"], "size": 6, "sha256": sha256(b"hello\n"), "note": "a note",
                    "stored": "full"}  # R12.8 added "stored"
    assert last["at"].startswith("2026-12-15T10:00:")


def test_versions_live_beside_the_project(project, store):
    store.save("data.yaml", b"a: 2\n", base=None)
    assert (project / VERSIONS_DIR / "data.yaml" / "index.json").is_file()


def test_read_gives_each_version_back(project, store):
    texts = [b"one\n", b"two\n", b"three\n"]
    for t in texts:
        store.save("notes/today.md", t, base=None)
    assert store.read("notes/today.md", "v0002") == b"two\n"
    assert store.read("notes/today.md", ORIGINAL) == b"# Today\n\nfirst\n"
    with pytest.raises(VersionError) as e:
        store.read("notes/today.md", "v0009")
    assert e.value.status == 404


def test_a_stale_base_writes_nothing(project, store):
    with pytest.raises(VersionError) as e:
        store.save("notes/today.md", b"mine\n", base="0" * 64)
    assert e.value.status == 409 and e.value.code == "MDQ_READER_CHANGED_ON_DISK"
    assert e.value.current == sha256(b"# Today\n\nfirst\n")
    assert (project / "notes/today.md").read_bytes() == b"# Today\n\nfirst\n"
    assert not folder(project).exists()


def test_a_change_by_another_program_is_kept_as_a_version(project, store):
    store.save("notes/today.md", b"mine\n", base=None)
    (project / "notes/today.md").write_bytes(b"edited in another editor\n")
    assert store.history("notes/today.md").changed_outside
    store.save("notes/today.md", b"mine again\n", base=None)
    h = store.history("notes/today.md")
    assert [(v.id, v.note) for v in h.versions][1:] == [
        ("v0001", ""), ("v0002", "changed outside the reader"), ("v0003", "")]
    assert store.read("notes/today.md", "v0002") == b"edited in another editor\n"


def test_restore_is_a_new_byte_identical_version(project, store):
    store.save("notes/today.md", b"one\n", base=None)
    store.save("notes/today.md", b"two\n", base=None)
    original = store.read("notes/today.md", ORIGINAL)
    v = store.restore("notes/today.md", ORIGINAL, base=sha256(b"two\n"))
    assert v.id == "v0003" and v.note == "restored from the original"
    assert (project / "notes/today.md").read_bytes() == original
    assert store.read("notes/today.md", ORIGINAL) == original
    assert len(store.history("notes/today.md").versions) == 4
    v = store.restore("notes/today.md", "v0001", base=None)
    assert v.note == "restored from version 1" and (project / "notes/today.md").read_bytes() == b"one\n"


def test_crash_between_temp_and_rename_leaves_the_old_file_and_a_valid_index(project, store, monkeypatch):
    store.save("notes/today.md", b"one\n", base=None)
    real_replace = os.replace

    def crash(src, dst, *a, **k):
        if Path(dst).name == "today.md":
            raise KeyboardInterrupt("killed")  # like the process being stopped right there
        return real_replace(src, dst, *a, **k)

    monkeypatch.setattr(versions_module.os, "replace", crash)
    with pytest.raises(KeyboardInterrupt):
        store.save("notes/today.md", b"two\n", base=None)
    monkeypatch.setattr(versions_module.os, "replace", real_replace)
    assert (project / "notes/today.md").read_bytes() == b"one\n"
    h = store.history("notes/today.md")
    assert h.problem is None and [v.id for v in h.versions] == ["original", "v0001"]
    assert not h.changed_outside
    assert not [p for p in (project / "notes").iterdir() if p.name.startswith(SAVE_TEMP_PREFIX)]
    # the next save goes on as if nothing happened (the unlisted copy is replaced)
    v = store.save("notes/today.md", b"three\n", base=sha256(b"one\n"))
    assert v.id == "v0002" and store.read("notes/today.md", "v0002") == b"three\n"


def test_crash_while_copying_the_original_keeps_the_file(project, store, monkeypatch):
    real_replace = os.replace

    def crash(src, dst, *a, **k):
        if Path(dst).name == "index.json":
            raise KeyboardInterrupt("killed")
        return real_replace(src, dst, *a, **k)

    monkeypatch.setattr(versions_module.os, "replace", crash)
    with pytest.raises(KeyboardInterrupt):
        store.save("notes/today.md", b"two\n", base=None)
    monkeypatch.setattr(versions_module.os, "replace", real_replace)
    assert (project / "notes/today.md").read_bytes() == b"# Today\n\nfirst\n"
    store.save("notes/today.md", b"two\n", base=None)
    assert store.read("notes/today.md", ORIGINAL) == b"# Today\n\nfirst\n"


def test_the_saved_file_keeps_its_permissions(project, store):
    target = project / "notes/today.md"
    os.chmod(target, 0o600)
    store.save("notes/today.md", b"x\n", base=None)
    assert stat.S_IMODE(target.stat().st_mode) == 0o600


@pytest.mark.parametrize("path", ["../x.md", "/etc/passwd", "a/../../x.md", "", ".mdq-reader/versions/x/original",
                                  ".git/config", "notes/./today.md", "notes\\today.md"])
def test_paths_outside_or_hidden_are_refused(store, path):
    with pytest.raises(VersionError):
        store.save(path, b"x", base=None)


def test_only_documents_and_data_files_are_written(project, store):
    (project / "pic.png").write_bytes(b"\x89PNG")
    with pytest.raises(VersionError) as e:
        store.save("pic.png", b"x", base=None)
    assert e.value.status == 403


def test_a_missing_file_is_not_created(store):
    with pytest.raises(VersionError) as e:
        store.save("new.md", b"x", base=None)
    assert e.value.status == 404


def test_symbolic_links_are_never_written_through(project, store, tmp_path_factory):
    outside = tmp_path_factory.mktemp("outside")
    (outside / "victim.md").write_bytes(b"keep\n")
    (project / "link.md").symlink_to(outside / "victim.md")
    with pytest.raises(VersionError):
        store.save("link.md", b"x", base=None)
    (project / "linked").symlink_to(outside, target_is_directory=True)
    with pytest.raises(VersionError):
        store.save("linked/victim.md", b"x", base=None)
    assert (outside / "victim.md").read_bytes() == b"keep\n"


def test_a_linked_history_folder_is_refused(project, store, tmp_path_factory):
    outside = tmp_path_factory.mktemp("elsewhere")
    (project / ".mdq-reader").mkdir()
    (project / ".mdq-reader" / "versions").symlink_to(outside, target_is_directory=True)
    with pytest.raises(VersionError) as e:
        store.save("data.yaml", b"a: 2\n", base=None)
    assert e.value.code == "MDQ_READER_BAD_VERSIONS"
    assert list(outside.iterdir()) == [] and (project / "data.yaml").read_bytes() == b"a: 1\n"


@pytest.mark.parametrize("index", ["{", "[]", '{"version": 2, "file": "data.yaml", "entries": []}',
                                   '{"version": 1, "file": "other.yaml", "entries": []}',
                                   '{"version": 1, "file": "data.yaml", "entries": [{"id": "v0001", "at": "", '
                                   '"size": 1, "sha256": "' + "a" * 64 + '", "note": ""}]}'])
def test_a_damaged_index_is_reported_and_never_rewritten(project, store, index):
    f = folder(project, "data.yaml")
    f.mkdir(parents=True)
    (f / "index.json").write_text(index)
    h = store.history("data.yaml")
    assert h.problem and "damaged" in h.problem and h.versions == ()
    with pytest.raises(VersionError):
        store.save("data.yaml", b"a: 2\n", base=None)
    assert (f / "index.json").read_text() == index and (project / "data.yaml").read_bytes() == b"a: 1\n"


def test_a_tampered_copy_is_not_used(project, store):
    store.save("data.yaml", b"a: 2\n", base=None)
    copy = folder(project, "data.yaml") / "v0001"
    os.chmod(copy, 0o644)
    copy.write_bytes(b"a: 666\n")
    with pytest.raises(VersionError) as e:
        store.read("data.yaml", "v0001")
    assert "changed" in str(e.value)


def test_a_package_member_is_not_written_on_its_own(tmp_path):
    shutil.copy(SAMPLES / "10-packages" / "report.mdq", tmp_path / "report.mdq")
    store = VersionStore(tmp_path, Clock())
    with pytest.raises(VersionError) as e:
        store.save("report.mdq/document.md", b"x", base=None)
    assert "package" in str(e.value)


@pytest.mark.parametrize("name", ["report.mdq", "secret.mdq.age"])
def test_a_package_is_versioned_as_whole_bytes(tmp_path, name):
    shutil.copy(SAMPLES / "10-packages" / name, tmp_path / name)
    original = (tmp_path / name).read_bytes()
    store = VersionStore(tmp_path, Clock())
    store.save(name, original + b"", base=sha256(original))  # same bytes: still a version
    changed = original[:-1] + bytes([original[-1] ^ 1])
    store.save(name, changed, base=sha256(original))
    assert store.read(name, ORIGINAL) == original
    assert store.read(name, "v0002") == changed
    if name.endswith(".age"):
        # an encrypted package stays encrypted in its versions: the copies are the same ciphertext bytes
        assert store.read(name, ORIGINAL).startswith(b"age-encryption.org/")


def test_concurrent_saves_are_serialised(project, store):
    errors = []

    def worker(i):
        try:
            store.save("notes/today.md", f"{i}\n".encode(), base=None)
        except Exception as e:  # noqa: BLE001 - any error fails the test
            errors.append(e)

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert not errors
    h = store.history("notes/today.md")
    assert [v.number for v in h.versions] == list(range(9))
    assert not h.changed_outside
