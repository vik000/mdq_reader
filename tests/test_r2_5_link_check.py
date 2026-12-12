"""R2.5: links and images that go nowhere become warnings, in the API and in `mdq-reader check`."""
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from mdq_reader import check as check_module
from mdq_reader.api.app import create_app
from mdq_reader.api.security import TOKEN_HEADER, Guard
from mdq_reader.check import BROKEN_IMAGE, BROKEN_LINK, Checker, check_project
from mdq_reader.cli import main
from mdq_reader.render.html import element_ids, references, render

SAMPLES = Path(__file__).parents[1] / "samples"
PORT = 8765
TOKEN = "test-token-0123456789"


def client_for(root: Path) -> TestClient:
    return TestClient(create_app(root, None, Guard(PORT, TOKEN)), base_url=f"http://127.0.0.1:{PORT}",
                      headers={TOKEN_HEADER: TOKEN})


def project(tmp_path: Path, files: dict[str, str]) -> Path:
    for name, text in files.items():
        p = tmp_path / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
    return tmp_path


def messages(root: Path, document: str) -> list[str]:
    text = (root / document).read_text(encoding="utf-8")
    return [f"{d.code} {d.message}" for d in Checker(root).check(document, text)]


# --- building blocks ------------------------------------------------------------------------------------------


def test_references_finds_markdown_and_raw_html_links_and_images():
    md = '[a](x.md#y) ![i](p.png) <a href="z.md">z</a>\n\n<div><img src="q.svg"></div>\n\n<https://e.com>\n'
    assert references(md) == [("a", "x.md#y"), ("img", "p.png"), ("a", "z.md"), ("img", "q.svg"),
                              ("a", "https://e.com")]


def test_element_ids():
    assert element_ids(render('# A\n\n<a id="b"></a>x[^1]\n\n[^1]: n\n')) >= {"a", "b"}


# --- what is reported -----------------------------------------------------------------------------------------


def test_broken_links_sample():
    assert messages(SAMPLES / "05-problems", "broken-links.md") == [
        f'{BROKEN_LINK} link "not-there.md": not-there.md does not exist',
        f'{BROKEN_LINK} link "hostile.md#no-such-heading": no heading or anchor "no-such-heading" in hostile.md',
        f'{BROKEN_LINK} link "#nowhere": no heading or anchor "nowhere" in this document',
        f'{BROKEN_LINK} link "../../README.md": it leads outside the project folder',
        f'{BROKEN_IMAGE} image "images/missing.png": images/missing.png does not exist',
    ]


def test_working_links_are_quiet(tmp_path):
    root = project(tmp_path, {
        "index.md": "# Home\n\n[a](guides/a.md#café) [b](guides/) [c](#home) [d](data.yaml) [e](https://x.org)"
                    " [f](mailto:a@b.c) [g](/guides/a.md) ![p](img/p.png)\n",
        "guides/a.md": "# A\n\n## Café\n",
        "guides/README.md": "# Guides\n",
        "data.yaml": "a: 1\n",
        "img/p.png": "png",
    })
    assert messages(root, "index.md") == []


def test_percent_encoded_anchor_matches_a_unicode_heading(tmp_path):
    root = project(tmp_path, {"a.md": "## Café\n\n[x](#caf%C3%A9) [y](b.md#caf%C3%A9)\n", "b.md": "## Café\n"})
    assert messages(root, "a.md") == []


def test_folder_without_index_and_missing_data_file(tmp_path):
    root = project(tmp_path, {"a.md": "[x](empty/) [y](data.csv)\n", "empty/notes.txt": "x"})
    assert messages(root, "a.md") == [
        f'{BROKEN_LINK} link "empty/": that folder has no index document',
        f'{BROKEN_LINK} link "data.csv": data.csv does not exist',
    ]


def test_anchor_in_a_target_that_does_not_compile_is_not_judged(tmp_path):
    # Opening the target shows its own problem; a guess about its anchors would only add noise.
    root = project(tmp_path, {"a.md": "[x](b.md#h)\n", "b.md": "# H\n\n{{nope}}\n"})
    assert messages(root, "a.md") == []


def test_each_broken_link_is_reported_once(tmp_path):
    root = project(tmp_path, {"a.md": "[x](gone.md) and [again](gone.md)\n"})
    assert len(messages(root, "a.md")) == 1


def test_images_that_are_not_shown(tmp_path):
    root = project(tmp_path, {"a.md": "![r](https://t.example/p.gif) ![d](data:image/png;base64,AA) ![t](notes.txt)"
                                      " ![o](../x.png)\n", "notes.txt": "x"})
    assert [m.split(":")[0] for m in messages(root, "a.md")] == [
        f'{BROKEN_IMAGE} image "https', f'{BROKEN_IMAGE} image "data', f'{BROKEN_IMAGE} image "notes.txt"',
        f'{BROKEN_IMAGE} image "../x.png"',
    ]


def test_links_in_an_imported_section_are_checked_from_the_importing_document(tmp_path):
    # mdq rebases the imported section's links to the entry's folder; the check follows them from there.
    root = project(tmp_path, {
        "index.md": "# Home\n\n![[ref/api.md#Endpoints]]\n",
        "ref/api.md": "# API\n\n## Endpoints\n\n[deploy](../guides/deploy.md#rolling-back) [gone](../gone.md)\n",
        "guides/deploy.md": "# Deploy\n\n## Rolling back\n",
    })
    from mdq_reader.host.mdq_adapter import compile_file

    out = compile_file(root, "index.md")
    assert [d.message for d in Checker(root).check("index.md", out.markdown)] == [
        'link "gone.md": gone.md does not exist']


def test_warnings_carry_the_document_path_and_severity(tmp_path):
    root = project(tmp_path, {"sub/a.md": "[x](gone.md)\n"})
    (d,) = Checker(root).check("sub/a.md", "[x](gone.md)\n")
    assert (d.path, d.severity, d.line) == ("sub/a.md", "warning", None)


# --- the project crawl ----------------------------------------------------------------------------------------


def test_check_project_follows_links_from_the_index(tmp_path):
    root = project(tmp_path, {
        "index.md": "[a](a.md) [b](sub/)\n",
        "a.md": "[home](index.md) [x](gone.md)\n",
        "sub/index.md": "[up](../a.md#nope)\n",
        "orphan.md": "[x](gone.md)\n",  # not reachable: not checked
    })
    results = check_project(root)
    assert list(results) == ["index.md", "a.md", "sub/index.md"]
    assert [d.message for d in results["a.md"]] == ['link "gone.md": gone.md does not exist']
    assert [d.message for d in results["sub/index.md"]] == ['link "../a.md#nope": no heading or anchor "nope" in a.md']


def test_check_project_without_an_index_checks_every_document(tmp_path):
    root = project(tmp_path, {"b.md": "ok\n", "a.md": "[x](gone.md)\n"})
    results = check_project(root)
    assert sorted(results) == ["a.md", "b.md"]


def test_check_project_reports_compile_errors(tmp_path):
    root = project(tmp_path, {"index.md": "[a](a.md)\n", "a.md": "{{nope}}\n"})
    assert [d.code for d in check_project(root)["a.md"]] == ["MDQ_UNDEFINED_VARIABLE"]


def test_check_project_stops_at_the_budget(tmp_path, monkeypatch):
    monkeypatch.setattr(check_module, "MAX_DOCUMENTS", 2)
    root = project(tmp_path, {"index.md": "[a](a.md)\n", "a.md": "[b](b.md)\n", "b.md": "x\n"})
    assert list(check_project(root)) == ["index.md", "a.md"]


@pytest.mark.parametrize(("root", "entry"), [
    ("01-trip-budget", "trip.mdq"), ("02-team-handbook", "handbook/handbook.mdq"), ("03-field-notes", "notes.mdq"),
    ("06-wiki", None),
])
def test_samples_have_no_broken_links(root, entry):
    results = check_project(SAMPLES / root, entry)
    assert results and all(diagnostics == () for diagnostics in results.values()), results


# --- API and dev tool -----------------------------------------------------------------------------------------


def test_api_render_adds_warnings_after_errors():
    body = client_for(SAMPLES / "05-problems").post("/api/render", json={"path": "broken-links.md"}).json()
    assert body["html"]
    assert [d["code"] for d in body["diagnostics"]] == [BROKEN_LINK] * 4 + [BROKEN_IMAGE]
    assert {d["severity"] for d in body["diagnostics"]} == {"warning"}


def test_api_render_of_a_clean_document_has_no_warnings():
    body = client_for(SAMPLES / "06-wiki").post("/api/render", json={"path": "index.mdq"}).json()
    assert body["diagnostics"] == []


def test_cli_check(capsys):
    assert main(["check", str(SAMPLES / "06-wiki")]) == 0
    assert "5 documents checked" in capsys.readouterr().err
    assert main(["check", str(SAMPLES / "05-problems" / "broken-links.md")]) == 1
    out = capsys.readouterr().out
    assert "warning: broken-links.md: MDQ_READER_BROKEN_LINK: link \"not-there.md\"" in out
