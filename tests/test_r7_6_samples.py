"""R7.6: more samples for testing the desktop app by hand (samples/11-package-shelf, 12-package-problems,
13-loose-documents). They keep showing what their index pages promise, and broken ones fail with the promised code."""
import re
from pathlib import Path

import pytest

from r5_helpers import client

SAMPLES = Path(__file__).parents[1] / "samples"
SHELF = SAMPLES / "11-package-shelf"
LOOSE = SAMPLES / "13-loose-documents"


def render(root: Path, path: str, c=None, **body) -> dict:
    r = (c or client(root, None)).post("/api/render", json={"path": path, **body}).json()
    r["text"] = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", r["html"]))
    return r


def codes(r: dict) -> list[str]:
    return [d["code"] for d in r["diagnostics"]]


def test_recipe_scales_with_its_input():
    r = render(SHELF, "recipe.mdq", inputs={"servings": "6"})
    assert codes(r) == []
    assert "600 g" in r["text"] and "1.125 L" in r["text"] and "1.2 kg" in r["text"]
    assert "Keeps for three days" in r["text"]  # imported from parts/notes.md#Storage
    assert render(SHELF, "recipe.mdq")["needs_inputs"] == ["servings"]


def test_field_guide_rich_content():
    r = render(SHELF, "field-guide.mdq")
    assert codes(r) == []
    assert "2.875 h" in r["text"] and "0.42 km" in r["text"]
    assert r["html"].count("mermaid") >= 2 and "Nesting season" in r["text"]


def test_quote_inputs_and_rates():
    r = render(SHELF, "quote.mdq", inputs={"client": "Acme", "discount": "10"})
    assert codes(r) == []
    assert "Website quote for Acme" in r["text"] and "7361.64 EUR" in r["text"] and "USD" in r["text"]


def test_encrypted_shelf_packages_unlock():
    c = client(SHELF, None)
    assert render(SHELF, "diary.mdq.age", c)["needs_key"] is True
    assert c.post("/api/unlock", json={"path": "diary.mdq.age", "passphrase": "lighthouse keeper"}).json()["unlocked"]
    assert "Fog until noon" in render(SHELF, "diary.mdq.age", c)["text"]
    identity = (SHELF / "sample-identity.txt").read_text()
    assert c.post("/api/unlock", json={"path": "ledger.mdq.age", "identity": identity}).json()["unlocked"]
    r = render(SHELF, "ledger.mdq.age", c)
    assert codes(r) == [] and "1281.4 EUR" in r["text"]


@pytest.mark.parametrize("name,code", [
    ("not-a-zip.mdq", "MDQ_INVALID_SYNTAX"), ("truncated.mdq", "MDQ_INVALID_SYNTAX"),
    ("no-manifest.mdq", "MDQ_METADATA_ERROR"), ("missing-entrypoint.mdq", "MDQ_MISSING_IMPORT"),
    ("path-traversal.mdq", "MDQ_SECURITY_DENIED"), ("bad-variable.mdq", "MDQ_UNDEFINED_VARIABLE"),
    ("garbled.mdq.age", "MDQ_INVALID_SYNTAX"),
])
def test_package_problems_fail_as_promised(name, code):
    assert code in codes(render(SAMPLES / "12-package-problems", name))


def test_hostile_package_is_inert():
    r = render(SAMPLES / "12-package-problems", "hostile-html.mdq")
    html = r["html"].lower()
    assert "<script" not in html and "onerror" not in html and "<iframe" not in html and 'href="javascript:' not in html


def test_loose_documents():
    r = render(LOOSE, "meeting-notes.mdq", inputs={"show_private": "true"})
    assert codes(r) == [] and "90 min in all (1.5 h)" in r["text"] and "Private notes" in r["text"]
    assert "Private notes" not in render(LOOSE, "meeting-notes.mdq", inputs={"show_private": "false"})["text"]
    assert codes(render(LOOSE, "maths-and-diagrams.mdq")) == []
    assert codes(render(LOOSE, "empty.md")) == []
    assert "Café notes" in render(LOOSE, "café notes.md")["text"]
    assert render(LOOSE, "long-read.md")["html"].count("<h2") == 41  # contents + 40 chapters
    broken = codes(render(LOOSE, "links.md"))
    assert broken.count("MDQ_READER_BROKEN_LINK") == 3  # outside the root, missing file, missing heading
