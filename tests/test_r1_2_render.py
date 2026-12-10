"""R1.2: render() turns Markdown into safe HTML; `mdq-reader render` writes a standalone page."""
import re
from pathlib import Path

import pytest

from mdq_reader.cli import main
from mdq_reader.host.diagnostics import Diagnostic
from mdq_reader.render.html import render
from mdq_reader.render.page import format_diagnostic, page

SAMPLES = Path(__file__).parents[1] / "samples"
PROBLEMS = SAMPLES / "05-problems"

# --- render(): what must survive -------------------------------------------------------------------------


def test_gfm_table_with_alignment():
    html = render("| a | b |\n|:--|--:|\n| 1 | 2 |\n")
    assert "<table>" in html and "<th" in html
    assert 'style="text-align:right"' in html


def test_task_list_becomes_disabled_checkboxes():
    html = render("- [ ] open\n- [x] done\n")
    assert html.count('type="checkbox"') == 2
    assert html.count('disabled="disabled"') == 2
    assert "checked" in html
    assert 'class="contains-task-list"' in html


def test_strikethrough_and_autolink():
    html = render("~~old~~ see https://example.com\n")
    assert "<s>old</s>" in html
    assert 'href="https://example.com"' in html


def test_heading_ids_match_mdq_toc_links():
    html = render("- [First week](#first-week)\n\n## First week\n")
    assert '<h2 id="first-week">' in html and 'href="#first-week"' in html


def test_block_anchor_from_mdq_survives():
    assert '<a id="golden-rule"' in render('> <a id="golden-rule"></a>Never on a Friday.\n')


def test_footnotes():
    html = render("Text.[^1]\n\n[^1]: The note.\n")
    assert 'class="footnotes"' in html and 'href="#fn1"' in html and 'id="fn1"' in html


def test_relative_image_kept():
    assert '<img src="chapters/images/team.svg" alt="Team">' in render("![Team](chapters/images/team.svg)\n")


def test_code_is_escaped_not_executed():
    html = render("```html\n<script>alert(1)</script>\n```\n")
    assert "&lt;script&gt;" in html and "<script>" not in html


def test_type_check():
    with pytest.raises(TypeError):
        render(b"# bytes")


# --- render(): what must not -----------------------------------------------------------------------------

HOSTILE = [
    "<script>alert(1)</script>",
    '<img src="x" onerror="alert(1)">',
    '<a href="javascript:alert(1)">x</a>',
    "[x](javascript:alert(1))",
    '<a href="JaVaScRiPt:alert(1)">x</a>',
    '<a href="data:text/html,<script>alert(1)</script>">x</a>',
    '<iframe src="https://example.com"></iframe>',
    '<form action="https://example.com"><input type="password" name="p"></form>',
    '<svg onload="alert(1)"><circle r="1"/></svg>',
    "<style>body{display:none}</style>",
    '<p style="position:fixed;top:0">x</p>',
    '<object data="x.swf"></object><embed src="x.swf">',
    '<div onclick="alert(1)">x</div>',
    '<meta http-equiv="refresh" content="0;url=https://example.com">',
    '<base href="https://example.com/">',
    '<link rel="stylesheet" href="https://example.com/x.css">',
    '<img src="https://tracker.example.com/p.gif">',
    '<img src="//tracker.example.com/p.gif">',
    "<details open ontoggle=alert(1)>x</details>",
    '<math><mi xlink:href="javascript:alert(1)">x</mi></math>',
]

FORBIDDEN = re.compile(
    r"<(script|iframe|form|svg|style|object|embed|meta|base|link|math)\b|\son\w+\s*=|=\"\s*javascript:|position:|"
    r"(src|href)=\"(https?:)?//tracker",
    re.IGNORECASE,
)


@pytest.mark.security
@pytest.mark.parametrize("attack", HOSTILE)
def test_hostile_html_is_neutralised(attack):
    html = render(f"before\n\n{attack}\n\nafter\n")
    assert not FORBIDDEN.search(html), html
    assert "after" in html  # the rest of the document still renders


@pytest.mark.security
def test_only_checkbox_inputs_survive():
    html = render('<input type="password" name="p" value="secret">\n')
    assert 'type="password"' not in html and "secret" not in html


@pytest.mark.security
def test_hostile_sample_file_is_neutralised(tmp_path):
    out = tmp_path / "hostile.html"
    assert main(["render", str(PROBLEMS / "hostile.md"), "-o", str(out)]) == 0
    body = out.read_text().split("<main>", 1)[1]
    assert not FORBIDDEN.search(body)
    assert "nothing above ran" in body


# --- page() ----------------------------------------------------------------------------------------------


def test_page_has_csp_and_no_scripts():
    html = page("t", "<p>x</p>")
    assert "Content-Security-Policy" in html and "default-src 'none'" in html
    assert "<script" not in html


@pytest.mark.security
def test_page_escapes_title_and_diagnostics():
    d = Diagnostic("MDQ_X", "<script>alert(1)</script>", "<b>.md", 1, 2)
    html = page("<script>t</script>", "", [d])
    assert "<script>" not in html and "&lt;script&gt;" in html


def test_format_diagnostic():
    assert format_diagnostic(Diagnostic("MDQ_A", "m", "a.md", 3, 7)) == "a.md:3:7: MDQ_A: m"
    assert format_diagnostic(Diagnostic("MDQ_A", "m", "a.md")) == "a.md: MDQ_A: m"
    assert format_diagnostic(Diagnostic("MDQ_A", "m")) == "MDQ_A: m"


# --- mdq-reader render -----------------------------------------------------------------------------------


def test_render_sample_to_file(tmp_path):
    out = tmp_path / "trip.html"
    assert main(["render", str(SAMPLES / "01-trip-budget" / "trip.mdq"), "-o", str(out)]) == 0
    html = out.read_text()
    assert "<h1 id=\"lisbon-team-trip\">Lisbon team trip</h1>" in html
    assert "3960 EUR" in html and 'type="checkbox"' in html
    assert 'class="problems"' not in html


def test_render_with_root_and_base_href(tmp_path):
    root = SAMPLES / "02-team-handbook"
    out = tmp_path / "h.html"
    assert main(["render", str(root / "handbook" / "handbook.mdq"), "--root", str(root), "-o", str(out)]) == 0
    html = out.read_text()
    assert f'<base href="{root.resolve().as_uri()}/">' in html
    assert 'src="chapters/images/team.svg"' in html


def test_render_to_stdout(capsys):
    assert main(["render", str(SAMPLES / "03-field-notes" / "notes.mdq")]) == 0
    assert "(Hopper 1952)" in capsys.readouterr().out


@pytest.mark.parametrize(
    ("name", "code", "where"),
    [
        ("undefined-variable.mdq", "MDQ_UNDEFINED_VARIABLE", "undefined-variable.mdq:3:7"),
        ("bad-calc.mdq", "MDQ_CALC_ERROR", "bad-calc.mdq:6:15"),
        ("missing-import.mdq", "MDQ_MISSING_IMPORT", "missing-import.mdq:3:1"),
        ("escape.mdq", "MDQ_SECURITY_DENIED", "escape.mdq:3:1"),
        ("latin1.md", "MDQ_INVALID_SYNTAX", "latin1.md:3:4"),
    ],
)
def test_problem_samples_show_a_diagnostic(tmp_path, capsys, name, code, where):
    out = tmp_path / "p.html"
    assert main(["render", str(PROBLEMS / name), "-o", str(out)]) == 1
    assert f"{where}: {code}:" in capsys.readouterr().err
    html = out.read_text()
    assert 'class="problems"' in html and code in html


def test_sources_sample_is_unresolved_in_r1(tmp_path, capsys):
    assert main(["render", str(SAMPLES / "04-portfolio" / "portfolio.mdq"), "-o", str(tmp_path / "p.html")]) == 1
    assert "MDQ_SOURCE_UNRESOLVED" in capsys.readouterr().err


def test_file_outside_root_is_a_usage_error(capsys):
    assert main(["render", str(SAMPLES / "01-trip-budget" / "trip.mdq"), "--root", str(PROBLEMS)]) == 2
    assert "not inside --root" in capsys.readouterr().err


def test_missing_root_is_a_usage_error(tmp_path):
    assert main(["render", str(tmp_path / "a.md"), "--root", str(tmp_path / "nope")]) == 2


def test_open_writes_a_temp_file_and_opens_it(monkeypatch, capsys):
    opened = []
    monkeypatch.setattr("webbrowser.open", opened.append)
    assert main(["render", str(SAMPLES / "01-trip-budget" / "trip.mdq"), "--open"]) == 0
    assert len(opened) == 1 and opened[0].startswith("file://") and opened[0].endswith(".html")
    Path(opened[0].removeprefix("file://")).unlink()
