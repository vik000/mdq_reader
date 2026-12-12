"""R2.4: the source view. POST /api/source returns a text file under the root; the page shows it with line
numbers, and clicking a problem opens its file at the problem's line and column."""
import os
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from mdq_reader.api.app import create_app
from mdq_reader.api.security import TOKEN_HEADER, Guard
from mdq_reader.host import project
from mdq_reader.host.mdq_adapter import compile_file
from mdq_reader.host.project import SourceError, read_source

SAMPLES = Path(__file__).parents[1] / "samples"
STATIC = Path(__file__).parents[1] / "src" / "mdq_reader" / "static"
PORT = 8765
TOKEN = "test-token-0123456789"


def client_for(root: Path) -> TestClient:
    return TestClient(create_app(root, None, Guard(PORT, TOKEN)), base_url=f"http://127.0.0.1:{PORT}",
                      headers={TOKEN_HEADER: TOKEN})


# --- read_source ----------------------------------------------------------------------------------------------


def test_reads_documents_metadata_and_data_files():
    root = SAMPLES / "02-team-handbook"
    assert read_source(root, "handbook/glossary.md").text.startswith("# Glossary")
    assert read_source(root, "data/team.yaml").path == "data/team.yaml"
    assert "company" in read_source(root, ".mdq.yaml").text  # hidden metadata files can be shown
    assert read_source(root, "/handbook/glossary.md").path == "handbook/glossary.md"


@pytest.mark.parametrize(("path", "code"), [
    ("handbook/chapters/images/team.svg", "MDQ_READER_NOT_TEXT"),
    ("keys/secret.key", "MDQ_READER_NOT_TEXT"),
    ("nope.md", "MDQ_READER_NOT_FOUND"),
    ("handbook", "MDQ_READER_NOT_TEXT"),
    ("", "MDQ_READER_NOT_FOUND"),
    ("a\0.md", "MDQ_READER_NOT_FOUND"),
    ("../../README.md", "MDQ_READER_OUTSIDE_ROOT"),
    ("handbook/../../01-trip-budget/trip.mdq", "MDQ_READER_OUTSIDE_ROOT"),
])
def test_refuses_what_it_must_not_show(path, code):
    with pytest.raises(SourceError) as e:
        read_source(SAMPLES / "02-team-handbook", path)
    assert e.value.code == code


@pytest.mark.skipif(not hasattr(os, "symlink"), reason="no symlinks")
def test_a_symlink_out_of_the_root_is_refused(tmp_path):
    (tmp_path / "secret.md").write_text("secret")
    root = tmp_path / "root"
    root.mkdir()
    try:
        (root / "link.md").symlink_to(tmp_path / "secret.md")
    except OSError:
        pytest.skip("cannot create symlinks here")
    with pytest.raises(SourceError) as e:
        read_source(root, "link.md")
    assert e.value.code == "MDQ_READER_OUTSIDE_ROOT"


def test_invalid_utf8_is_shown_with_replacement_characters():
    src = read_source(SAMPLES / "05-problems", "latin1.md")
    assert "�" in src.text


def test_a_big_file_is_shown_in_part(tmp_path, monkeypatch):
    monkeypatch.setattr(project, "MAX_SOURCE_BYTES", 10)
    (tmp_path / "big.md").write_text("0123456789abcdef")
    src = read_source(tmp_path, "big.md")
    assert src.text == "0123456789" and src.truncated


def test_a_cut_multibyte_character_does_not_fail(tmp_path, monkeypatch):
    monkeypatch.setattr(project, "MAX_SOURCE_BYTES", 2)
    (tmp_path / "big.md").write_text("aé", encoding="utf-8")  # 3 bytes, cut inside é
    assert read_source(tmp_path, "big.md").text == "a�"


# --- API ------------------------------------------------------------------------------------------------------


def test_api_source():
    r = client_for(SAMPLES / "06-wiki").post("/api/source", json={"path": "guides/setup.md"})
    assert r.status_code == 200
    body = r.json()
    assert body["path"] == "guides/setup.md" and body["diagnostics"] == [] and body["truncated"] is False
    assert body["text"].startswith("# Set up your machine\n")


def test_api_source_problems_are_data():
    body = client_for(SAMPLES / "06-wiki").post("/api/source", json={"path": "../README.md"}).json()
    assert body["text"] is None
    assert [d["code"] for d in body["diagnostics"]] == ["MDQ_READER_OUTSIDE_ROOT"]


def test_api_source_needs_the_token_and_a_path():
    app = create_app(SAMPLES / "06-wiki", None, Guard(PORT, TOKEN))
    assert TestClient(app, base_url=f"http://127.0.0.1:{PORT}").post(
        "/api/source", json={"path": "index.mdq"}).status_code == 401
    assert client_for(SAMPLES / "06-wiki").post("/api/source", json={}).status_code == 422
    assert client_for(SAMPLES / "06-wiki").post("/api/source", json={"path": "x", "y": 1}).status_code == 422


# --- problems point at files the source view can open ----------------------------------------------------------


@pytest.mark.parametrize(("root", "entry"), [
    ("05-problems", "undefined-variable.mdq"), ("05-problems", "bad-calc.mdq"), ("05-problems", "missing-import.mdq"),
])
def test_diagnostics_point_at_a_line_of_a_readable_file(root, entry):
    (d,) = compile_file(SAMPLES / root, entry).diagnostics
    assert d.path and d.line
    text = read_source(SAMPLES / root, d.path).text
    assert d.line <= len(text.splitlines())


def test_columns_count_code_points_as_the_page_does(tmp_path):
    # The page marks the column with Array.from(line) (code points); mdq counts the same way.
    (tmp_path / "a.md").write_text("# T\n\nCafé ü {{nope}}\n", encoding="utf-8")
    (d,) = compile_file(tmp_path, "a.md").diagnostics
    line = read_source(tmp_path, "a.md").text.splitlines()[d.line - 1]
    assert line[d.column - 1] == "{"


def test_page_has_the_source_view():
    page = (STATIC / "index.html").read_text()
    for el in ("mdqr-view-source", "mdqr-source", "mdqr-source-text", "mdqr-source-close"):
        assert f'id="{el}"' in page
    js = (STATIC / "main.js").read_text()
    assert "openSource(d.path, d.line, d.column)" in js
    assert "innerHTML" not in js.split("// --- source view")[1].split("// --- documents")[0]  # text only
    assert "export function source(path)" in (STATIC / "api.js").read_text()
