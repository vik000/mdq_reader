"""Shared fixtures. The real-browser fixtures live in R1.6's test file and are reused by later gates (R2.6):
`serve` (a real server per test), `browser` (Chromium and WebKit), `open_page` (a watched page)."""
import pytest

try:
    from test_r1_6_browser import browser, open_page, playwright, serve  # noqa: F401
except (ImportError, pytest.skip.Exception):  # Playwright not installed: the browser tests skip themselves
    pass
