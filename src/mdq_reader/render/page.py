"""A whole, standalone HTML page around rendered content (used by `mdq-reader render`)."""
from __future__ import annotations

from collections.abc import Sequence
from html import escape
from importlib.resources import files

from mdq_reader.host.diagnostics import Diagnostic

__all__ = ["format_diagnostic", "page"]

# No scripts at all, nothing fetched from the network: images only from local files (or data: URLs).
_CSP = "default-src 'none'; img-src file: data:; style-src 'unsafe-inline'; base-uri file:; form-action 'none'"

_CSS = """
body { font: 16px/1.55 system-ui, -apple-system, "Segoe UI", sans-serif; max-width: 46rem; margin: 2rem auto;
       padding: 0 1rem; color: #1f2328; }
pre, code { font-family: ui-monospace, "SF Mono", Menlo, monospace; font-size: 0.9em; }
pre { background: #f6f8fa; padding: 0.8rem; overflow: auto; }
table { border-collapse: collapse; } th, td { border: 1px solid #d0d7de; padding: 0.3rem 0.7rem; }
blockquote { margin: 0; padding: 0 1rem; border-left: 0.25rem solid #d0d7de; color: #57606a; }
img { max-width: 100%; }
ul.contains-task-list { list-style: none; padding-left: 1.2rem; }
.problems { border: 1px solid #cf222e; background: #fff5f5; padding: 0.6rem 1rem; margin-bottom: 1.5rem; }
.problems h2 { margin: 0 0 0.4rem; font-size: 1rem; color: #cf222e; }
.problems code { font-weight: 600; }
"""

# The reader page's stylesheet for rich content (callouts, details, columns...), so the standalone page shows
# them too. Maths and diagrams need scripts, which this page never runs: they stay as their source text.
_RICH_CSS = (files("mdq_reader") / "static" / "rich.css").read_text(encoding="utf-8")
# R10.1: rich.css takes its colours from the tokens (always the light set here: no theme switching).
_THEME_CSS = (files("mdq_reader") / "static" / "theme.css").read_text(encoding="utf-8")


def _where(d: Diagnostic) -> str:
    """`path:line:column`, leaving out the parts mdq did not give."""
    return ":".join(str(x) for x in (d.path, d.line, d.column) if x is not None)


def format_diagnostic(d: Diagnostic) -> str:
    """`path:line:column: CODE: message`, the usual compiler format."""
    where = _where(d)
    return f"{where + ': ' if where else ''}{d.code}: {d.message}"


def page(title: str, body_html: str, diagnostics: Sequence[Diagnostic] = (), base_href: str | None = None) -> str:
    """`body_html` must already be sanitised (from `render()`); everything else here is escaped."""
    problems = ""
    if diagnostics:
        items = "".join(
            f"<li><code>{escape(d.code)}</code> {escape(_where(d))} {escape(d.message)}"
            f"{f'<br><small>{escape(d.hint)}</small>' if d.hint else ''}</li>"
            for d in diagnostics
        )
        problems = f'<section class="problems"><h2>Problems ({len(diagnostics)})</h2><ul>{items}</ul></section>\n'
    base = f'<base href="{escape(base_href, quote=True)}">\n' if base_href else ""
    return (
        "<!DOCTYPE html>\n<html lang=\"en\">\n<head>\n<meta charset=\"utf-8\">\n"
        f'<meta http-equiv="Content-Security-Policy" content="{_CSP}">\n'
        f"{base}<title>{escape(title)}</title>\n<style>{_THEME_CSS}{_CSS}{_RICH_CSS}</style>\n</head>\n"
        f"<body>\n{problems}<main>\n{body_html}</main>\n</body>\n</html>\n"
    )
