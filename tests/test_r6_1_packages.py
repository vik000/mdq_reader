"""R6.1: open `.mdq` packages in the host layer. Which files are packages, where a path inside one points, opening
it with mdq (which checks the whole archive first), compiling its entrypoint and members, and problems as
diagnostics, never exceptions."""
import os

import pytest

from mdq_reader.host.mdq_adapter import Package, compile_file, open_package
from mdq_reader.host.packages import Located, PackageStore, compile_document, is_package_file, looks_like_package
from r6_helpers import MANIFEST, REPORT, package, raw_zip, report, zip_bomb


@pytest.fixture
def project(tmp_path):
    (tmp_path / "report.mdq").write_bytes(report())
    (tmp_path / "notes.mdq").write_text("# Notes\n\nA plain text document with the .mdq suffix.\n")
    (tmp_path / "sub").mkdir()
    (tmp_path / "sub" / "inner.mdq").write_bytes(report())
    (tmp_path / "folder.mdq").mkdir()
    (tmp_path / "folder.mdq" / "doc.md").write_text("# In a folder named like a package\n")
    return tmp_path


# --- which files are packages --------------------------------------------------------------------------------


def test_zip_and_age_headers_make_a_package():
    assert looks_like_package("a.mdq", b"PK\x03\x04rest")
    assert looks_like_package("A.MDQ", b"PK\x05\x06")  # an empty archive
    assert looks_like_package("a.mdq", b"age-encryption.org/v1\n")
    assert looks_like_package("a.mdq", b"-----BEGIN AGE ENCRYPTED FILE-----\n")


def test_text_mdq_stays_a_document():
    assert not looks_like_package("a.mdq", b"# Title\n")
    assert not looks_like_package("a.md", b"PK\x03\x04")  # only the .mdq suffixes are packages


def test_mdq_age_is_always_a_package():
    # whatever it holds: mdq then says what is wrong with it
    assert looks_like_package("secret.mdq.age", b"# not encrypted at all")


def test_is_package_file(project):
    assert is_package_file(project / "report.mdq")
    assert not is_package_file(project / "notes.mdq")
    assert not is_package_file(project / "missing.mdq")


# --- locating paths --------------------------------------------------------------------------------------------


@pytest.mark.parametrize("path,expected", [
    ("report.mdq", Located("report.mdq", "")),
    ("report.mdq/document.md", Located("report.mdq", "document.md")),
    ("report.mdq/sections/costs.md", Located("report.mdq", "sections/costs.md")),
    ("sub/inner.mdq/sections/team.md", Located("sub/inner.mdq", "sections/team.md")),
    ("notes.mdq", Located(None)),
    ("notes.mdq/x.md", Located(None)),
    ("folder.mdq/doc.md", Located(None)),
    ("../report.mdq", Located(None)),
    ("sub/../report.mdq", Located(None)),
    ("missing.mdq/x.md", Located(None)),
    ("", Located(None)),
])
def test_locate(project, path, expected):
    assert PackageStore(project).locate(path) == expected


@pytest.mark.skipif(os.name == "nt", reason="symbolic links need privileges on Windows")
def test_a_link_to_a_package_outside_the_root_is_not_followed(tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "real.mdq").write_bytes(report())
    root = tmp_path / "root"
    root.mkdir()
    (root / "link.mdq").symlink_to(outside / "real.mdq")
    assert PackageStore(root).locate("link.mdq/document.md") == Located(None)


# --- opening -----------------------------------------------------------------------------------------------------


def test_open_reads_the_manifest_and_members(project):
    p = PackageStore(project).open("report.mdq")
    assert isinstance(p, Package)
    assert p.path == "report.mdq"
    assert p.manifest == {"format": "mdq", "version": "0.1", "entrypoint": "document.md",
                          "features": ["core", "package"]}
    assert p.entrypoint == "document.md"
    assert p.entry_path == "report.mdq/document.md"
    assert set(p.files) == set(REPORT)
    assert p.encrypted is False
    assert p.metadata == {"title": "Quarterly report", "author": "Ana"}
    assert p.read("sections/team.md") == REPORT["sections/team.md"].encode()
    assert p.read("nothing.md") is None


def test_open_is_cached_until_the_file_changes(project):
    store = PackageStore(project)
    first = store.open("report.mdq")
    assert store.open("report.mdq") is first
    data = package({**REPORT, "document.md": "# Changed\n"})
    (project / "report.mdq").write_bytes(data)
    os.utime(project / "report.mdq", ns=(1, 1))
    again = store.open("report.mdq")
    assert again is not first
    assert again.read("document.md") == b"# Changed\n"


def test_forget_drops_it(project):
    store = PackageStore(project)
    first = store.open("report.mdq")
    store.forget("report.mdq")
    assert store.open("report.mdq") is not first


def test_missing_package(project):
    d = PackageStore(project).open("nothing.mdq")
    assert d.code == "MDQ_READER_NOT_FOUND"


# --- compiling ---------------------------------------------------------------------------------------------------


def test_the_package_opens_its_entrypoint(project):
    path, outcome = compile_document(PackageStore(project), "report.mdq")
    assert path == "report.mdq/document.md"
    assert outcome.ok, outcome.diagnostics
    assert outcome.markdown.startswith("# Quarterly report\n")  # the manifest's metadata
    assert "By Ana." in outcome.markdown
    assert "[costs](sections/costs.md#costs)" in outcome.markdown  # relative to the member, as mdq exports it


def test_a_member_compiles_with_the_manifest_metadata(project):
    path, outcome = compile_document(PackageStore(project), "report.mdq/sections/team.md")
    assert path == "report.mdq/sections/team.md"
    assert outcome.ok
    assert "Led by Ana." in outcome.markdown


def test_a_package_in_a_subfolder(project):
    path, outcome = compile_document(PackageStore(project), "sub/inner.mdq")
    assert path == "sub/inner.mdq/document.md"
    assert outcome.ok


def test_a_text_mdq_compiles_as_before(project):
    path, outcome = compile_document(PackageStore(project), "notes.mdq")
    assert path == "notes.mdq"
    assert outcome.ok and outcome.markdown.startswith("# Notes")


def test_problems_in_a_member_point_into_the_package(tmp_path):
    (tmp_path / "p.mdq").write_bytes(package({"document.md": "# Hi\n\n![[sections/bad.md]]\n",
                                              "sections/bad.md": "Value: {{nope}}\n"}))
    _, outcome = compile_document(PackageStore(tmp_path), "p.mdq")
    assert not outcome.ok
    (d,) = outcome.diagnostics
    assert d.code == "MDQ_UNDEFINED_VARIABLE"
    assert d.path == "p.mdq/sections/bad.md"
    assert d.line == 1


def test_a_member_that_does_not_exist(tmp_path):
    (tmp_path / "p.mdq").write_bytes(report())
    _, outcome = compile_document(PackageStore(tmp_path), "p.mdq/nothing.md")
    assert not outcome.ok
    assert outcome.diagnostics[0].code == "MDQ_MISSING_IMPORT"


def test_a_package_never_reads_the_folder_around_it(tmp_path):
    (tmp_path / "outside.md").write_text("SECRET from the folder\n")
    (tmp_path / "p.mdq").write_bytes(package({"document.md": "# Hi\n\n![[../outside.md]]\n"}))
    _, outcome = compile_document(PackageStore(tmp_path), "p.mdq")
    assert not outcome.ok
    assert all("SECRET" not in d.message for d in outcome.diagnostics)
    assert outcome.diagnostics[0].code in ("MDQ_SECURITY_DENIED", "MDQ_MISSING_IMPORT")


def test_compile_file_refuses_a_path_outside_the_package(project):
    p = PackageStore(project).open("report.mdq")
    with pytest.raises(ValueError):
        compile_file(project, "notes.mdq", package=p)


def test_calc_blocks_point_into_the_package(tmp_path):
    (tmp_path / "p.mdq").write_bytes(package({"document.md": "# Calc\n\n```calc\nx = 2 + 3\n```\n"}))
    _, outcome = compile_document(PackageStore(tmp_path), "p.mdq")
    assert outcome.ok
    (block,) = outcome.data.calc
    assert block.path == "p.mdq/document.md"
    assert block.results[0].value == "5"


# --- hostile and broken packages: one clean diagnostic, never an exception ------------------------------------

M = MANIFEST.encode()
HOSTILE = {
    "not-a-zip": (b"PK\x03\x04 truncated", "MDQ_INVALID_SYNTAX"),
    "traversal": (raw_zip([("manifest.yaml", M), ("document.md", b"x"), ("../evil.md", b"x")]), "MDQ_SECURITY_DENIED"),
    "absolute": (raw_zip([("manifest.yaml", M), ("document.md", b"x"), ("/etc/passwd", b"x")]), "MDQ_SECURITY_DENIED"),
    "backslash": (raw_zip([("manifest.yaml", M), ("document.md", b"x"), ("..\\evil.md", b"x")]),
                  "MDQ_SECURITY_DENIED"),
    "duplicate": (raw_zip([("manifest.yaml", M), ("document.md", b"a"), ("document.md", b"b")]),
                  "MDQ_SECURITY_DENIED"),
    "symlink": (raw_zip([("manifest.yaml", M), ("document.md", b"x"), ("link", b"/etc/passwd")], symlink="link"),
                "MDQ_SECURITY_DENIED"),
    "zip-bomb": (zip_bomb(), "MDQ_RESOURCE_LIMIT"),
    "no-manifest": (raw_zip([("document.md", b"x")]), "MDQ_METADATA_ERROR"),
    "wrong-format": (package({"document.md": "x"}, manifest="format: zip\nversion: '0.1'\nentrypoint: document.md\n"
                                                           "features: [core, package]\n"), "MDQ_UNSUPPORTED_FEATURE"),
    "no-entrypoint": (package({"other.md": "x"}), "MDQ_MISSING_IMPORT"),
}


@pytest.mark.security
@pytest.mark.parametrize("name", sorted(HOSTILE))
def test_hostile_package_fails_safely(tmp_path, name):
    data, code = HOSTILE[name]
    (tmp_path / "bad.mdq").write_bytes(data)
    path, outcome = compile_document(PackageStore(tmp_path), "bad.mdq")
    assert path == "bad.mdq"
    assert not outcome.ok
    (d,) = outcome.diagnostics
    assert d.code == code
    assert d.path == "bad.mdq"
    assert d.message.startswith("package bad.mdq: ")
    # a member path of a broken package says the same
    _, member = compile_document(PackageStore(tmp_path), "bad.mdq/document.md")
    assert member.diagnostics == outcome.diagnostics


def test_open_package_directly():
    assert isinstance(open_package("x.mdq", report()), Package)
    d = open_package("x.mdq", b"junk")
    assert d.code == "MDQ_INVALID_SYNTAX"


def test_an_encrypted_package_without_a_key_asks_for_one(tmp_path):
    pyrage = pytest.importorskip("pyrage")
    (tmp_path / "secret.mdq.age").write_bytes(pyrage.passphrase.encrypt(report(), "correct horse"))
    _, outcome = compile_document(PackageStore(tmp_path), "secret.mdq.age")
    (d,) = outcome.diagnostics
    assert d.code == "MDQ_SECURITY_DENIED"
    assert "Unlock" in d.hint


def test_a_mdq_age_that_is_not_encrypted(tmp_path):
    (tmp_path / "plain.mdq.age").write_text("# just text\n")
    _, outcome = compile_document(PackageStore(tmp_path), "plain.mdq.age")
    assert not outcome.ok
    assert outcome.diagnostics[0].path == "plain.mdq.age"


def test_too_big(tmp_path, monkeypatch):
    from mdq_reader.host import packages
    monkeypatch.setattr(packages, "MAX_PACKAGE_BYTES", 100)
    (tmp_path / "big.mdq").write_bytes(report())
    d = PackageStore(tmp_path).open("big.mdq")
    assert d.code == "MDQ_RESOURCE_LIMIT"
