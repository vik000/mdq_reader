"""R4.6, the R4 gate.

1. Results match the library's vectors: every calc, unit and currency conformance case of the pinned mdq
   (tests/fixtures/r4/library-vectors.json, copied by scripts/sync_library_vectors.py) goes through the reader's
   own API and gives the library's expected output or diagnostic.
2. Decimals never pass through binary float: no float on the wire, none in the reader's code paths, exact
   28-digit results on the page.
3. Units are shown with the catalogue version.
"""
import hashlib
import json
import re
import tomllib
from pathlib import Path

import mdq  # the gate cross-checks against the library itself
import pytest
from fastapi.testclient import TestClient

from mdq_reader.api.app import STATIC_DIR, create_app
from mdq_reader.api.security import Guard
from mdq_reader.render.html import render

ROOT = Path(__file__).parents[1]
SAMPLES = ROOT / "samples"
VECTORS = json.loads((ROOT / "tests" / "fixtures" / "r4" / "library-vectors.json").read_text(encoding="utf-8"))
TOKEN = "g" * 43

# The library passes these two cases' values as undeclared `inputs`. The reader only asks for declared host-supplied
# variables (R4.1), so the same value goes in through a declaration and the Inputs API, as a user would type it.
DECLARED_INPUTS = {
    "b-calc-host-input": ("variables:\n  n:\n    type: number\n", {"n": "4"}),
    "b-calc-host-input-quantity": ("variables:\n  d:\n    type: number\n    unit: miles\n", {"d": "12"}),
}


def no_floats(text: str) -> dict:
    def refuse(s: str) -> None:
        raise AssertionError(f"binary float in the API answer: {s}")
    return json.loads(text, parse_float=refuse)


def client_for(root: Path, entry: str) -> TestClient:
    return TestClient(create_app(root, entry, Guard(8765, TOKEN)), base_url="http://127.0.0.1:8765",
                      headers={"X-MDQ-Token": TOKEN})


# --- 1. library vectors ------------------------------------------------------------------------------------


def test_vectors_come_from_the_pinned_mdq():
    pin = tomllib.loads((ROOT / "pyproject.toml").read_text())["tool"]["uv"]["sources"]["mdq"]["rev"]
    assert VECTORS["mdq_commit"] == pin, "re-run scripts/sync_library_vectors.py against the pinned mdq"
    assert len(VECTORS["cases"]) >= 80
    rules = {r for c in VECTORS["cases"] for r in c["rules"]}
    # every spec 8.9 vector and each F11-F15 family is there
    assert {f"CALC-VEC-{i:02}" for i in range(1, 11)} <= rules
    assert any(r.startswith("UCAT-") for r in rules) and any(r.startswith("FX-") for r in rules)


@pytest.mark.parametrize("case", VECTORS["cases"], ids=[c["id"] for c in VECTORS["cases"]])
def test_reader_matches_the_library_vector(case, tmp_path):
    files = dict(case["files"])
    inputs: dict[str, str] = {}
    if case.get("options"):
        assert set(case["options"]) == {"inputs"} and case["id"] in DECLARED_INPUTS, case["options"]
        front, inputs = DECLARED_INPUTS[case["id"]]
        files[case["entry"]] = f"---\n{front}---\n" + files[case["entry"]]
    for name, text in files.items():
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text(text, encoding="utf-8")
    c = client_for(tmp_path, case["entry"])
    for mode in ("rich", "plain"):
        r = c.post("/api/render", json={"mode": mode, "inputs": inputs})
        assert r.status_code == 200
        answer = no_floats(r.text)
        expect = case["expect"]
        if "output" in expect:
            errors = [d for d in answer["diagnostics"] if d["severity"] == "error"]
            assert errors == [], errors
            # Same HTML as the library's expected Markdown rendered by the same renderer: the same values, exactly.
            assert answer["html"] == render(expect["output"], document=case["entry"], rich=mode == "rich")
        else:
            (want,) = expect["diagnostics"]
            got = answer["diagnostics"][0]
            assert answer["html"] == "" and answer["data"] is None
            assert got["code"] == want["code"]
            for key in ("path", "line", "column"):
                if key in want:
                    assert got[key] == want[key], (key, got)


def test_spec_vectors_show_on_the_page_exactly():
    """Spec 8.9 table: the rendered values are the library's, digit for digit."""
    by_id = {c["id"]: c for c in VECTORS["cases"]}
    assert by_id["b-calc-vec-04"]["expect"]["output"] == "v 25.2\n"
    assert by_id["b-calc-vec-05"]["expect"]["output"] == "v 19.312128 km\n"


# --- 2. no binary float ------------------------------------------------------------------------------------


def _code(path: Path) -> str:
    text = path.read_text(encoding="utf-8")
    if path.suffix == ".py":
        text = re.sub(r'"""[\s\S]*?"""|#[^\n]*', "", text)  # docstrings and comments
    else:
        text = re.sub(r"/\*[\s\S]*?\*/|(?<!:)//[^\n]*", "", text)
    return text


def test_reader_code_never_makes_a_float():
    py = {p: _code(p) for p in (ROOT / "src" / "mdq_reader").rglob("*.py")}
    for p, code in py.items():
        assert not re.search(r"\bfloat\(", code), p
        for call in re.findall(r"json\.loads?\([^\n]*", code):
            assert "parse_float=Decimal" in call, (p, call)
    js = {p: _code(p) for p in STATIC_DIR.glob("*.js")}
    for p, code in js.items():
        for forbidden in ("parseFloat", "Number(", "toFixed", "toPrecision", "valueAsNumber"):
            assert forbidden not in code, (p.name, forbidden)
    # the inputs are never <input type="number"> (the browser would reformat and round them)
    assert 'type = "number"' not in js[STATIC_DIR / "data.js"]


@pytest.mark.parametrize("sample,entry,body", [
    ("01-trip-budget", "trip.mdq", {}),
    ("08-calc", "solar.mdq", {"inputs": {"client": "A", "discount": "12.345678901234567890123456789"}}),
    ("08-calc", "solar.mdq", {"inputs": {"client": "A", "discount": "5"}, "valuation": "2026-11-28T00:00:00Z",
                              "show_calc": True}),
])
def test_samples_are_exact_on_the_wire(sample, entry, body):
    answer = no_floats(client_for(SAMPLES / sample, entry).post("/api/render", json=body).text)
    assert answer["diagnostics"] == []
    for b in answer["data"]["calc"]:
        for r in b["results"]:
            assert isinstance(r["value"], str) and re.fullmatch(r"-?\d+(\.\d+)?", r["value"]), r
            for o in r["observations"]:
                assert isinstance(o["rate"], str)


def test_a_long_decimal_input_keeps_every_digit():
    body = {"inputs": {"client": "A", "discount": "12.345678901234567890123456789"}}
    answer = client_for(SAMPLES / "08-calc", "solar.mdq").post("/api/render", json=body).json()
    rows = {r["name"]: r["text"] for r in answer["data"]["variables"]}
    assert rows["discount"] == "12.345678901234567890123456789"  # 29 significant digits, not 12.345678901234567


# --- 3. units with the catalogue version, in a real browser ------------------------------------------------


@pytest.mark.browser
def test_r4_tour_in_the_browser(serve, open_page):
    from playwright.sync_api import expect

    w = open_page(serve(SAMPLES / "08-calc", "solar.mdq"))
    page = w.page
    panel = page.locator("#mdqr-data")
    health_version = mdq.unit_catalogue().version  # what the pinned library evaluates with
    panel.get_by_label("client").fill("Ada Lovelace")
    panel.get_by_label("discount").fill("5")
    panel.get_by_label("discount").press("Enter")
    doc = page.locator("#mdqr-document")
    expect(doc).to_contain_text("Prepared by Victor for Ada Lovelace (Rooftop studio)")

    # every unit carries its catalogue name and version; the version line is under the results
    units = panel.locator(".mdqr-calc abbr.unit")
    expect(units.first).to_be_visible()
    titles = units.evaluate_all("els => els.map(e => e.title)")
    unit_titles = [t for t in titles if "ISO 4217" not in t]
    assert unit_titles and all(t.endswith(f"(MDQ unit catalogue {health_version})") for t in unit_titles), titles
    assert "kilowatt hour (MDQ unit catalogue 0.1.0-draft)" in titles
    expect(panel.locator(".mdqr-catalogue")).to_have_text(f"Units: MDQ unit catalogue {health_version}")

    # 28-digit results reach the page untouched, in the document and in the panel
    expect(doc).to_contain_text("67.34154166666666666666666667 EUR a month")
    expect(doc).to_contain_text("3.106855961186669848087170922 miles")
    expect(panel.locator("tr", has=page.locator("th", has_text=re.compile(r"^run$")))).to_contain_text(
        "3.106855961186669848087170922 miles")

    # valuation and calc source together
    page.get_by_label("Valuation time").select_option("2026-12-04T16:00:00+01:00")
    expect(doc.locator("td", has_text="8758.9796415 USD")).to_have_count(1)  # 8080.985 * 1.0839
    page.keyboard.press("c")
    expect(doc.locator("pre.mdq-calc")).to_have_count(3)
    expect(doc.locator("pre.mdq-calc").nth(1)).to_contain_text("in_usd = taxed to USD = 8758.9796415 USD")
    assert w.errors == [] and w.foreign == [] and w.dialogs == []


def test_vector_file_is_unchanged_since_sync():
    """The copied cases are the library's, byte for byte in content (guards against hand edits)."""
    sources = VECTORS["sources"]
    assert set(sources) == {"conformance/cases/extended-markdown-8-11.json",
                            "conformance/cases/units-sources-package.json"}
    assert all(re.fullmatch(r"[0-9a-f]{64}", h) for h in sources.values())
    mdq_checkout = ROOT.parent / "mdq"
    if (mdq_checkout / ".git").is_dir():
        import subprocess
        head = subprocess.run(["git", "-C", str(mdq_checkout), "rev-parse", "--short=7", "HEAD"],
                              capture_output=True, text=True, check=False).stdout.strip()
        if head == VECTORS["mdq_commit"]:
            for name, digest in sources.items():
                assert hashlib.sha256((mdq_checkout / name).read_bytes()).hexdigest() == digest
