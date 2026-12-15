"""R5.1: the user's network policy. Default deny; settings live in the user's folder, never in a project; mdq judges
host patterns and limits; the Settings view changes them."""
import json
import re
import stat

import pytest

from mdq_reader.api.app import utc_now
from mdq_reader.host.policy import READER_POLICY, Settings, UserPolicy, default_user_dir, parse_settings
from r5_helpers import SAMPLES, TOKEN, client, serve5  # noqa: F401

# --- the store ---------------------------------------------------------------------------------------------------


def test_default_is_network_off(tmp_path):
    for store in (UserPolicy(None), UserPolicy(tmp_path / "missing")):
        settings, problem = store.load()
        assert settings == Settings() and settings.network == "off" and problem is None
        assert settings.layer(()) ["network"] == "deny"


def test_save_and_load_round_trip_privately(tmp_path):
    store = UserPolicy(tmp_path / "user")
    store.save(Settings("on", ("api.example.org", "*.example.net"), 5, 2048))
    assert store.load() == (Settings("on", ("api.example.org", "*.example.net"), 5, 2048), None)
    f = tmp_path / "user" / "settings.json"
    assert stat.S_IMODE(f.stat().st_mode) == 0o600
    assert json.loads(f.read_text()) == {"version": 1, "network": "on", "trusted_hosts": ["api.example.org",
                                         "*.example.net"], "timeout": 5, "max_bytes": 2048}
    assert [p.name for p in (tmp_path / "user").iterdir()] == ["settings.json"]  # no temporary file left


@pytest.mark.parametrize("text", [
    "not json", "[]", '{"network": "yes"}', '{"network": "on", "extra": 1}', '{"version": 2}',
    '{"trusted_hosts": "a.example"}', '{"timeout": 0}', '{"max_bytes": true}', '{"trusted_hosts": [""]}',
])
def test_a_broken_settings_file_means_network_off(tmp_path, text):
    (tmp_path / "settings.json").write_text(text)
    settings, problem = UserPolicy(tmp_path).load()
    assert settings.network == "off" and problem.code == "MDQ_READER_BAD_SETTINGS" and problem.severity == "warning"


def test_parse_normalises_hosts():
    assert parse_settings({"network": "on", "trusted_hosts": [" API.Example.org ", "api.example.org"]}) \
        .trusted_hosts == ("api.example.org",)


def test_layers():
    assert Settings("on", (), 7, 99).layer(("a.example",)) == {"network": "allow", "hosts": ["a.example"],
                                                               "timeout": 7, "max_bytes": 99}
    assert Settings("off").layer(("a.example",))["network"] == "deny"
    assert READER_POLICY["network"] == "allow" and READER_POLICY["max_redirects"] == 0


def test_user_folder_default(monkeypatch, tmp_path):
    monkeypatch.setenv("MDQ_READER_HOME", str(tmp_path))
    assert default_user_dir() == tmp_path
    monkeypatch.delenv("MDQ_READER_HOME")
    # R8.1: the default moved from ~/.mdq-reader to the OS's app settings folder (tests/test_r8_1_settings_dir.py).
    assert default_user_dir().name == "dev.mdq.reader"


def test_clock_format():
    assert re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", utc_now())


# --- the API -----------------------------------------------------------------------------------------------------


def test_get_settings_defaults():
    a = client(SAMPLES / "01-trip-budget", "trip.mdq").get("/api/settings").json()
    assert a == {"network": "off", "trusted_hosts": [], "timeout": 10, "max_bytes": 1048576,
                 "limits": {"timeout": 10, "max_bytes": 1048576}, "stored": False, "saved": False, "diagnostics": [],
                 "grants": []}  # grants: R5.3


def test_put_settings_saves_in_the_user_folder_not_the_project(tmp_path):
    project = tmp_path / "project"
    project.mkdir()
    (project / "d.md").write_text("# Hi\n")
    c = client(project, "d.md", UserPolicy(tmp_path / "user"))
    a = c.put("/api/settings", json={"network": "on", "trusted_hosts": ["API.example.org", " ", "api.example.org"],
                                     "timeout": 100, "max_bytes": 5000}).json()
    assert a["saved"] is True and a["network"] == "on" and a["trusted_hosts"] == ["api.example.org"]
    assert a["timeout"] == 100 and a["limits"] == {"timeout": 60, "max_bytes": 5000}  # mdq caps the time at 60 s
    assert a["stored"] is True and a["diagnostics"] == []
    assert sorted(p.name for p in project.iterdir()) == ["d.md"]
    assert c.get("/api/settings").json()["network"] == "on"


@pytest.mark.parametrize("hosts", [["*.org"], ["exa mple.org"], ["https://example.org/x"]])
def test_mdq_refuses_a_bad_host_pattern_and_nothing_is_saved(tmp_path, hosts):
    user = UserPolicy(tmp_path)
    c = client(SAMPLES / "01-trip-budget", "trip.mdq", user)
    a = c.put("/api/settings", json={"network": "on", "trusted_hosts": hosts}).json()
    assert a["saved"] is False and a["network"] == "off"
    assert a["diagnostics"][0]["code"] == "MDQ_READER_BAD_SETTINGS" and "invalid policy" in a["diagnostics"][0]["message"]
    assert not (tmp_path / "settings.json").exists()


@pytest.mark.parametrize("body", [
    {}, {"network": "maybe"}, {"network": "on", "timeout": "10"}, {"network": "on", "timeout": 0},
    {"network": "on", "max_bytes": 1.5}, {"network": "on", "trusted_hosts": "a.example"}, {"network": "on", "x": 1},
])
def test_malformed_requests_are_422(body):
    assert client(SAMPLES / "01-trip-budget", "trip.mdq").put("/api/settings", json=body).status_code == 422


def test_settings_need_the_token():
    c = client(SAMPLES / "01-trip-budget", "trip.mdq")
    assert c.get("/api/settings", headers={"X-MDQ-Token": "x"}).status_code == 401
    assert c.put("/api/settings", json={"network": "on"}, headers={"X-MDQ-Token": ""}).status_code == 401
    assert c.put("/api/settings", json={"network": "on"}, headers={"Origin": "https://evil.example"}).status_code == 403
    assert len(TOKEN) == 43


def test_broken_file_is_reported_and_saving_fixes_it(tmp_path):
    (tmp_path / "settings.json").write_text("{")
    c = client(SAMPLES / "01-trip-budget", "trip.mdq", UserPolicy(tmp_path))
    a = c.get("/api/settings").json()
    assert a["network"] == "off" and a["diagnostics"][0]["code"] == "MDQ_READER_BAD_SETTINGS"
    assert c.put("/api/settings", json={"network": "off"}).json()["diagnostics"] == []


# --- the page ----------------------------------------------------------------------------------------------------

playwright_api = pytest.importorskip("playwright.sync_api")
expect = playwright_api.expect


@pytest.mark.browser
def test_settings_view(serve5, open_page, tmp_path):  # noqa: F811
    s = serve5(SAMPLES / "01-trip-budget", "trip.mdq", user=UserPolicy(tmp_path))
    w = open_page(s)
    p = w.page
    p.click("#mdqr-activity-settings")  # R11.2: the gear is the only Settings button
    expect(p.locator("#mdqr-settings")).to_be_visible()
    expect(p.locator("#mdqr-document")).to_be_hidden()
    expect(p.locator("input[name=network][value=off]")).to_be_checked()
    p.check("input[name=network][value=on]")
    p.fill("#mdqr-trusted-hosts", "api.example.org\n*.example.net")
    p.click("#mdqr-settings-form button[type=submit]")
    expect(p.locator("#mdqr-settings-note")).to_contain_text("Saved")
    assert json.loads((tmp_path / "settings.json").read_text())["trusted_hosts"] == ["api.example.org", "*.example.net"]
    p.fill("#mdqr-trusted-hosts", "*.org")
    p.click("#mdqr-settings-form button[type=submit]")
    expect(p.locator("#mdqr-settings-note")).to_contain_text("invalid policy")
    expect(p.locator("#mdqr-settings-note")).to_have_class(re.compile("bad"))
    p.keyboard.press("Escape")
    expect(p.locator("#mdqr-settings")).to_be_hidden()
    expect(p.locator("#mdqr-document h1")).to_have_text("Lisbon team trip")
    p.reload()
    expect(p.locator("#mdqr-status")).to_have_text(re.compile("^Rendered"))
    p.keyboard.press(",")
    expect(p.locator("input[name=network][value=on]")).to_be_checked()
    expect(p.locator("#mdqr-trusted-hosts")).to_have_value("api.example.org\n*.example.net")
    assert w.errors == [] and w.foreign == [] and w.dialogs == []
