"""R18.1 Front-matter edits. `POST /api/metadata` reads a document's front matter, or changes ONE key of it through
mdq's front-matter editor (mdq E8.1j: set, remove, rename) and answers the new text. The reader never writes YAML
itself, and nothing is written to disk: the page puts the new text in the editor as one change, saved like any
other edit. A change mdq refuses is a problem and the text stays as it was."""
from __future__ import annotations

import pytest

from r5_helpers import client  # noqa: F401

DOC = """---
# Properties
title: 'Crate watch'   # shown in the tab
lang: en
variables:
  price:
    type: number
    source:
      kind: http
      url: https://api.example.org/price
      format: json
      select: /p
---
# {{document.title}}

Price {{price}}.
"""


@pytest.fixture
def project(tmp_path):
    root = tmp_path / "p"
    root.mkdir()
    (root / "d.md").write_text(DOC)
    (root / ".mdq.yaml").write_text("variables:\n  rate:\n    type: number\n    source:\n      kind: http\n"
                                    "      url: https://data.example.net/r\n      format: text\n")
    return root


@pytest.fixture
def c(project):
    return client(project, "d.md")


def post(c, **body):
    r = c.post("/api/metadata", json={"path": "d.md", **body})
    assert r.status_code == 200, r.text
    return r.json()


def test_read_from_disk(c):
    a = post(c)
    assert a["metadata"]["title"] == "Crate watch" and a["problem"] is None and a["kind"] == "markdown"
    assert a["text"] == DOC and a["changed"] is False
    assert {s["name"]: s["here"] for s in a["sources"]} == {"price": True, "rate": False}
    price = next(s for s in a["sources"] if s["name"] == "price")
    assert (price["url"], price["format"], price["select"], price["host"]) == (
        "https://api.example.org/price", "json", "/p", "api.example.org")


def test_set_changes_one_line_and_writes_nothing(c, project):
    a = post(c, text=DOC, op="set", key=["title"], value="Crate news")
    assert a["text"] == DOC.replace("'Crate watch'", "'Crate news'") and a["changed"] is True
    assert a["metadata"]["title"] == "Crate news"
    assert (project / "d.md").read_text() == DOC  # nothing written
    assert not (project / ".mdq-reader").exists()


def test_nested_set_remove_and_rename(c):
    a = post(c, text=DOC, op="set", key=["variables", "price", "unit"], value="USD")
    assert "    type: number\n    source:" in a["text"] and "      select: /p\n    unit: USD\n" in a["text"]
    b = post(c, text=a["text"], op="remove", key=["variables", "price", "unit"])
    assert b["text"] == DOC
    r = post(c, text=DOC, op="rename", key=["variables", "price"], new_name="share_price")
    assert "  share_price:\n" in r["text"] and {s["name"] for s in r["sources"]} == {"share_price", "rate"}


def test_unsaved_text_counts(c):
    text = DOC.replace("lang: en\n", "lang: en\nauthor: Ana\n")
    a = post(c, text=text)
    assert a["metadata"]["author"] == "Ana" and a["changed"] is False


def test_a_refused_change_is_a_problem_and_keeps_the_text(c):
    a = post(c, text=DOC, op="set", key=["title", "sub"], value="x")
    assert a["changed"] is False and a["text"] == DOC
    assert a["problem"]["code"] == "MDQ_METADATA_ERROR" and "not a mapping" in a["problem"]["message"]
    b = post(c, text=DOC, op="remove", key=["nope"])
    assert b["problem"]["code"] == "MDQ_METADATA_ERROR" and b["changed"] is False


def test_invalid_yaml_is_a_problem(c):
    broken = "---\ntitle: a\ntitle: b\n---\nx\n"
    a = post(c, text=broken)
    assert a["metadata"] is None and a["problem"]["code"] == "MDQ_METADATA_ERROR"
    b = post(c, text=broken, op="set", key=["lang"], value="en")
    assert b["changed"] is False and b["text"] == broken


def test_values(c):
    a = post(c, text="# x\n", op="set", key=["authors"], value=["Ana", "Bo"])
    assert a["text"] == "---\nauthors: [Ana, Bo]\n---\n# x\n"
    a = post(c, text="# x\n", op="set", key=["n"], value=3)
    assert a["metadata"]["n"] == "3"  # numbers are decimal text
    r = c.post("/api/metadata", json={"path": "d.md", "text": "x", "op": "set", "key": ["n"], "value": 1.5})
    assert r.status_code == 422  # never a float


def test_requests_are_checked(c):
    assert c.post("/api/metadata", json={"path": "nope.md"}).status_code == 404
    assert c.post("/api/metadata", json={"path": "../d.md"}).status_code in (400, 404)
    # a change needs the editor's text, a key, and rename a new name
    assert c.post("/api/metadata", json={"path": "d.md", "op": "set", "key": ["a"], "value": "b"}).status_code == 422
    assert c.post("/api/metadata", json={"path": "d.md", "text": DOC, "op": "set"}).status_code == 422
    assert c.post("/api/metadata", json={"path": "d.md", "text": DOC, "op": "rename", "key": ["lang"]}).status_code == 422
    assert c.post("/api/metadata", json={"path": "d.md", "x": 1}).status_code == 422
    deep: object = "v"
    for _ in range(12):
        deep = [deep]
    assert c.post("/api/metadata", json={"path": "d.md", "text": "x", "op": "set", "key": ["a"],
                                         "value": deep}).status_code == 422


def test_the_api_needs_the_token(project):
    from fastapi.testclient import TestClient

    from mdq_reader.api.app import create_app
    from mdq_reader.api.security import Guard
    plain = TestClient(create_app(project, "d.md", Guard(8765, "t" * 43)), base_url="http://127.0.0.1:8765")
    assert plain.post("/api/metadata", json={"path": "d.md"}).status_code == 401


def test_metadata_files_are_yaml(c):
    a = c.post("/api/metadata", json={"path": ".mdq.yaml"}).json()
    assert a["kind"] == "yaml" and a["metadata"]["variables"]["rate"]["type"] == "number"
