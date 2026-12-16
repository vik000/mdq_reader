"""R14.7 Fixes from Victor's Mac run of R14.

- A slow save (an encrypted package: decrypt, check, encrypt again, check) took longer than a watch round, so the
  watcher saw the package change on disk before the save and the preview after it answered, and reported the page's own save as "changed on
  disk". The watcher is now held while the page saves, until the preview has re-read the files.
"""
from __future__ import annotations

import shutil
import time
import zipfile
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
REPORT = REPO / "samples" / "10-packages" / "report.mdq"


@pytest.fixture
def project(tmp_path):
    shutil.copy(REPORT, tmp_path / "report.mdq")
    return tmp_path


def test_the_watcher_can_be_held():
    js = (REPO / "src" / "mdq_reader" / "static" / "watch.js").read_text()
    assert "hold()" in js and "if (held || started !== era) return;" in js
    main = (REPO / "src" / "mdq_reader" / "static" / "main.js").read_text()
    save = main[main.index("async function saveEdit"):main.index("async function reloadTheirs")]
    assert "watcher.hold()" in save and "release();" in save.split("finally")[-1]


@pytest.mark.browser
def test_a_slow_save_is_not_reported_as_changed_on_disk(serve, open_page, project):
    from playwright.sync_api import expect
    w = open_page(serve(project, "report.mdq"))
    p = w.page

    saving = []

    def slow(route):
        # After Cmd+S, the save and the preview that follows answer slowly (as an encrypted package does: each
        # decrypts with scrypt), each for longer than two watch rounds.
        answer = route.fetch()
        if saving:
            time.sleep(4)
        route.fulfill(response=answer)

    p.route("**/api/file?**", slow)
    p.route("**/api/render", slow)
    expect(p.locator("#mdqr-document h1")).to_contain_text("Harbour cafe")
    p.get_by_role("button", name="Source").click()  # R15.1: Source unlocked edits the source
    p.locator("#mdqr-split").click()  # R15.1: the preview beside it (unlocking Rendered did that before)
    p.keyboard.press("e")
    editor = p.locator("#mdqr-editor .cm-content")
    expect(editor).to_be_visible()
    editor.click()
    p.keyboard.press("ControlOrMeta+End")
    p.keyboard.type("\nSlow save.\n")
    expect(p.locator("#mdqr-document")).to_contain_text("Slow save.")
    p.wait_for_timeout(1500)  # the live preview has answered
    p.evaluate("""() => {
        window.seen = [];
        new MutationObserver(() => window.seen.push(document.querySelector('#mdqr-status').textContent))
            .observe(document.querySelector('#mdqr-status'), {childList: true, characterData: true, subtree: true});
    }""")
    saving.append(True)
    p.keyboard.press("ControlOrMeta+s")
    expect(p.locator("#mdqr-status")).to_have_text("Saved as Version 1", timeout=20_000)
    p.wait_for_timeout(3500)  # two more watch rounds: nothing to report
    expect(p.locator("#mdqr-status")).to_have_text("Saved as Version 1")
    assert not [t for t in p.evaluate("() => window.seen") if "changed on disk" in t]
    expect(p.locator("#mdqr-edit-banner")).to_be_hidden()
    assert b"Slow save." in zipfile.ZipFile(project / "report.mdq").read("document.md")
    assert w.errors == []


def test_a_stale_app_build_fails_clearly_instead_of_hanging(tmp_path, monkeypatch):
    """An app built before the shell's source changed would open a dialog for a check flag it does not know, and
    the desktop tests hung for 30 s each (Victor ran pytest before `cargo tauri build`)."""
    import os

    import test_r7_3_shell as shell
    monkeypatch.delenv("MDQ_READER_APP", raising=False)
    tauri = tmp_path / "src-tauri"
    exe = tauri / "target" / "release" / shell.EXE
    exe.parent.mkdir(parents=True)
    exe.write_text("")
    (tauri / "src").mkdir()
    (tauri / "src" / "lib.rs").write_text("")
    os.utime(exe, (1_000_000, 1_000_000))  # built long before the source
    monkeypatch.setattr(shell, "TAURI", tauri)
    with pytest.raises(pytest.fail.Exception, match="rebuild it first"):
        shell.find_app()
    os.utime(exe, None)  # built now: fine
    assert shell.find_app() == exe
