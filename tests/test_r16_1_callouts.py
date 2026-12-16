"""R16.1 Callouts. A callout (`> [!NOTE]` and its quote lines) is one block on the surface, even when it holds
several paragraphs or a list. Its bar picks the type (Note, Tip, Important, Warning, Caution), or turns it into a
quote or a toggle; the body stays byte for byte. `/callout` inserts one (R15.4), and its text is typed in place."""
from __future__ import annotations

import pytest

from mdq_reader.host.mdq_adapter import outline
from r5_helpers import client as make_client

DOC = """# Notes

> [!IMPORTANT]
> Callouts can hold lists:
>
> - one
> - two

> Just a quote.

```
> [!NOTE]
> in code
```

:::columns
::::column
> [!TIP]
> In a column.
::::
::::column
Right.
::::
:::
"""


@pytest.fixture
def project(tmp_path):
    (tmp_path / "index.md").write_text(DOC)
    return tmp_path


def blocks(project, text):
    r = make_client(project, "index.md").post("/api/blocks", json={"path": "index.md", "text": text})
    assert r.status_code == 200, r.text
    return r.json()["blocks"]


def test_a_callout_is_one_block(project):
    found = blocks(project, DOC)
    callouts = [b for b in found if b["kind"] == "callout"]
    assert [(b["name"], b["start_line"], b["end_line"]) for b in callouts] == [("IMPORTANT", 3, 7), ("TIP", 18, 19)]
    assert 'class="mdq-callout mdq-callout-important"' in callouts[0]["html"]
    assert "<li>two</li>" in callouts[0]["html"]  # the whole callout, rendered at once
    assert not any(3 < b["start_line"] <= 7 for b in found)  # its paragraphs are not blocks of their own
    assert callouts[1]["parent"] is not None  # still inside its column
    quote = next(b for b in found if b["start_line"] == 9)
    assert quote["kind"] == "paragraph"  # a quote without a marker stays as it was
    assert next(b for b in found if b["start_line"] == 11)["kind"] == "code_fence"  # a marker in code is code


def test_lower_case_marker_and_lazy_line(project):
    found = blocks(project, "> [!warning]\n> Careful\nlazy line\n\nAfter.\n")
    assert [(b["kind"], b["name"], b["start_line"], b["end_line"]) for b in found] == [
        ("callout", "WARNING", 1, 3), ("paragraph", None, 5, 5)]


CALLOUT = ["> [!NOTE]", "> First line,", "> second line.", ">", "> - one", ">   - nested"]


def layout(p, name, *args):
    return p.evaluate("([n, a]) => import('/static/layout.js').then((m) => m[n](...a))", [name, list(args)])


@pytest.mark.browser
def test_every_type_round_trips(serve, open_page, project):
    p = open_page(serve(project, "index.md")).page
    for kind in ("TIP", "IMPORTANT", "WARNING", "CAUTION", "NOTE"):
        changed = layout(p, "setCalloutType", CALLOUT, kind)
        assert changed[0] == f"> [!{kind}]" and changed[1:] == CALLOUT[1:]
        assert layout(p, "setCalloutType", changed, "NOTE") == CALLOUT
        assert layout(p, "calloutTypeOf", changed) == kind
    assert layout(p, "setCalloutType", ["> plain"], "TIP") == {"error": "This is not a callout"}


@pytest.mark.browser
def test_turning_into_a_quote_or_a_toggle_keeps_the_body(serve, open_page, project):
    p = open_page(serve(project, "index.md")).page
    assert layout(p, "calloutToQuote", CALLOUT) == CALLOUT[1:]
    toggle = layout(p, "calloutToToggle", CALLOUT, 3)
    assert toggle == [':::details {title="Note"}', "First line,", "second line.", "", "- one", "  - nested", ":::"]
    found, problem = outline("\n".join(toggle) + "\n")
    assert problem is None and found[0].name == "details" and dict(found[0].attrs) == {"title": "Note"}
    deeper = layout(p, "calloutToToggle", CALLOUT, 5)
    assert deeper[0].startswith(":::::details") and deeper[-1] == ":::::"
    refused = layout(p, "calloutToToggle", ["> [!TIP]", "> :::details", "> x", "> :::"], 3)
    assert "error" in refused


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
def test_the_callout_bar(serve, open_page, project):
    from playwright.sync_api import expect
    w = open_page(serve(project, "index.md"))
    p = w.page
    surface = unlock(p)
    callout = surface.locator(".kind-callout").first
    callout.click()
    bar = callout.get_by_role("toolbar", name="Callout")
    expect(bar.get_by_role("button", name="Important callout")).to_have_attribute("aria-pressed", "true")
    bar.get_by_role("button", name="Warning callout").click()
    expect(surface.locator(".kind-callout .mdq-callout-warning")).to_be_visible()
    text = save(p, project)
    assert text == DOC.replace("[!IMPORTANT]", "[!WARNING]")
    p.keyboard.press("ControlOrMeta+z")
    expect(surface.locator(".kind-callout .mdq-callout-important")).to_be_visible()
    # the callout in a column becomes a toggle with a longer fence than its column's
    tip = surface.locator(".kind-callout", has_text="In a column")
    tip.click()
    tip.get_by_role("button", name="Turn into a toggle").click()
    expect(surface.locator(".container-label", has_text=":::details")).to_have_count(1)
    text = save(p, project, 2)
    assert '::::column\n:::::details {title="Tip"}\nIn a column.\n:::::\n::::' in text
    assert outline(text)[1] is None
    assert w.errors == []


@pytest.mark.browser
def test_turn_a_callout_into_a_quote_and_type_in_one(serve, open_page, project):
    from playwright.sync_api import expect
    w = open_page(serve(project, "index.md"))
    p = w.page
    surface = unlock(p)
    callout = surface.locator(".kind-callout").first
    callout.click()
    callout.get_by_role("button", name="Turn into a quote").click()
    expect(surface.locator(".kind-callout")).to_have_count(1)  # only the tip is left
    assert save(p, project).startswith("# Notes\n\n> Callouts can hold lists:\n>\n> - one\n> - two\n\n> Just a quote.")
    tip = surface.locator(".kind-callout", has_text="In a column")
    tip.dblclick()
    box = surface.locator("textarea.block-input")
    expect(box).to_have_value("> [!TIP]\n> In a column.")  # the whole callout, typed in as Markdown
    box.evaluate("(t) => t.setSelectionRange(t.value.length, t.value.length)")  # End: not in WebKit on a Mac
    box.type(" More.")
    box.press("Escape")
    expect(surface.locator(".kind-callout", has_text="In a column. More.")).to_be_visible()
    assert "> In a column. More.\n::::" in save(p, project, 2)
    assert w.errors == []
