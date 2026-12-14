"""R9.13 (Victor's Mac): a long path in the start window's Recent list widened the page, so everything slid off to
the right. The page must stay as wide as its 560-point window whatever Recent holds."""
from __future__ import annotations

from pathlib import Path

import pytest

from test_r1_6_browser import browser, playwright  # noqa: F401  (fixtures)

START = Path(__file__).resolve().parents[1] / "desktop" / "ui" / "index.html"

LONG_RECENT = """() => {
  document.getElementById('recent').hidden = false;
  const li = document.createElement('li');
  li.className = 'missing';
  const entry = document.createElement('button');
  entry.className = 'entry';
  const name = document.createElement('span');
  name.className = 'name';
  name.textContent = 'd00.md';
  const where = document.createElement('span');
  where.className = 'where';
  where.textContent = 'Document · /private/var/folders/sk/__9mwd5d0w11046d5y-cvm2w00000gn/T/pytest-of-victor/'
    + 'pytest-16/test_at_most_ten_at_once0';
  entry.append(name, where);
  li.append(entry);
  document.getElementById('recent-list').append(li);
  const r = document.querySelector('main').getBoundingClientRect();
  return {left: r.left, right: r.right, page: document.documentElement.scrollWidth};
}"""


@pytest.mark.browser
def test_a_long_recent_path_does_not_widen_the_start_page(browser):  # noqa: F811
    page = browser.new_page(viewport={"width": 560, "height": 560})
    page.goto(START.as_uri())
    box = page.evaluate(LONG_RECENT)
    assert box["page"] == 560  # no sideways overflow
    assert box["left"] == pytest.approx(560 - box["right"])  # centred
    assert page.locator(".where").evaluate("e => e.scrollWidth > e.clientWidth")  # the path is cut with "…"
    page.close()
