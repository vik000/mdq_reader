"""The user's network policy (R5): settings and per-document approvals. Trusted: only the user changes them.

A document can only *ask* for the network (`requirements.network`, `requirements.hosts`, `security.network`); it
never grants anything. What the reader may fetch is decided here, from two files in the user's own folder
(the OS's app settings folder, see host/userdir.py; never inside a project, so a project cannot approve itself):

    settings.json  {"version": 1, "network": "off" | "on", "trusted_hosts": [...], "timeout": 10,
                    "max_bytes": 1048576}
    grants.json    {"version": 1, "grants": [{"document": "/abs/path/doc.mdq", "hosts": [...],
                                              "granted_at": "2026-12-12T22:40:00Z"}]}

- `network: "off"` (the default, also when the file is missing or broken): nothing is ever fetched.
- `network: "on"`: a document may be refreshed once the user has approved it (a grant for that document and
  those hosts), or when every host it needs is in `trusted_hosts` (approved for every document).
- Limits (`timeout` in seconds, `max_bytes`) are the user's; mdq clamps them to its own hard caps.

The store is the only writer of these files. Writes are atomic (temporary file + rename) and private (0600).
With no folder (`UserPolicy(None)`), settings live in memory only: tests and embedded uses never touch the
home folder.
"""
from __future__ import annotations

import json
import os
import tempfile
from dataclasses import asdict, dataclass, field, replace
from decimal import Decimal
from pathlib import Path

from mdq_reader.host.diagnostics import Diagnostic

__all__ = ["DEFAULT_MAX_BYTES", "DEFAULT_TIMEOUT", "READER_POLICY", "Grant", "Settings", "UserPolicy",
           "default_user_dir", "parse_settings"]

# The reader's own trusted layer (mdq's "library policy"): the network is possible at all, never with redirects,
# one request at a time, and limits up to mdq's hard caps (60 s, 16 MiB) so the user's own limits decide. The
# user's layer (Settings.layer) decides whether and where; mdq intersects both with the document's requests.
READER_POLICY: dict[str, object] = {"network": "allow", "max_redirects": 0, "max_concurrency": 1, "timeout": 60,
                                    "max_bytes": 16 * 1024 * 1024}

DEFAULT_TIMEOUT = 10
DEFAULT_MAX_BYTES = 1024 * 1024
MAX_TRUSTED_HOSTS = 256
MAX_GRANTS = 10_000
MAX_FILE = 4 * 1024 * 1024
SETTINGS_FILE = "settings.json"
GRANTS_FILE = "grants.json"


def default_user_dir() -> Path:
    """Where the user's settings live: `$MDQ_READER_HOME`, else the OS's app settings folder (R8.1, host/userdir.py).
    Pure: does not create or migrate anything (the server's start-up calls `userdir.prepare()` for that)."""
    from mdq_reader.host.userdir import user_dir

    return user_dir()


@dataclass(frozen=True)
class Settings:
    network: str = "off"  # "off" | "on"
    trusted_hosts: tuple[str, ...] = ()  # host patterns approved for every document (exact, IP or *.suffix)
    timeout: int = DEFAULT_TIMEOUT  # seconds per request
    max_bytes: int = DEFAULT_MAX_BYTES  # largest response body

    def layer(self, hosts: tuple[str, ...]) -> dict[str, object]:
        """The trusted host layer for mdq: network allowed only if switched on, and only to `hosts`."""
        return {"network": "allow" if self.network == "on" else "deny", "hosts": list(hosts),
                "timeout": self.timeout, "max_bytes": self.max_bytes}


@dataclass(frozen=True)
class Grant:
    """The user's approval of one document's request for these hosts."""

    document: str  # absolute path of the document (its real path when approved)
    hosts: tuple[str, ...]
    granted_at: str


def _settings_problem(message: str) -> Diagnostic:
    return Diagnostic("MDQ_READER_BAD_SETTINGS", message, path=SETTINGS_FILE, severity="warning",
                      hint="The network stays off until the settings are saved again.")


def parse_settings(data: object) -> Settings:
    """Settings from their JSON form; ValueError with a message if the shape is wrong. Host patterns and limits
    are checked again by mdq (adapter.check_policy_layer) before they are saved."""
    if not isinstance(data, dict):
        raise ValueError("settings must be a JSON object")  # noqa: TRY004 (a bad file, reported as ValueError)
    unknown = sorted(set(data) - {"version", "network", "trusted_hosts", "timeout", "max_bytes"})
    if unknown:
        raise ValueError(f"unknown settings: {', '.join(unknown)}")
    if data.get("version", 1) != 1:
        raise ValueError("unsupported settings version")
    network = data.get("network", "off")
    if network not in ("off", "on"):
        raise ValueError('network must be "off" or "on"')
    hosts = data.get("trusted_hosts", [])
    if not isinstance(hosts, list) or not all(isinstance(h, str) and h.strip() for h in hosts):
        raise ValueError("trusted_hosts must be a list of host names")
    if len(hosts) > MAX_TRUSTED_HOSTS:
        raise ValueError(f"at most {MAX_TRUSTED_HOSTS} trusted hosts")
    timeout = data.get("timeout", DEFAULT_TIMEOUT)
    max_bytes = data.get("max_bytes", DEFAULT_MAX_BYTES)
    for name, v in (("timeout", timeout), ("max_bytes", max_bytes)):
        if isinstance(v, bool) or not isinstance(v, int) or v < 1:
            raise ValueError(f"{name} must be a positive whole number")
    clean = tuple(dict.fromkeys(h.strip().lower() for h in hosts))  # keep order, drop duplicates
    return Settings(network, clean, timeout, max_bytes)


def _write_private(path: Path, data: object) -> None:
    """Write JSON atomically with owner-only permissions."""
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd, tmp = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
            f.write("\n")
        os.chmod(tmp, 0o600)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def _read_json(path: Path) -> object:
    if path.stat().st_size > MAX_FILE:
        raise ValueError(f"{path.name} is larger than {MAX_FILE} bytes")
    # parse_float: no number in these files has a fraction, but none may ever become a binary float (R4.6)
    return json.loads(path.read_text(encoding="utf-8"), parse_float=Decimal)


@dataclass
class UserPolicy:
    """The settings and approvals of the user running the reader. `folder` None: kept in memory only."""

    folder: Path | None
    _memory_settings: Settings = field(default_factory=Settings)
    _memory_grants: dict[str, Grant] = field(default_factory=dict)

    # --- settings ---------------------------------------------------------------------------------------------

    def load(self) -> tuple[Settings, Diagnostic | None]:
        """The current settings, read fresh (the file may have been edited). A missing file means the defaults
        (network off); a broken one also means network off, with the problem to show."""
        if self.folder is None:
            return self._memory_settings, None
        path = self.folder / SETTINGS_FILE
        if not path.is_file():
            return Settings(), None
        try:
            return parse_settings(_read_json(path)), None
        except (OSError, UnicodeDecodeError, ValueError) as e:
            return Settings(), _settings_problem(f"the settings file cannot be used: {e}")

    def save(self, settings: Settings) -> None:
        if self.folder is None:
            self._memory_settings = settings
            return
        data = {"version": 1, **asdict(settings)}
        data["trusted_hosts"] = list(settings.trusted_hosts)
        _write_private(self.folder / SETTINGS_FILE, data)

    # --- approvals --------------------------------------------------------------------------------------------

    def grants(self) -> dict[str, Grant]:
        """Every approval, by document. A broken grants file counts as no approvals (fail closed)."""
        if self.folder is None:
            return dict(self._memory_grants)
        path = self.folder / GRANTS_FILE
        if not path.is_file():
            return {}
        try:
            data = _read_json(path)
            out: dict[str, Grant] = {}
            for g in data["grants"]:  # type: ignore[index]
                hosts = g["hosts"]
                if not (isinstance(g["document"], str) and isinstance(g["granted_at"], str)
                        and isinstance(hosts, list) and all(isinstance(h, str) for h in hosts)):
                    raise ValueError("bad grant")
                out[g["document"]] = Grant(g["document"], tuple(hosts), g["granted_at"])
            return out
        except (OSError, UnicodeDecodeError, ValueError, KeyError, TypeError):
            return {}

    def grant_for(self, document: str) -> Grant | None:
        return self.grants().get(document)

    def _save_grants(self, grants: dict[str, Grant]) -> None:
        if self.folder is None:
            self._memory_grants = dict(grants)
            return
        data = {"version": 1, "grants": [{"document": g.document, "hosts": list(g.hosts), "granted_at": g.granted_at}
                                         for g in sorted(grants.values(), key=lambda g: g.document)]}
        _write_private(self.folder / GRANTS_FILE, data)

    def approve(self, document: str, hosts: tuple[str, ...], when: str) -> Grant:
        """Approve `document`'s request for `hosts` (replacing an earlier approval of it)."""
        grants = self.grants()
        if document not in grants and len(grants) >= MAX_GRANTS:
            raise ValueError(f"at most {MAX_GRANTS} approved documents")
        grants[document] = Grant(document, tuple(sorted(set(hosts))), when)
        self._save_grants(grants)
        return grants[document]

    def revoke(self, document: str) -> bool:
        """Withdraw the approval of `document`. False if there was none."""
        grants = self.grants()
        if grants.pop(document, None) is None:
            return False
        self._save_grants(grants)
        return True

    def with_settings(self, **changes: object) -> Settings:
        """The current settings with some values changed (not saved)."""
        return replace(self.load()[0], **changes)  # type: ignore[arg-type]
