"""Diagnostic only (not part of the suite): where do WebKit's "Refused to apply a stylesheet" errors come from when
the theme flips? Prints every console error with its phase and source, and every <style> put into the page."""
from __future__ import annotations

from pathlib import Path

import pytest
from playwright.sync_api import expect

RICH = Path(__file__).resolve().parents[1] / "samples" / "07-rich"

WATCH = """() => {
  window.__styles = [];
  for (const name of ["appendChild", "insertBefore", "append", "prepend", "replaceChild"]) {
    for (const proto of [Node.prototype, Element.prototype]) {
      const own = Object.getOwnPropertyDescriptor(proto, name);
      if (!own || typeof own.value !== "function") continue;
      const original = own.value;
      proto[name] = function (...args) {
        for (const a of args) {
          const found = a && a.nodeType === 1 && (a.localName === "style" ? [a] : [...(a.querySelectorAll ? a.querySelectorAll("style") : [])]);
          if (found && found.length) window.__styles.push(`${name} into <${this.localName || this.nodeName}> ns=${found[0].namespaceURI} connected=${this.isConnected}\\n${new Error().stack}`);
        }
        return original.apply(this, args);
      };
    }
  }
}"""


@pytest.mark.browser
def test_where_the_refusals_come_from(serve, open_page):
    w = open_page(serve(RICH, "index.mdq"))
    log = []
    phase = ["load"]
    w.page.on("console", lambda m: log.append(f"[{phase[0]}] {m.type}: {m.text} @ {m.location}") if m.type in ("error", "warning") else None)
    w.page.emulate_media(color_scheme="light")
    expect(w.page.locator("[data-rich=done]")).to_have_count(1)
    w.page.evaluate(WATCH)
    count = w.page.locator("img.mdq-diagram").count()
    for scheme, theme in (("dark", "dark"), ("light", "neutral")):
        phase[0] = scheme
        w.page.emulate_media(color_scheme=scheme)
        expect(w.page.locator(f"img.mdq-diagram[data-theme={theme}]")).to_have_count(count)
        expect(w.page.locator("[data-rich=done]")).to_have_count(1)
        w.page.wait_for_timeout(500)
        before = len(log)
        expect(w.page.locator("img.mdq-diagram").first).to_have_js_property("complete", True)
        w.page.locator("img.mdq-diagram").first.screenshot()
        w.page.wait_for_timeout(300)
        log.append(f"[{scheme}] element screenshot added {len(log) - before} console messages")
        before = len(log)
        w.page.screenshot()
        w.page.wait_for_timeout(300)
        log.append(f"[{scheme}] page screenshot added {len(log) - before} console messages")
    styles = w.page.evaluate("window.__styles")
    print("\n===== console =====")
    print("\n".join(log) or "(none)")
    print("===== <style> inserted while switching =====")
    print("\n\n".join(styles) or "(none)")
    print("===== errors seen by the test fixture =====")
    print("\n".join(w.errors) or "(none)")
