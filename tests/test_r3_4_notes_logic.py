"""R3.4: footnotes, citations, conditions and loops. mdq evaluates all of them (citations become text plus a
"References" list; `:::if`/`:::for` are replaced by their result); the reader renders what it gets, in both modes."""
import pytest

import r3_fixtures
from mdq_reader.host.mdq_adapter import compile_file
from mdq_reader.render.html import element_ids, render


@pytest.mark.parametrize("fixture", r3_fixtures.load("r3_4"), ids=lambda f: f.file)
def test_shared_fixtures(fixture):
    r3_fixtures.check(fixture)


def compiled(tmp_path, text, rich=True):
    (tmp_path / "d.mdq").write_text('---\nmdq: "0.1"\n' + text, encoding="utf-8")
    return compile_file(tmp_path, "d.mdq", rich=rich)


@pytest.mark.parametrize("rich", [True, False])
def test_excluded_branch_is_never_read(tmp_path, rich):
    out = compiled(tmp_path, 'variables:\n  x: "no"\n---\n:::if {var="x" equals="yes"}\n![[missing.md]]\n:::\nok\n',
                   rich)
    assert out.ok and out.markdown.strip() == "ok"


def test_loop_inside_details_and_condition_inside_callout(tmp_path):
    out = compiled(tmp_path, 'variables:\n  on: "y"\n  xs: [a, b]\n---\n'
                   ':::details {title="List"}\n::::for {each="xs" as="x"}\n- {{x}}\n::::\n:::\n\n'
                   '> [!NOTE]\n> before\n\n:::if {var="on" equals="y"}\n> [!TIP]\n> conditional tip\n:::\n')
    html = render(out.markdown, rich=True)
    assert "<summary>List</summary>\n<ul>\n<li>a</li>\n<li>b</li>\n</ul>\n</details>" in html
    assert '<div class="mdq-callout mdq-callout-tip">' in html and "conditional tip" in html


def test_missing_citation_is_a_compile_error(tmp_path):
    (tmp_path / "refs.json").write_text("[]", encoding="utf-8")
    out = compiled(tmp_path, "bibliography: refs.json\n---\nSee [@nobody].\n")
    assert not out.ok


def test_footnote_targets_are_anchors_for_the_link_check(tmp_path):
    out = compiled(tmp_path, "---\nA[^n].\n\n[^n]: note\n")
    ids = element_ids(render(out.markdown, rich=True))
    assert {"fn1", "fnref1"} <= ids
