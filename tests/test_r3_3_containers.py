"""R3.3: `:::details`, `:::columns`/`::::column` and optional extension containers in the rich renderer."""
import pytest

import r3_fixtures
from mdq_reader.render.html import render


@pytest.mark.parametrize("fixture", r3_fixtures.load("r3_3"), ids=lambda f: f.file)
def test_shared_fixtures(fixture):
    r3_fixtures.check(fixture)


def rich(md: str) -> str:
    return render(md, rich=True)


def test_details_title_is_text_only():
    html = rich(':::details {title="A \\"quoted\\" <b>bold</b>   title"}\nx\n:::\n')
    assert '<summary>A "quoted" &lt;b&gt;bold&lt;/b&gt; title</summary>' in html


def test_details_without_title():
    assert "<summary>Details</summary>" in rich(":::details\nx\n:::\n")


def test_nested_containers_use_longer_fences():
    html = rich(":::details\n::::columns\n:::::column\nA\n:::::\n:::::column\nB\n:::::\n::::\n:::\nafter\n")
    assert html.index("<details") < html.index('class="mdq-columns"') < html.index("<p>B</p>") < html.index("</details>")
    assert html.endswith("<p>after</p>\n")


def test_close_fence_needs_the_same_colon_count():
    html = rich(":::details\n::::\nstill inside\n:::\n")
    assert "<p>::::\nstill inside</p>\n</details>" in html


@pytest.mark.parametrize("md", [
    "> :::details\n> x\n> :::\n",   # inside a quote
    "- :::details\n  x\n  :::\n",   # inside a list item
    "  :::details\nx\n:::\n",        # indented
    "::details\nx\n::\n",            # two colons
    ":::\nx\n:::\n",                 # no name
])
def test_not_containers(md):
    assert "mdq-" not in rich(md) and "<details" not in rich(md)


def test_colons_inside_code_fences_do_not_close():
    html = rich(":::details\n~~~\n:::\n~~~\n:::\nafter\n")
    assert "<pre><code>:::\n</code></pre>\n</details>" in html and html.endswith("<p>after</p>\n")


def test_unclosed_container_runs_to_the_end():
    assert rich(":::details\nx\n").endswith("<p>x</p>\n</details>\n")


def test_extension_name_is_escaped_and_attributes_are_not_rendered():
    html = rich(':::acme.x-y {onclick="alert(1)" style="color:red" optional="true"}\nbody\n:::\n')
    assert '<div class="mdq-ext" data-mdq-ext="acme.x-y">' in html
    assert "onclick" not in html and "color:red" not in html


def test_raw_html_cannot_add_other_data_attributes():
    html = rich('<div data-mdq-ext="x" data-evil="1" class="mdq-ext other">y</div>\n')
    assert "data-evil" not in html and "other" not in html


def test_links_and_images_inside_containers_are_resolved():
    html = render(":::details\n[a](other.md) ![i](img.png)\n:::\n", document="dir/doc.md", rich=True)
    assert 'href="/view/dir/other.md"' in html and 'src="/doc/dir/img.png"' in html


@pytest.mark.browser
def test_anchor_inside_closed_details_opens_it(tmp_path, serve, open_page):
    from playwright.sync_api import expect

    (tmp_path / "d.md").write_text(
        "# Top\n\n[jump](#deep)\n\n:::details {title=\"Closed\"}\n## Deep\n\ntext\n:::\n", encoding="utf-8")
    w = open_page(serve(tmp_path, "d.md"))
    details = w.page.locator("#mdqr-document details")
    if not details.count():
        pytest.skip("this mdq has no 'rich' profile: details are flattened")
    expect(details).not_to_have_attribute("open", "")
    w.page.locator("#mdqr-document a", has_text="jump").click()
    expect(details).to_have_attribute("open", "")
    expect(w.page.locator("#deep")).to_be_in_viewport()
    assert w.errors == []
