"""R9.7 fixes from Victor's Mac run of R9: the settings folder ignores XDG_CONFIG_HOME on macOS (as the shell does,
appdir.rs), and the desktop tests use the most recently built app."""
from __future__ import annotations

import os
import time

import test_r7_3_shell
from mdq_reader.host.userdir import APP_ID, app_dir


def test_macos_ignores_xdg_config_home(monkeypatch, tmp_path):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))
    assert app_dir("darwin") == tmp_path / "Library" / "Application Support" / APP_ID


def test_linux_still_honours_xdg_config_home(monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))
    assert app_dir("linux") == tmp_path / "cfg" / APP_ID


def test_the_newest_build_is_tested(monkeypatch, tmp_path):
    monkeypatch.delenv("MDQ_READER_APP", raising=False)
    monkeypatch.setattr(test_r7_3_shell, "TAURI", tmp_path)
    exe = test_r7_3_shell.EXE
    debug, release = tmp_path / "target" / "debug" / exe, tmp_path / "target" / "release" / exe
    for f in (debug, release):
        f.parent.mkdir(parents=True)
        f.write_text("")
    now = time.time()
    os.utime(debug, (now - 3600, now - 3600))  # an old debug build
    os.utime(release, (now, now))
    assert test_r7_3_shell.find_app() == release
    os.utime(debug, (now + 60, now + 60))
    assert test_r7_3_shell.find_app() == debug
