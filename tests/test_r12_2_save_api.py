"""R12.2: the save API. `PUT /api/file?path=&base=` with the new bytes. Same token, Host and Origin checks as every
endpoint; files outside the root, hidden, not a document or data file, or inside a package are refused; a stale
hash gives 409 and writes nothing; a save always keeps the original first."""
import hashlib
import shutil
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from mdq_reader.api.app import create_app
from mdq_reader.api.security import Guard
from mdq_reader.host.versions import versions_folder
from r5_helpers import TOKEN, client

SAMPLES = Path(__file__).resolve().parent.parent / "samples"


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


@pytest.fixture
def project(tmp_path):
    (tmp_path / "index.md").write_bytes(b"# Home\n")
    (tmp_path / "sub").mkdir()
    (tmp_path / "sub" / "data.yaml").write_bytes(b"x: 1\n")
    return tmp_path


@pytest.fixture
def c(project):
    return client(project, "index.md", clock=lambda: "2026-12-15T12:00:00Z")


def put(c, path, body, base, **params):
    return c.put("/api/file", params={"path": path, "base": base, **params}, content=body)


def test_source_gives_the_hash_to_save_against(c):
    r = c.post("/api/source", json={"path": "index.md"}).json()
    assert r["sha256"] == sha(b"# Home\n")


def test_save_writes_a_new_version_and_keeps_the_original(c, project):
    r = put(c, "index.md", b"# Home\n\nmore\n", sha(b"# Home\n"), note="added a line")
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["sha256"] == sha(b"# Home\n\nmore\n")
    assert data["version"]["id"] == "v0001" and data["version"]["label"] == "Version 1"
    assert data["version"]["note"] == "added a line" and data["version"]["at"] == "2026-12-15T12:00:00Z"
    assert (project / "index.md").read_bytes() == b"# Home\n\nmore\n"
    assert (project / versions_folder("index.md") / "original").read_bytes() == b"# Home\n"
    # the page renders the new content straight away
    assert "more" in c.post("/api/render", json={"path": "index.md"}).json()["html"]
    assert c.post("/api/source", json={"path": "index.md"}).json()["sha256"] == data["sha256"]


def test_a_data_file_can_be_saved(c, project):
    r = put(c, "sub/data.yaml", b"x: 2\n", sha(b"x: 1\n"))
    assert r.status_code == 200 and (project / "sub/data.yaml").read_bytes() == b"x: 2\n"


def test_a_stale_hash_gives_409_and_writes_nothing(c, project):
    (project / "index.md").write_bytes(b"# Changed elsewhere\n")
    r = put(c, "index.md", b"mine\n", sha(b"# Home\n"))
    assert r.status_code == 409
    err = r.json()["error"]
    assert err["code"] == "MDQ_READER_CHANGED_ON_DISK" and err["current"] == sha(b"# Changed elsewhere\n")
    assert (project / "index.md").read_bytes() == b"# Changed elsewhere\n"
    assert not (project / ".mdq-reader").exists()


@pytest.mark.parametrize("base", ["", "abc", "A" * 64, "g" * 64])
def test_base_must_be_a_hash(c, base):
    assert put(c, "index.md", b"x", base).status_code == 422


def test_base_is_required(c):
    assert c.put("/api/file", params={"path": "index.md"}, content=b"x").status_code == 422


@pytest.mark.parametrize("path", ["../outside.md", "/etc/hosts", "sub/../../outside.md", ".mdq-reader/x.md",
                                  ".git/config", "missing.md", "pic.png", "sub"])
def test_refused_paths_write_nothing(c, project, path):
    (project / "pic.png").write_bytes(b"\x89PNG")
    before = sorted(p.relative_to(project).as_posix() for p in project.rglob("*"))
    r = put(c, path, b"x", "0" * 64)
    assert r.status_code in (403, 404), (path, r.status_code)
    assert r.json()["error"]["code"].startswith("MDQ_READER_")
    assert sorted(p.relative_to(project).as_posix() for p in project.rglob("*")) == before
    assert not (project.parent / "outside.md").exists()


def test_symlink_out_of_the_root_is_refused(c, project, tmp_path_factory):
    outside = tmp_path_factory.mktemp("outside")
    (outside / "victim.md").write_bytes(b"keep\n")
    (project / "victim.md").symlink_to(outside / "victim.md")
    r = put(c, "victim.md", b"x", sha(b"keep\n"))
    assert r.status_code == 403 and (outside / "victim.md").read_bytes() == b"keep\n"


def test_a_package_member_is_saved_in_the_whole_package(tmp_path):
    shutil.copy(SAMPLES / "10-packages" / "report.mdq", tmp_path / "report.mdq")
    c = client(tmp_path, None)
    data = (tmp_path / "report.mdq").read_bytes()
    # R13.7 (was refused with 403 until then): the member is written into the package, saved whole
    assert c.post("/api/source", json={"path": "report.mdq/document.md"}).json()["sha256"] == sha(data)
    r = put(c, "report.mdq/document.md", b"x", sha(data))
    assert r.status_code == 200 and r.json()["sha256"] == sha((tmp_path / "report.mdq").read_bytes()) != sha(data)
    shutil.copy(SAMPLES / "10-packages" / "report.mdq", tmp_path / "report.mdq")
    r = put(c, "report.mdq", data, sha(data))
    assert r.status_code == 200 and (tmp_path / "report.mdq").read_bytes() == data


def test_a_package_saved_whole_is_reread(tmp_path):
    """The package store keeps opened packages in memory; a save must not leave the old one there."""
    shutil.copy(SAMPLES / "10-packages" / "report.mdq", tmp_path / "report.mdq")
    shutil.copy(SAMPLES / "11-package-shelf" / "field-guide.mdq", tmp_path / "other.mdq")
    c = client(tmp_path, None)
    first = c.post("/api/render", json={"path": "report.mdq"}).json()
    data = (tmp_path / "other.mdq").read_bytes()
    assert put(c, "report.mdq", data, sha((tmp_path / "report.mdq").read_bytes())).status_code == 200
    second = c.post("/api/render", json={"path": "report.mdq"}).json()
    assert second["html"] != first["html"]


def test_token_host_and_origin_are_checked(project):
    app = create_app(project, "index.md", Guard(8765, TOKEN))
    base = sha(b"# Home\n")
    params = {"path": "index.md", "base": base}
    plain = TestClient(app, base_url="http://127.0.0.1:8765")
    assert plain.put("/api/file", params=params, content=b"x").status_code == 401
    wrong_host = TestClient(app, base_url="http://evil.example:8765", headers={"X-MDQ-Token": TOKEN})
    assert wrong_host.put("/api/file", params=params, content=b"x").status_code == 400
    good = TestClient(app, base_url="http://127.0.0.1:8765", headers={"X-MDQ-Token": TOKEN})
    r = good.put("/api/file", params=params, content=b"x", headers={"Origin": "https://evil.example"})
    assert r.status_code == 403
    assert (project / "index.md").read_bytes() == b"# Home\n"


def test_too_big_is_refused(c, project, monkeypatch):
    import mdq_reader.api.app as app_module
    monkeypatch.setattr(app_module, "MAX_SAVE_BYTES", 10)
    c2 = client(project, "index.md")
    r = put(c2, "index.md", b"x" * 11, sha(b"# Home\n"))
    assert r.status_code == 413 and (project / "index.md").read_bytes() == b"# Home\n"


def test_get_is_not_a_save(c, project):
    assert c.get("/api/file", params={"path": "index.md"}).status_code == 405
    assert (project / "index.md").read_bytes() == b"# Home\n"
