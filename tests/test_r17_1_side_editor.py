"""R17.1 Side editor. Code, maths and diagram blocks open in a panel beside the page instead of a text box: their
source on the left, a live preview on the right (the page's own KaTeX and Mermaid), errors under it. Done writes the
block back as ONE change (one undo step); Esc and Cancel write nothing. A new code-like block from the insert menu
is added to the file only when the side editor is done. A code fence grows longer than any fence-like line inside it;
a formula refuses what would end it early (a blank line, `$$`)."""
from __future__ import annotations

import re

import pytest

from mdq_reader.host.mdq_adapter import outline

DOC = """# Notes

```python
print("hi")
```

$$
a^2 + b^2
$$

```mermaid
flowchart LR
  A --> B
```

End.
"""


@pytest.fixture
def project(tmp_path):
    (tmp_path / "index.md").write_text(DOC)
    return tmp_path


def network(w):
    """Requests that left the page's own server (blob: pictures are made in the page)."""
    return [u for u in w.foreign if not u.startswith("blob:http://127.0.0.1:")]


def side(p, name, *args):
    return p.evaluate("([n, a]) => import('/static/side.js').then((m) => m[n](...a))", [name, list(args)])


@pytest.mark.browser
def test_what_opens_in_the_side_editor(serve, open_page, project):
    p = open_page(serve(project, "index.md")).page
    assert side(p, "sideKind", ["```python", 'print("hi")', "```"]) == \
        {"kind": "code", "lang": "python", "info": "python", "body": 'print("hi")'}
    assert side(p, "sideKind", ["~~~~", "x", "~~~~"])["body"] == "x"
    assert side(p, "sideKind", ["```", "unclosed"])["body"] == "unclosed"  # an unclosed fence runs to the end
    assert side(p, "sideKind", ["```mermaid", "flowchart LR", "```"])["kind"] == "diagram"
    assert side(p, "sideKind", ["$$", "x^2", "$$"]) == {"kind": "maths", "lang": "", "info": "", "body": "x^2"}
    assert side(p, "sideKind", ["$$x^2$$"])["body"] == "x^2"
    assert side(p, "sideKind", ["Some text"]) is None
    assert side(p, "sideKind", ["$$ not closed"]) is None


@pytest.mark.browser
def test_how_blocks_are_written_back(serve, open_page, project):
    p = open_page(serve(project, "index.md")).page
    code = {"kind": "code", "info": "js"}
    assert side(p, "sideLines", code, "a\nb\n") == {"lines": ["```js", "a", "b", "```"]}
    # a line of backticks inside the body: the fence grows past it
    assert side(p, "sideLines", code, "```\ninner\n```") == {"lines": ["````js", "```", "inner", "```", "````"]}
    assert side(p, "sideLines", code, "") == {"lines": ["```js", "```"]}
    maths = {"kind": "maths"}
    assert side(p, "sideLines", maths, "x^2") == {"lines": ["$$", "x^2", "$$"]}
    assert "blank line" in side(p, "sideLines", maths, "a\n\nb")["error"]
    assert "$$" in side(p, "sideLines", maths, "a $$ b")["error"]
    assert "empty" in side(p, "sideLines", maths, "  ")["error"]
    for body in ["x", "```\nx\n```", "````\n```\n````"]:  # what is written outlines as one code block
        lines = side(p, "sideLines", code, body)["lines"]
        found, problem = outline("\n".join(lines) + "\n")
        assert problem is None and [b.kind for b in found] == ["code_fence"]


def unlock(p):
    from playwright.sync_api import expect
    expect(p.locator("#mdqr-document h1")).to_have_text("Notes")
    p.locator("#mdqr-lock").click()
    expect(p.locator("#mdqr-blocks [data-mdq-block]").first).to_be_visible()
    return p.locator("#mdqr-blocks")


def save(p, project, version=1):
    from playwright.sync_api import expect
    p.keyboard.press("ControlOrMeta+s")
    expect(p.locator("#mdqr-status")).to_have_text(f"Saved as Version {version}")
    return (project / "index.md").read_text()


@pytest.mark.browser
def test_edit_code_done_is_one_undo_step(serve, open_page, project):
    from playwright.sync_api import expect
    w = open_page(serve(project, "index.md"))
    p = w.page
    surface = unlock(p)
    surface.locator(".kind-code_fence").first.dblclick()
    panel = p.get_by_role("dialog", name="Side editor")
    expect(panel).to_be_visible()
    source = panel.get_by_role("textbox", name="Source")
    expect(source).to_have_value('print("hi")')
    expect(panel.get_by_role("textbox", name="Language of the code")).to_have_value("python")
    expect(panel.locator(".side-preview code")).to_have_text('print("hi")')
    source.fill('print("hello")\nprint("```")')
    expect(panel.locator(".side-preview code")).to_contain_text("hello")
    expect(p.locator("#mdqr-unsaved")).to_be_hidden()  # nothing written while typing
    source.press("ControlOrMeta+Enter")
    expect(panel).to_be_hidden()
    expect(surface.locator(".kind-code_fence").first).to_contain_text("hello")
    text = save(p, project)
    assert '```python\nprint("hello")\nprint("```")\n```' in text
    # one undo step brings the old block back
    surface.focus()
    p.keyboard.press("ControlOrMeta+z")
    expect(surface.locator(".kind-code_fence").first).not_to_contain_text("hello")
    assert save(p, project, 2) == DOC
    assert w.errors == [] and network(w) == []


@pytest.mark.browser
def test_escape_and_cancel_write_nothing(serve, open_page, project):
    from playwright.sync_api import expect
    w = open_page(serve(project, "index.md"))
    p = w.page
    surface = unlock(p)
    panel = p.get_by_role("dialog", name="Side editor")
    surface.locator(".kind-code_fence").first.dblclick()
    panel.get_by_role("textbox", name="Source").fill("changed")
    panel.get_by_role("textbox", name="Source").press("Escape")
    expect(panel).to_be_hidden()
    surface.locator(".kind-code_fence").first.click()
    p.keyboard.press("Enter")  # Enter on a selected code block opens the side editor too
    expect(panel).to_be_visible()
    panel.get_by_role("textbox", name="Source").fill("changed again")
    panel.get_by_role("button", name="Cancel").click()
    expect(panel).to_be_hidden()
    expect(p.locator("#mdqr-unsaved")).to_be_hidden()
    expect(surface.locator(".kind-code_fence").first).to_contain_text('print("hi")')
    assert w.errors == []


@pytest.mark.browser
def test_maths_and_diagram_previews(serve, open_page, project):
    from playwright.sync_api import expect
    w = open_page(serve(project, "index.md"))
    p = w.page
    surface = unlock(p)
    panel = p.get_by_role("dialog", name="Side editor")
    preview = panel.locator(".side-preview")
    surface.locator(".kind-paragraph", has=p.locator(".mdq-math-display")).dblclick()
    expect(panel).to_have_attribute("data-kind", "maths")
    expect(panel.get_by_role("textbox", name="Source")).to_have_value("a^2 + b^2")
    expect(preview.locator(".katex")).to_be_visible()
    expect(panel).to_have_attribute("data-preview", "done")
    panel.get_by_role("textbox", name="Source").press("Escape")
    surface.locator(".kind-code_fence", has=p.locator("img.mdq-diagram")).dblclick()
    expect(panel).to_have_attribute("data-kind", "diagram")
    expect(preview.locator("img.mdq-diagram")).to_be_visible()
    expect(preview.locator("img.mdq-diagram")).to_have_attribute("src", re.compile(r"^blob:"))
    assert w.errors == [] and network(w) == []


@pytest.mark.browser
def test_a_new_code_block_is_added_on_done_only(serve, open_page, project):
    from playwright.sync_api import expect
    w = open_page(serve(project, "index.md"))
    p = w.page
    surface = unlock(p)
    panel = p.get_by_role("dialog", name="Side editor")
    end = surface.locator(".kind-paragraph", has_text="End.")
    end.hover()
    end.get_by_role("button", name="Insert a block below").click()
    surface.get_by_role("option", name="Code").click()
    expect(panel).to_be_visible()
    expect(p.locator("#mdqr-unsaved")).to_be_hidden()  # nothing added yet
    panel.get_by_role("textbox", name="Source").press("Escape")
    expect(p.locator("#mdqr-unsaved")).to_be_hidden()
    # again, from "/" typed in a new text block
    end.hover()
    end.get_by_role("button", name="Insert a block below").click()
    surface.get_by_role("option", name="Text").click()
    surface.locator("textarea.block-input").type("/code")
    surface.get_by_role("option", name="Code").click()
    expect(panel).to_be_visible()
    panel.get_by_role("textbox", name="Language of the code").fill("sh")
    panel.get_by_role("textbox", name="Source").fill("ls -l")
    panel.get_by_role("button", name="Done").click()
    expect(panel).to_be_hidden()
    assert save(p, project).endswith("End.\n\n```sh\nls -l\n```\n")
    assert w.errors == []
