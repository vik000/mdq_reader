"""R4.1: a document's variables, inputs, calc results and exchange rates reach the API, all numbers as text."""
import json
from decimal import Decimal
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from mdq_reader.api.app import create_app
from mdq_reader.api.security import Guard
from mdq_reader.host.data import decimal_text, rows
from mdq_reader.host.mdq_adapter import compile_file, unit_catalogue_version
from mdq_reader.host.rates import RATES_FILE, choose_valuation, load_rates

SAMPLES = Path(__file__).parents[1] / "samples"
TOKEN = "t" * 43
FENCE = "```"


def client_for(root: Path, entry: str | None = None) -> TestClient:
    app = create_app(root, entry, Guard(8765, TOKEN))
    return TestClient(app, base_url="http://127.0.0.1:8765", headers={"X-MDQ-Token": TOKEN})


def no_floats(text: str) -> dict:
    """Parse an API answer, failing on any JSON number with a fraction or exponent (a float on the wire)."""
    def refuse(s: str) -> None:
        raise AssertionError(f"binary float in the API answer: {s}")
    return json.loads(text, parse_float=refuse)


def render(c: TestClient, **body) -> dict:
    r = c.post("/api/render", json=body)
    assert r.status_code == 200, r.text
    return no_floats(r.text)


def write_rates(root: Path, observations) -> None:
    (root / ".mdq-reader").mkdir(exist_ok=True)
    (root / RATES_FILE).write_text(json.dumps({"observations": observations}))


OBS = [
    {"id": "a", "from": "EUR", "to": "USD", "rate": "1.1", "observed_at": "2026-12-01T00:00:00Z", "provider": "ECB"},
    {"id": "b", "from": "EUR", "to": "USD", "rate": "1.2", "observed_at": "2026-12-08T00:00:00Z", "provider": "ECB",
     "market": "spot"},
]


# --- the data layer ----------------------------------------------------------------------------------------


@pytest.mark.parametrize("d,text", [
    (Decimal(6), "6"), (Decimal("1.50"), "1.5"), (Decimal("1E+3"), "1000"), (Decimal("-0"), "0"),
    (Decimal("0.0000001"), "0.0000001"), (Decimal("99.99999999999999999999999999"), "99.99999999999999999999999999"),
])
def test_decimal_text_is_exact_and_never_exponent(d, text):
    assert decimal_text(d) == text


@pytest.mark.parametrize("bad", [Decimal("NaN"), Decimal("Infinity")])
def test_decimal_text_refuses_non_finite(bad):
    with pytest.raises(ValueError):
        decimal_text(bad)


def test_rows_flatten_in_document_order():
    r, truncated = rows({"a": Decimal(1), "m": {"x": True, "y": None}, "l": ["p", {"q": Decimal("2.50")}]})
    assert [(x.name, x.kind, x.text) for x in r] == [
        ("a", "number", "1"), ("m", "map", "2 entries"), ("m.x", "boolean", "true"), ("m.y", "null", ""),
        ("l", "list", "2 items"), ("l[0]", "string", "p"), ("l[1]", "map", "1 entry"), ("l[1].q", "number", "2.5"),
    ]
    assert truncated is False


def test_rows_refuse_a_float():
    with pytest.raises(TypeError):
        rows({"x": 1.5})


def test_rows_are_capped():
    r, truncated = rows({f"k{i}": Decimal(i) for i in range(3000)})
    assert len(r) == 2000 and truncated


# --- adapter -----------------------------------------------------------------------------------------------


def test_trip_sample_data():
    out = compile_file(SAMPLES / "01-trip-budget", "trip.mdq")
    data = out.data
    assert [(r.name, r.text) for r in data.document] == [("title", "Lisbon team trip"), ("owner", "Victor")]
    by_name = {r.name: r for r in data.variables}
    assert (by_name["travellers"].kind, by_name["travellers"].text) == ("number", "6")
    assert by_name["hotel_rate"].text == "95 EUR"
    assert by_name["rooms[1].name"].text == "Grace"
    assert data.unit_catalogue == unit_catalogue_version() == "0.1.0-draft"
    first, second = data.calc
    assert (first.path, first.line) == ("trip.mdq", 21)
    total = next(r for r in first.results if r.name == "total")
    assert (total.type, total.value, total.currency, total.display, total.unit) == ("money", "3960", "EUR",
                                                                                   "3960 EUR", None)
    walk_km = next(r for r in second.results if r.name == "walk_km")
    assert (walk_km.value, walk_km.unit, walk_km.unit_name) == ("10.460736", "km", "kilometre")
    assert out.inputs == ()


def test_values_are_strings_all_the_way_down():
    def walk(v):
        assert not isinstance(v, (float, Decimal)), v
        if isinstance(v, dict):
            for x in v.values():
                walk(x)
        elif isinstance(v, (list, tuple)):
            for x in v:
                walk(x)
    from dataclasses import asdict
    walk(asdict(compile_file(SAMPLES / "01-trip-budget", "trip.mdq").data))


@pytest.fixture
def doc(tmp_path: Path) -> Path:
    (tmp_path / "d.mdq").write_text(
        "---\nvariables:\n  who:\n    type: string\n  n:\n    type: number\n  ok:\n    type: boolean\n---\n"
        f"{FENCE}calc\nx = n * 3\n{FENCE}\n{{{{who}}}} {{{{calc.x}}}} {{{{ok}}}}\n")
    return tmp_path


def test_missing_inputs_are_offered_and_explained(doc):
    out = compile_file(doc, "d.mdq")
    assert not out.ok
    assert [(i.name, i.type, i.value) for i in out.inputs] == [("who", "string", None), ("n", "number", None),
                                                               ("ok", "boolean", None)]
    (d,) = out.diagnostics
    assert d.code == "MDQ_SOURCE_UNRESOLVED" and "under Inputs" in d.hint


def test_inputs_are_typed_exactly(doc):
    out = compile_file(doc, "d.mdq", inputs={"who": "Ada", "n": "0.1", "ok": "true"})
    assert out.ok, out.diagnostics
    assert out.markdown.strip() == "Ada 0.3 true"  # 0.1 * 3 in binary float would be 0.30000000000000004
    assert [i.value for i in out.inputs] == ["Ada", "0.1", "true"]


@pytest.mark.parametrize("inputs,fragment", [
    ({"n": "1e3"}, "not a decimal"), ({"n": "1,000"}, "not a decimal"), ({"n": "NaN"}, "not a decimal"),
    ({"n": "inf"}, "not a decimal"), ({"ok": "yes"}, "true or false"), ({"nope": "1"}, "declares no"),
    ({"who": "x" * 1001}, "longer than"),
])
def test_bad_inputs_are_reported_not_guessed(doc, inputs, fragment):
    out = compile_file(doc, "d.mdq", inputs=inputs)
    assert not out.ok
    assert [d.code for d in out.diagnostics] == ["MDQ_READER_BAD_INPUT"]
    assert fragment in out.diagnostics[0].message


def test_empty_input_means_not_supplied(doc):
    out = compile_file(doc, "d.mdq", inputs={"who": "", "n": "2", "ok": "false"})
    assert out.diagnostics[0].code == "MDQ_SOURCE_UNRESOLVED" and "'who'" in out.diagnostics[0].message


def test_source_variable_is_not_an_input():
    out = compile_file(SAMPLES / "04-portfolio", "portfolio.mdq", inputs={"price": "1"})
    assert [d.code for d in out.diagnostics] == ["MDQ_READER_BAD_INPUT"]
    assert [i.name for i in out.inputs] == ["quarter"]


def test_show_calc_keeps_the_source():
    out = compile_file(SAMPLES / "01-trip-budget", "trip.mdq", show_calc=True)
    assert f"{FENCE}calc\nhotel = hotel_rate * nights * travellers\n" in out.markdown
    assert f"{FENCE}calc" not in compile_file(SAMPLES / "01-trip-budget", "trip.mdq").markdown


# --- rates -------------------------------------------------------------------------------------------------


def test_no_rates_file(tmp_path):
    r = load_rates(tmp_path)
    assert r.observations == () and r.problem is None
    v, problem = choose_valuation(r, None)
    assert (v.value, v.is_default, v.choices, problem) == (None, True, (), None)


def test_rates_file_and_default_valuation(tmp_path):
    obs = [*OBS, {"from": "EUR", "to": "GBP", "rate": "0.83", "observed_at": "2026-12-08T03:00:00+05:00",
                  "provider": "x"}]
    write_rates(tmp_path, obs)
    r = load_rates(tmp_path)
    assert r.problem is None and len(r.observations) == 3
    v, _ = choose_valuation(r, None)
    # 03:00+05:00 is 22:00 the day before in UTC: ordering is by instant, not by text
    assert v.choices == ("2026-12-01T00:00:00Z", "2026-12-08T03:00:00+05:00", "2026-12-08T00:00:00Z")
    assert v.value == "2026-12-08T00:00:00Z" and v.is_default


def test_json_number_rate_is_read_exactly(tmp_path):
    (tmp_path / ".mdq-reader").mkdir()
    (tmp_path / RATES_FILE).write_text('{"observations": [{"from": "EUR", "to": "USD", "rate": 1.10000000000000008881,'
                                       ' "observed_at": "2026-12-01T00:00:00Z", "provider": "p"}]}')
    (obs,) = load_rates(tmp_path).observations
    assert obs["rate"] == "1.10000000000000008881"  # through float it would be 1.1


def one(**changes) -> str:
    return json.dumps({"observations": [{"from": "EUR", "to": "USD", "rate": "1", "observed_at": "2026-12-01T00:00:00Z",
                                         "provider": "p", **changes}]})


@pytest.mark.parametrize("text,fragment", [
    ("not json", "not valid JSON"), ("[]", "must be"), ('{"observations": {}}', "must be"),
    ('{"observations": [], "x": 1}', "must be"), ('{"observations": [1]}', "not an object"),
    ('{"observations": [{"from": "EUR"}]}', "misses"),
    (one(url="x"), "unknown keys: url"), (one(rate="x"), "not a decimal"),
    (one(observed_at="2026-12-01"), "observed_at"), (one(observed_at="2026-13-01T00:00:00Z"), "observed_at"),
    (one(provider=3), "must be a string"),
])
def test_bad_rates_file_is_one_warning(tmp_path, text, fragment):
    (tmp_path / ".mdq-reader").mkdir()
    (tmp_path / RATES_FILE).write_text(text)
    r = load_rates(tmp_path)
    assert r.observations == ()
    assert r.problem.code == "MDQ_READER_BAD_RATES" and r.problem.path == RATES_FILE
    assert fragment in r.problem.message


def test_rates_symlink_out_of_root_is_refused(tmp_path):
    outside = tmp_path / "outside.json"
    outside.write_text(json.dumps({"observations": OBS}))
    root = tmp_path / "root"
    (root / ".mdq-reader").mkdir(parents=True)
    (root / RATES_FILE).symlink_to(outside)
    assert load_rates(root).problem.message == "the rates file leads outside the project folder"


@pytest.mark.parametrize("requested,ok", [
    ("2026-12-05T00:00:00Z", True), ("2026-12-05T00:00:00.123456789+02:00", True), ("2026-12-05", False),
    ("2026-12-05T00:00Z", False), ("2026-02-30T00:00:00Z", False), ("now", False),
])
def test_requested_valuation(requested, ok):
    from mdq_reader.host.rates import Rates
    v, problem = choose_valuation(Rates(tuple(OBS)), requested)
    if ok:
        assert (v.value, v.is_default, problem) == (requested, False, None)
    else:
        assert v.value == "2026-12-08T00:00:00Z" and v.is_default
        assert problem.code == "MDQ_READER_BAD_VALUATION"


# --- API ---------------------------------------------------------------------------------------------------


def test_api_answer_carries_the_data_without_floats():
    c = client_for(SAMPLES / "01-trip-budget", "trip.mdq")
    a = render(c)
    assert a["unit_catalogue"] == "0.1.0-draft" and a["show_calc"] is False
    assert a["valuation"] == {"value": None, "default": True, "choices": [], "observations": 0}
    assert a["inputs"] == []
    results = {r["name"]: r for b in a["data"]["calc"] for r in b["results"]}
    assert results["per_person"] == {"name": "per_person", "line": 28, "column": 1, "type": "money", "value": "660",
                                     "unit": None, "unit_name": None, "currency": "EUR", "display": "660 EUR",
                                     "observations": []}
    assert c.get("/api/health").json()["unit_catalogue"] == "0.1.0-draft"


@pytest.mark.parametrize("sample,entry", [
    ("01-trip-budget", "trip.mdq"), ("02-team-handbook", "handbook/handbook.mdq"), ("03-field-notes", "notes.mdq"),
    ("04-portfolio", "portfolio.mdq"), ("06-wiki", "index.mdq"), ("07-rich", "index.mdq"), ("08-calc", "solar.mdq"),
])
def test_no_sample_puts_a_float_on_the_wire(sample, entry):
    c = client_for(SAMPLES / sample, entry)
    render(c)
    render(c, show_calc=True, inputs={})


def test_conversion_uses_the_rates_file_and_reports_provenance(tmp_path):
    (tmp_path / "d.md").write_text(f"{FENCE}calc\nusd = 100 EUR to USD\n{FENCE}\nv {{{{calc.usd}}}}\n")
    c = client_for(tmp_path, "d.md")
    a = render(c)
    assert a["diagnostics"][0]["code"] == "MDQ_SOURCE_UNRESOLVED" and "valuation time" in a["diagnostics"][0]["hint"]
    write_rates(tmp_path, OBS)
    a = render(c)  # default: the latest observation
    assert a["valuation"]["value"] == "2026-12-08T00:00:00Z" and a["valuation"]["default"] is True
    (r,) = a["data"]["calc"][0]["results"]
    assert (r["value"], r["currency"]) == ("120", "USD")
    assert r["observations"] == [{"id": "b", "from_currency": "EUR", "to_currency": "USD", "rate": "1.2",
                                  "observed_at": "2026-12-08T00:00:00Z", "provider": "ECB", "market": "spot"}]
    a = render(c, valuation="2026-12-05T12:00:00Z")
    assert a["valuation"]["default"] is False and "v 110 USD" in a["html"]
    a = render(c, valuation="2026-11-30T00:00:00Z")
    assert a["diagnostics"][0]["code"] == "MDQ_SOURCE_UNRESOLVED"


def test_bad_rates_file_warns_and_good_documents_still_render(tmp_path):
    (tmp_path / "d.md").write_text("# fine\n")
    (tmp_path / ".mdq-reader").mkdir()
    (tmp_path / RATES_FILE).write_text("{")
    a = render(client_for(tmp_path, "d.md"))
    assert "<h1" in a["html"]
    assert [(d["code"], d["severity"]) for d in a["diagnostics"]] == [("MDQ_READER_BAD_RATES", "warning")]


def test_rate_mdq_refuses_is_explained(tmp_path):
    (tmp_path / "d.md").write_text("# fine\n")
    write_rates(tmp_path, [{**OBS[0], "rate": "-1"}])
    (d,) = render(client_for(tmp_path, "d.md"))["diagnostics"]
    assert d["code"] == "MDQ_SOURCE_INVALID" and "rates.json" in d["hint"]


def test_inputs_through_the_api(doc):
    c = client_for(doc, "d.mdq")
    a = render(c)
    assert [i["name"] for i in a["inputs"]] == ["who", "n", "ok"] and a["data"] is None
    a = render(c, inputs={"who": "Ada", "n": "2.5", "ok": "false"})
    assert "Ada 7.5 false" in a["html"]
    assert {r["name"]: r["text"] for r in a["data"]["variables"]} == {"who": "Ada", "n": "2.5", "ok": "false"}


@pytest.mark.parametrize("body", [{"inputs": {"n": 2.5}}, {"inputs": {"n": 2}}, {"inputs": ["n"]},
                                  {"inputs": {"n": None}}, {"valuation": 5}, {"show_calc": "yes"},
                                  {"valuation": "x" * 65}])
def test_api_refuses_non_text_inputs(doc, body):
    assert client_for(doc, "d.mdq").post("/api/render", json=body).status_code == 422


def test_show_calc_through_the_api():
    c = client_for(SAMPLES / "01-trip-budget", "trip.mdq")
    a = render(c, show_calc=True)
    assert a["show_calc"] is True and "hotel = hotel_rate * nights * travellers" in a["html"]
    assert "hotel = hotel_rate" not in render(c)["html"]
