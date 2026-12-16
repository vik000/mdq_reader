"""R16.8 (Victor's Mac run): in WebKit, reloading the page while an answer is being read leaves its body unreadable,
and the Versions pane got `null` ("null is not an object (evaluating 'data.history')"). A cut-off answer is now an
error the caller already handles, never a null answer."""
from __future__ import annotations

import pytest


@pytest.fixture
def project(tmp_path):
    (tmp_path / "index.md").write_text("# Notes\n")
    return tmp_path


@pytest.mark.browser
def test_an_unreadable_answer_is_an_error(serve, open_page, project):
    w = open_page(serve(project, "index.md"))
    p = w.page
    p.route("**/api/versions*", lambda route: route.fulfill(status=200, body="{cut", content_type="application/json"))
    got = p.evaluate("import('/static/api.js').then((m) => m.versions('index.md').then(() => 'answer', (e) => e.code))")
    assert got == "MDQ_READER_NO_ANSWER"
    p.evaluate("import('/static/versions.js').then((m) => m.showVersions('index.md'))")
    assert w.errors == []
