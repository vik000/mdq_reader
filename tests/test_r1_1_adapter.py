"""R1.1: the mdq adapter compiles one file under a root and turns MDQ errors into diagnostics."""
import os
from pathlib import Path, PurePosixPath

import pytest

from mdq_reader.host.diagnostics import Diagnostic
from mdq_reader.host.mdq_adapter import Outcome, compile_file


@pytest.fixture
def root(tmp_path: Path) -> Path:
    r = tmp_path / "root"
    (r / "sub").mkdir(parents=True)
    (r / "a.md").write_text("---\ntitle: Hello\n---\n# {{document.title}}\n\n| a |\n|---|\n| 1 |\n\n- [ ] task\n")
    (r / "sub" / "b.mdq").write_text("```calc\nx = 2 * 3\n```\n\nx is {{calc.x}}\n")
    (r / "error.mdq").write_text("# Bad\n\nValue {{variables.nope}}\n")
    (r / "latin1.md").write_bytes("# caf\xe9\n".encode("latin-1"))
    (r / "raw.md").write_text("<script>alert(1)</script>\n")
    (tmp_path / "outside.md").write_text("secret\n")
    return r


def only(outcome: Outcome) -> Diagnostic:
    assert outcome.markdown is None and not outcome.ok
    assert len(outcome.diagnostics) == 1
    return outcome.diagnostics[0]


def test_good_file_gives_markdown_and_no_diagnostics(root):
    out = compile_file(root, "a.md")
    assert out.ok and out.diagnostics == ()
    assert "# Hello" in out.markdown


def test_gfm_profile_keeps_tables_and_task_lists(root):
    md = compile_file(root, "a.md").markdown
    assert "| 1 |" in md
    assert "- [ ] task" in md


def test_mdq_file_in_a_subfolder_with_calc(root):
    out = compile_file(root, "sub/b.mdq")
    assert out.ok
    assert "x is 6" in out.markdown
    assert "```calc" not in out.markdown  # calc blocks are removed from the output


@pytest.mark.parametrize("path", [PurePosixPath("sub/b.mdq"), "sub/../a.md"])
def test_path_forms(root, path):
    assert compile_file(root, path).ok


def test_root_may_be_a_str(root):
    assert compile_file(os.fspath(root), "a.md").ok


def test_mdq_error_becomes_a_located_diagnostic(root):
    d = only(compile_file(root, "error.mdq"))
    assert d == Diagnostic("MDQ_UNDEFINED_VARIABLE", 'undefined variable "variables.nope"', "error.mdq", 3, 7)
    assert d.severity == "error"


def test_missing_file(root):
    d = only(compile_file(root, "nope.md"))
    assert d.code == "MDQ_MISSING_IMPORT"
    assert d.line is None and d.column is None


def test_folder_is_not_a_document(root):
    assert only(compile_file(root, "sub")).code == "MDQ_MISSING_IMPORT"


def test_non_utf8_file(root):
    d = only(compile_file(root, "latin1.md"))
    assert d.code == "MDQ_INVALID_SYNTAX"
    assert (d.path, d.line) == ("latin1.md", 1)


@pytest.mark.security
@pytest.mark.parametrize("path", ["../outside.md", "sub/../../outside.md", "/etc/passwd"])
def test_paths_leaving_the_root_are_denied(root, path):
    d = only(compile_file(root, path))
    assert d.code == "MDQ_SECURITY_DENIED"
    assert "secret" not in d.message


@pytest.mark.security
def test_symlink_leaving_the_root_is_denied(root):
    link = root / "link.md"
    try:
        link.symlink_to(root.parent / "outside.md")
    except OSError:
        pytest.skip("symlinks not available")
    assert only(compile_file(root, "link.md")).code == "MDQ_SECURITY_DENIED"


def test_empty_path(root):
    assert only(compile_file(root, "")).code == "MDQ_INVALID_SYNTAX"


def test_raw_html_is_passed_through_for_the_renderer_to_sanitise(root):
    # The library does not sanitise; R1.2's render() does. This pins that contract.
    assert "<script>" in compile_file(root, "raw.md").markdown


def test_bad_root_raises(tmp_path):
    with pytest.raises(ValueError):
        compile_file(tmp_path / "missing", "a.md")


def test_bad_path_type_raises(root):
    with pytest.raises(TypeError):
        compile_file(root, 42)


def test_only_the_adapter_imports_mdq():
    src = Path(__file__).parents[1] / "src" / "mdq_reader"
    importers = sorted(
        p.relative_to(src).as_posix()
        for p in src.rglob("*.py")
        if any(line.startswith(("import mdq", "from mdq ", "from mdq.")) for line in p.read_text().splitlines())
    )
    assert importers == ["host/mdq_adapter.py"]
