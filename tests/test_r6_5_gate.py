"""R6.5, the R6 gate (roadmap M6): "Round-trip fixture opens; hostile-archive fixtures fail safely; wrong or missing
key shows a clean error".

- Round trip: `tests/fixtures/r6/roundtrip/` (a folder project: `.mdq.yaml` metadata, calc, callout, loop, maths,
  footnote, section import, image, data file, links with anchors) packed into a `.mdq` (its `.mdq.yaml` becomes the
  manifest's metadata) shows exactly what the folder shows: same HTML (links and images pointing into the package
  instead of the folder), same data, no problems, in rich, plain and calc modes; encrypted with age and unlocked, the
  same again; unpacked, the same files. `samples/10-packages` is its build.
- Hostile archives (`tests/fixtures/r6/hostile/`, made by `make_hostile.py`): each is one diagnostic at the
  package's path, nothing in it is served, nothing is written anywhere, the server keeps working; also inside an
  encrypted package.
- Keys: missing, wrong passphrase, wrong identity, wrong kind, malformed identity, damaged encrypted file: each a
  clean error (a card for the missing key, mdq's message otherwise); no key is kept, logged or echoed.
- Opening packages never uses the network.
"""
import functools
import io
import json
import shutil
import socket
import zipfile
from pathlib import Path

import pytest

from mdq_reader.check import check_project
from mdq_reader.host.policy import Settings, UserPolicy
from r5_helpers import NOW, SAMPLES, NoNetwork, client, serve5  # noqa: F401

pyrage = pytest.importorskip("pyrage")

FIXTURES = Path(__file__).parent / "fixtures" / "r6"
ROUNDTRIP = FIXTURES / "roundtrip"
HOSTILE = FIXTURES / "hostile"
PASS = "gate passphrase"
HEADER = "format: mdq\nversion: '0.1'\nentrypoint: document.md\nfeatures: [core, package]\n"


def folder_files(folder: Path) -> dict[str, bytes]:
    return {p.relative_to(folder).as_posix(): p.read_bytes()
            for p in sorted(folder.rglob("*")) if p.is_file() and p.name != ".mdq.yaml"}


def pack(folder: Path) -> bytes:
    """The folder as a package: its `.mdq.yaml` metadata becomes the manifest's."""
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("manifest.yaml", HEADER + (folder / ".mdq.yaml").read_text())
        for name, data in folder_files(folder).items():
            zf.writestr(name, data)
    return out.getvalue()


@functools.cache
def encrypted_roundtrip() -> bytes:
    return pyrage.passphrase.encrypt(pack(ROUNDTRIP), PASS)


def into_folder(text: str, package: str) -> str:
    """A package's answer as the folder's: `/view/p.mdq/x` -> `/view/x`, and paths in data and problems."""
    for prefix in ("/view/", "/doc/", "/source/", ""):
        text = text.replace(f'"{prefix}{package}/', f'"{prefix}')
    return text.replace(f".mdq-reader/snapshots/{package}/", ".mdq-reader/snapshots/")  # beside the package


@pytest.fixture
def packed(tmp_path):
    root = tmp_path / "packed"
    root.mkdir()
    (root / "p.mdq").write_bytes(pack(ROUNDTRIP))
    (root / "s.mdq.age").write_bytes(encrypted_roundtrip())
    return root


# --- round trip -----------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("body", [{"mode": "rich"}, {"mode": "plain"}, {"mode": "rich", "show_calc": True}])
def test_round_trip_shows_what_the_folder_shows(packed, body):
    folder = client(ROUNDTRIP, None).post("/api/render", json={"path": "document.md", **body})
    c = client(packed, None)
    plain = c.post("/api/render", json={"path": "p.mdq", **body})
    assert folder.json()["diagnostics"] == [] and plain.json()["diagnostics"] == []
    keys = ("html", "data", "diagnostics", "inputs", "needs_inputs", "sources", "needs_refresh")
    want = {k: folder.json()[k] for k in keys}
    got = {k: plain.json()[k] for k in keys}
    assert json.loads(into_folder(json.dumps(got), "p.mdq")) == want
    # encrypted with age, unlocked: the same again
    assert c.post("/api/unlock", json={"path": "s.mdq.age", "passphrase": PASS}).json()["unlocked"] is True
    secret = c.post("/api/render", json={"path": "s.mdq.age", **body}).json()
    assert json.loads(into_folder(json.dumps({k: secret[k] for k in keys}), "s.mdq.age")) == want


def test_round_trip_files(packed):
    c = client(packed, None)
    for name, data in folder_files(ROUNDTRIP).items():
        if name.endswith(".svg"):
            assert c.get(f"/doc/p.mdq/{name}").content == data
        else:
            assert c.post("/api/source", json={"path": f"p.mdq/{name}"}).json()["text"] == data.decode()
    with zipfile.ZipFile(io.BytesIO((packed / "p.mdq").read_bytes())) as zf:  # unpacked: the same files
        assert {n: zf.read(n) for n in zf.namelist() if n != "manifest.yaml"} == folder_files(ROUNDTRIP)


def test_round_trip_has_no_broken_links(packed):
    assert check_project(ROUNDTRIP, "document.md") == {"document.md": (), "sections/menu.md": ()}
    assert check_project(packed, "p.mdq") == {"p.mdq/document.md": (), "p.mdq/sections/menu.md": ()}


def test_samples_are_their_build():
    import subprocess
    import sys
    script = Path(__file__).parents[1] / "scripts" / "build_sample_packages.py"
    r = subprocess.run([sys.executable, str(script), "--check"], check=False, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr


# --- hostile archives -----------------------------------------------------------------------------------------------

EXPECTED = {
    "absolute.mdq": "MDQ_SECURITY_DENIED", "backslash.mdq": "MDQ_SECURITY_DENIED",
    "duplicate.mdq": "MDQ_SECURITY_DENIED", "entrypoint-escapes.mdq": "MDQ_SECURITY_DENIED",
    "entrypoint-missing.mdq": "MDQ_MISSING_IMPORT", "manifest-not-mdq.mdq": "MDQ_UNSUPPORTED_FEATURE",
    "manifest-yaml-bomb.mdq": "MDQ_METADATA_ERROR", "no-manifest.mdq": "MDQ_METADATA_ERROR",
    "not-a-zip.mdq": "MDQ_INVALID_SYNTAX", "symlink.mdq": "MDQ_SECURITY_DENIED", "traversal.mdq": "MDQ_SECURITY_DENIED",
    "truncated.mdq": "MDQ_INVALID_SYNTAX", "zip-bomb.mdq": "MDQ_RESOURCE_LIMIT",
}


def test_every_hostile_fixture_is_covered():
    assert sorted(p.name for p in HOSTILE.iterdir()) == sorted(EXPECTED)


def snapshot_of(folder: Path) -> dict[str, int]:
    return {p.relative_to(folder).as_posix(): p.stat().st_size for p in folder.rglob("*")}


@pytest.mark.security
@pytest.mark.parametrize("name", sorted(EXPECTED))
def test_hostile_archive_fails_safely(tmp_path, name):
    root = tmp_path / "deep" / "root"
    root.mkdir(parents=True)
    shutil.copy(HOSTILE / name, root / name)
    (root / "ok.md").write_text("# Fine\n")
    before = snapshot_of(tmp_path)
    c = client(root, None)
    tree = c.get("/api/tree").json()["entries"]
    assert {"path": name, "kind": "package"} in tree
    for path in (name, f"{name}/", f"{name}/document.md"):
        r = c.post("/api/render", json={"path": path}).json()
        assert r["html"] == "" and r["needs_key"] is False
        (d,) = r["diagnostics"]
        assert d["code"] == EXPECTED[name] and d["path"] == name and d["message"].startswith(f"package {name}: ")
        assert r["package"]["state"] == "broken" and r["package"]["files"] == []
    assert c.get(f"/doc/{name}/document.md").status_code == 404
    assert c.post("/api/source", json={"path": f"{name}/manifest.yaml"}).json()["text"] is None
    assert c.post("/api/permission", json={"path": f"{name}/document.md", "allow": True}).status_code == 404
    assert c.post("/api/unlock", json={"path": name, "passphrase": "x"}).json()["unlocked"] is False
    # nothing was extracted or written, here or above the root; the server still works
    assert snapshot_of(tmp_path) == before
    assert not Path("/tmp/mdq-reader-absolute.md").exists()
    assert "Fine" in c.post("/api/render", json={"path": "ok.md"}).json()["html"]
    assert check_project(root, name)[name][0].code == EXPECTED[name]


@pytest.mark.security
def test_hostile_archive_inside_an_encrypted_package(tmp_path):
    (tmp_path / "x.mdq.age").write_bytes(pyrage.passphrase.encrypt((HOSTILE / "traversal.mdq").read_bytes(), PASS))
    c = client(tmp_path, None)
    a = c.post("/api/unlock", json={"path": "x.mdq.age", "passphrase": PASS}).json()
    assert a["unlocked"] is False and a["diagnostics"][0]["code"] == "MDQ_SECURITY_DENIED"
    assert "leaves the archive root" in a["diagnostics"][0]["message"]
    assert c.post("/api/render", json={"path": "x.mdq.age"}).json()["needs_key"] is True  # no key was kept


# --- keys -------------------------------------------------------------------------------------------------------


IDENTITY = pyrage.x25519.Identity.generate()


@functools.cache
def keyed() -> bytes:
    return pyrage.encrypt(pack(ROUNDTRIP), [IDENTITY.to_public()])


@pytest.mark.parametrize("file,body,code,text", [
    ("s.mdq.age", {"passphrase": "Wr0ng-Pass"}, "MDQ_SECURITY_DENIED", "the passphrase does not match"),
    ("k.mdq.age", {"identity": str(pyrage.x25519.Identity.generate())}, "MDQ_SECURITY_DENIED", "no identity matches"),
    ("k.mdq.age", {"passphrase": PASS}, "MDQ_SECURITY_DENIED", "no identity matches"),
    ("s.mdq.age", {"identity": str(IDENTITY)}, "MDQ_SECURITY_DENIED", "passphrase"),
    ("k.mdq.age", {"identity": "AGE-SECRET-KEY-1" + "Q" * 58}, "MDQ_READER_BAD_KEY", "invalid age identity"),
    ("k.mdq.age", {"identity": "hunter2"}, "MDQ_READER_BAD_KEY", "not an age identity"),
    ("d.mdq.age", {"passphrase": PASS}, "MDQ_SECURITY_DENIED", "modified or truncated"),
])
def test_wrong_key_is_a_clean_error(packed, tmp_path, file, body, code, text):
    (packed / "k.mdq.age").write_bytes(keyed())
    (packed / "d.mdq.age").write_bytes(encrypted_roundtrip()[:-40])  # damaged
    user = UserPolicy(tmp_path / "user")
    c = client(packed, None, user, clock=lambda: NOW)
    r = c.post("/api/unlock", json={"path": file, **body})
    assert r.status_code == 200
    a = r.json()
    assert a["unlocked"] is False
    (d,) = a["diagnostics"]
    assert d["code"] == code and text in d["message"] and d["path"] == file
    secret = next(iter(body.values()))
    assert secret not in r.text
    log = tmp_path / "user" / "audit.jsonl"
    assert not log.exists() or secret not in log.read_text()
    assert c.post("/api/render", json={"path": file}).json()["needs_key"] is True  # still locked, nothing kept


def test_missing_key_is_a_card_not_a_failure(packed):
    r = client(packed, None).post("/api/render", json={"path": "s.mdq.age"}).json()
    assert r["needs_key"] is True and r["package"]["state"] == "locked" and r["html"] == ""
    (d,) = r["diagnostics"]
    assert d["code"] == "MDQ_SECURITY_DENIED" and d["hint"].startswith("Unlock the package")


# --- no network ------------------------------------------------------------------------------------------------------


def test_opening_packages_never_uses_the_network(tmp_path, monkeypatch):
    def refuse(*args, **kwargs):
        raise AssertionError("the network was used")

    monkeypatch.setattr(socket, "getaddrinfo", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)
    root = tmp_path / "s"
    shutil.copytree(SAMPLES / "10-packages", root)
    user = UserPolicy(tmp_path / "user")
    user.save(Settings("on", ("*",)))
    t = NoNetwork()
    c = client(root, "index.md", user, transport=t)
    for path in ("index.md", "report.mdq", "report.mdq/sections/costs.md", "secret.mdq.age"):
        for mode in ("rich", "plain"):
            assert c.post("/api/render", json={"path": path, "mode": mode}).status_code == 200
    c.post("/api/unlock", json={"path": "secret.mdq.age", "passphrase": "harbour cafe"})
    assert "Harbour cafe pay review" in c.post("/api/render", json={"path": "secret.mdq.age"}).json()["html"]
    assert t.calls == []


# --- the page --------------------------------------------------------------------------------------------------------

playwright_api = pytest.importorskip("playwright.sync_api")
expect = playwright_api.expect


@pytest.mark.browser
def test_package_tour(serve5, open_page, tmp_path):  # noqa: F811
    root = tmp_path / "s"
    shutil.copytree(SAMPLES / "10-packages", root)
    shutil.copy(HOSTILE / "traversal.mdq", root / "hostile.mdq")
    w = open_page(serve5(root, "index.md"))
    p = w.page
    # from the folder into a package, between its members, and back
    p.locator("#mdqr-document a", has_text="Harbour cafe report").click()
    expect(p.locator("#mdqr-path")).to_have_text("report.mdq/document.md")
    expect(p.locator("#mdqr-document img")).to_have_js_property("naturalWidth", 320)
    expect(p.locator(".mdqr-calc")).to_contain_text("125580")
    p.locator("#mdqr-document a", has_text="Team").click()
    expect(p.locator("#mdqr-path")).to_have_text("report.mdq/sections/team.md")
    p.go_back()
    expect(p.locator("#mdqr-path")).to_have_text("report.mdq/document.md")
    # a hostile package: one problem, nothing shown, the page keeps working
    p.locator(".tree .file", has_text="hostile.mdq").click()
    expect(p.locator("#mdqr-problem-list li")).to_have_count(1)
    expect(p.locator("#mdqr-problem-list")).to_contain_text("leaves the archive root")
    expect(p.locator(".mdqr-data-section", has_text="Package")).to_contain_text("cannot be opened")
    p.locator(".tree .file", has_text="index.md").click()
    expect(p.locator("#mdqr-document h1")).to_have_text("Packages")
    # an encrypted package: missing key is a card, wrong key a message, the right one shows it
    p.locator(".tree .file", has_text="secret.mdq.age").click()
    expect(p.locator(".mdqr-needs-key")).to_be_visible()
    form = p.locator(".mdqr-unlock")
    form.locator(".identity").fill("not a key")
    form.get_by_role("button", name="Unlock").click()
    expect(form.locator(".mdqr-unlock-note")).to_contain_text("not an age identity")
    form.locator(".passphrase").fill("harbour cafe")
    form.get_by_role("button", name="Unlock").click()
    expect(p.locator("#mdqr-document h1")).to_have_text("Harbour cafe pay review")
    assert w.errors == [] and w.foreign == [] and w.dialogs == []
