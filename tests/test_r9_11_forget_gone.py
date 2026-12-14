"""R9.11 (Victor: "this message persists"): windows of last time that are gone are reported at ONE launch and then
forgotten, so the "no longer there" message does not come back at every launch."""
from __future__ import annotations

import json

from test_r8_5_reopen import WIKI, app, check, home, win, write  # noqa: F401  (fixtures)


def test_gone_windows_are_reported_once(app, home, tmp_path):  # noqa: F811
    gone = tmp_path / "gone.md"
    write(app, home, [win(gone), win(WIKI)])
    assert check(app, home, "launch")["skipped"] == [str(gone)]
    assert check(app, home, "launch")["skipped"] == []  # the second launch says nothing
    stored = json.loads((home / "session.json").read_text())
    assert [w["path"] for w in stored["windows"]] == [str(WIKI)]  # the windows that still exist are kept


def test_nothing_gone_leaves_the_session_alone(app, home):  # noqa: F811
    write(app, home, [win(WIKI)])
    before = (home / "session.json").read_text()
    assert check(app, home, "launch")["skipped"] == []
    assert (home / "session.json").read_text() == before
