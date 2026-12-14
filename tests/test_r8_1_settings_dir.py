"""R8.1 Settings location: the user's folder is the OS's app settings folder, MDQ_READER_HOME still wins, and the old
`~/.mdq-reader` is copied across once (kept in place, never overwriting newer files). The desktop shell (Rust) and
the Python server must agree on the folder."""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from mdq_reader.host import userdir
from mdq_reader.host.policy import UserPolicy, default_user_dir
from mdq_reader.host.userdir import APP_ID, MOVED_NOTE, app_dir, migrate, prepare, user_dir
from test_r7_3_shell import find_app

REPO = Path(__file__).resolve().parents[1]
WIKI = REPO / "samples" / "06-wiki"


# Where the folder is, per operating system.

def test_macos_uses_application_support(monkeypatch, tmp_path):
    monkeypatch.setenv("HOME", str(tmp_path))
    assert app_dir("darwin") == tmp_path / "Library" / "Application Support" / APP_ID


def test_linux_uses_xdg_config_home(monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))
    assert app_dir("linux") == tmp_path / "cfg" / APP_ID
    monkeypatch.delenv("XDG_CONFIG_HOME")
    monkeypatch.setenv("HOME", str(tmp_path))
    assert app_dir("linux") == tmp_path / ".config" / APP_ID


def test_windows_uses_roaming_appdata(monkeypatch):
    import platformdirs.windows

    asked: list[str] = []

    def folder(csidl: str) -> str:
        asked.append(csidl)
        return r"C:\Users\victor\AppData\Roaming"

    monkeypatch.setattr(platformdirs.windows, "get_win_folder", folder)
    assert str(app_dir("win32")).replace("\\", "/").endswith(f"AppData/Roaming/{APP_ID}")
    assert asked == ["CSIDL_APPDATA"]  # roaming (%APPDATA%), not %LOCALAPPDATA%


def test_the_folder_is_named_after_the_tauri_identifier():
    conf = json.loads((REPO / "desktop" / "src-tauri" / "tauri.conf.json").read_text())
    assert conf["identifier"] == APP_ID


def test_mdq_reader_home_wins(tmp_path):
    assert user_dir({"MDQ_READER_HOME": str(tmp_path)}) == tmp_path
    assert user_dir({"MDQ_READER_HOME": ""}).name == APP_ID  # empty = not set


def test_default_user_dir_is_the_app_folder(monkeypatch, tmp_path):
    monkeypatch.delenv("MDQ_READER_HOME", raising=False)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.setattr(sys, "platform", "linux")
    assert default_user_dir() == tmp_path / APP_ID


# The one-time move from ~/.mdq-reader.

def legacy_folder(home: Path) -> Path:
    old = home / ".mdq-reader"
    old.mkdir(parents=True)
    (old / "settings.json").write_text('{"version": 1, "network": "on"}')
    (old / "grants.json").write_text('{"version": 1, "grants": []}')
    (old / "audit.jsonl").write_text('{"event": "settings"}\n')
    return old


def test_migration_copies_once_and_keeps_the_old_folder(tmp_path):
    old = legacy_folder(tmp_path / "home")
    new = tmp_path / "new"
    assert migrate(old, new) == ["audit.jsonl", "grants.json", "settings.json"]
    assert json.loads((new / "settings.json").read_text())["network"] == "on"
    assert (old / "settings.json").exists()  # left in place
    note = (old / MOVED_NOTE).read_text()
    assert str(new) in note and "no longer uses this folder" in note
    if os.name == "posix":
        assert (new / "settings.json").stat().st_mode & 0o777 == 0o600
    # Once: a later change in the old folder is not copied again.
    (old / "settings.json").write_text('{"version": 1, "network": "off"}')
    (new / "settings.json").unlink()
    assert migrate(old, new) == []
    assert not (new / "settings.json").exists()


def test_migration_never_overwrites_newer_files(tmp_path):
    old = legacy_folder(tmp_path / "home")
    new = tmp_path / "new"
    new.mkdir()
    (new / "settings.json").write_text('{"version": 1, "network": "off", "trusted_hosts": ["newer.example"]}')
    assert migrate(old, new) == ["audit.jsonl", "grants.json"]
    assert "newer.example" in (new / "settings.json").read_text()


def test_migration_skips_links_and_folders(tmp_path):
    old = legacy_folder(tmp_path / "home")
    secret = tmp_path / "secret.txt"
    secret.write_text("not a setting")
    (old / "linked.json").symlink_to(secret)
    (old / "sub").mkdir()
    (old / "sub" / "x.json").write_text("{}")
    new = tmp_path / "new"
    migrate(old, new)
    assert sorted(p.name for p in new.iterdir()) == ["audit.jsonl", "grants.json", "settings.json"]


def test_nothing_to_migrate(tmp_path):
    assert migrate(tmp_path / "missing", tmp_path / "new") == []
    assert not (tmp_path / "new").exists()


def test_prepare_skips_migration_when_mdq_reader_home_is_set(tmp_path):
    old = legacy_folder(tmp_path / "home")
    chosen = tmp_path / "chosen"
    assert prepare({"MDQ_READER_HOME": str(chosen)}, home=tmp_path / "home") == chosen
    assert not chosen.exists() and not (old / MOVED_NOTE).exists()


def test_prepare_migrates_into_the_app_folder(monkeypatch, tmp_path, capsys):
    old = legacy_folder(tmp_path / "home")
    monkeypatch.setattr(userdir, "app_dir", lambda system=None: tmp_path / "cfg" / APP_ID)
    folder = prepare({}, home=tmp_path / "home")
    assert folder == tmp_path / "cfg" / APP_ID
    assert (folder / "grants.json").exists() and (old / MOVED_NOTE).exists()
    assert "moved settings" in capsys.readouterr().err


def test_a_failed_migration_does_not_stop_the_reader(monkeypatch, tmp_path, capsys):
    legacy_folder(tmp_path / "home")

    def broken(legacy, target):
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr(userdir, "migrate", broken)
    monkeypatch.setattr(userdir, "app_dir", lambda system=None: tmp_path / "cfg" / APP_ID)
    assert prepare({}, home=tmp_path / "home") == tmp_path / "cfg" / APP_ID
    assert "could not copy the old settings" in capsys.readouterr().err


def test_migrated_settings_are_read(tmp_path):
    old = legacy_folder(tmp_path / "home")
    new = tmp_path / "new"
    migrate(old, new)
    assert UserPolicy(new).load()[0].network == "on"


# The real programs: the sidecar (what the app runs) and the dev `serve` use the same folder.

def clean_env(tmp_path: Path) -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if k not in ("MDQ_READER_HOME", "XDG_CONFIG_HOME")}
    env["HOME"] = str(tmp_path / "home")
    env["XDG_CONFIG_HOME"] = str(tmp_path / "cfg")
    return env


@pytest.mark.skipif(sys.platform != "linux", reason="uses XDG_CONFIG_HOME to place the folder")
def test_the_sidecar_migrates_and_uses_the_app_folder(tmp_path):
    legacy_folder(tmp_path / "home")
    proc = subprocess.Popen([sys.executable, "-m", "mdq_reader.sidecar", str(WIKI)], stdin=subprocess.PIPE,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=clean_env(tmp_path))
    try:
        assert proc.stdout.readline().startswith("MDQ-READER-READY ")
    finally:
        proc.stdin.close()
        proc.wait(15)
    folder = tmp_path / "cfg" / APP_ID
    assert json.loads((folder / "settings.json").read_text())["network"] == "on"
    assert (tmp_path / "home" / ".mdq-reader" / MOVED_NOTE).exists()


@pytest.mark.skipif(sys.platform != "linux", reason="uses XDG_CONFIG_HOME to place the folder")
def test_dev_serve_uses_the_same_folder(tmp_path):
    proc = subprocess.Popen([sys.executable, "-m", "mdq_reader.cli", "serve", str(WIKI)], stdout=subprocess.DEVNULL,
                            stderr=subprocess.PIPE, text=True, env=clean_env(tmp_path))
    try:
        lines = []
        for line in proc.stderr:
            lines.append(line)
            if "network settings:" in line:
                break
    finally:
        proc.terminate()
        proc.wait(15)
    assert f"network settings: {tmp_path / 'cfg' / APP_ID} (MDQ_READER_HOME)" in "".join(lines)


@pytest.mark.desktop
@pytest.mark.parametrize("variables", [
    {"XDG_CONFIG_HOME": "cfg"},
    {"MDQ_READER_HOME": "chosen"},
    {},
])
def test_the_shell_and_the_server_agree_on_the_folder(tmp_path, variables):
    app = find_app()
    if app is None:
        pytest.skip("desktop app not built (cd desktop/src-tauri && cargo build)")
    env = {k: v for k, v in os.environ.items() if k not in ("MDQ_READER_HOME", "XDG_CONFIG_HOME")}
    env["HOME"] = str(tmp_path)
    env.update({k: str(tmp_path / v) for k, v in variables.items()})
    shell = json.loads(subprocess.run([str(app), "--app-dir"], capture_output=True, text=True, env=env, check=True,
                                      timeout=30).stdout)["dir"]
    server = subprocess.run([sys.executable, "-c", "from mdq_reader.host.userdir import user_dir; print(user_dir())"],
                            capture_output=True, text=True, env=env, check=True, timeout=30).stdout.strip()
    assert shell == server
