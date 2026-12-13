"""R6.4: encrypted packages (`.mdq.age`). The reader asks for the key (a passphrase or age identities), tries it with
mdq and keeps it in memory only if it is accepted; a wrong or missing key is a clean error; nothing of the package is
shown or served while it is locked; Lock forgets the key and the decrypted contents. Keys are never written, logged
or sent back."""
import functools
import shutil

import pytest

from mdq_reader.host.mdq_adapter import ENCRYPTED_HINT, KEY_REJECTED_HINT, Package
from mdq_reader.host.packages import BadKey, Credential, PackageStore, compile_document, parse_identities
from mdq_reader.host.policy import UserPolicy
from r5_helpers import NOW, SAMPLES, client, serve5  # noqa: F401
from r6_helpers import report

pyrage = pytest.importorskip("pyrage")
x25519 = pyrage.x25519

PASS = "correct horse battery staple"
IDENTITY = x25519.Identity.generate()
OTHER = x25519.Identity.generate()


@functools.cache
def encrypted() -> tuple[bytes, bytes]:
    """Encrypted once per run: age's passphrase encryption is deliberately slow (scrypt)."""
    return pyrage.passphrase.encrypt(report(), PASS), pyrage.encrypt(report(), [IDENTITY.to_public()])


@pytest.fixture
def root(tmp_path):
    r = tmp_path / "p"
    r.mkdir()
    secret, keyed = encrypted()
    (r / "secret.mdq.age").write_bytes(secret)
    (r / "keyed.mdq.age").write_bytes(keyed)
    (r / "open.mdq").write_bytes(report())
    return r


# --- identities ------------------------------------------------------------------------------------------------


def test_parse_identities():
    text = f"# created: 2026-12-13\n# public key: age1...\n{IDENTITY}\n\n{OTHER}\n{IDENTITY}\n"
    assert parse_identities(text) == (str(IDENTITY), str(OTHER))


@pytest.mark.parametrize("text,message", [
    ("", "no age identity"),
    ("# only a comment\n", "no age identity"),
    ("correct horse", "line 1 is not an age identity"),
    (f"{IDENTITY}\nage1publickeynotasecret", "line 2 is not an age identity"),
    ("AGE-SECRET-KEY-1" + "Q" * 70000, "too long"),
])
def test_bad_identity_text(text, message):
    with pytest.raises(BadKey, match=message):
        parse_identities(text)


def test_a_credential_never_prints_its_key():
    assert PASS not in repr(Credential(passphrase=PASS))
    assert str(IDENTITY) not in repr(Credential(identities=(str(IDENTITY),)))


# --- the store -------------------------------------------------------------------------------------------------


def test_missing_key(root):
    _, outcome = compile_document(PackageStore(root), "secret.mdq.age")
    (d,) = outcome.diagnostics
    assert d.code == "MDQ_SECURITY_DENIED" and d.hint == ENCRYPTED_HINT and d.path == "secret.mdq.age"


def test_unlock_with_the_passphrase(root):
    store = PackageStore(root)
    p = store.unlock("secret.mdq.age", Credential(passphrase=PASS))
    assert isinstance(p, Package) and p.encrypted
    path, outcome = compile_document(store, "secret.mdq.age")
    assert path == "secret.mdq.age/document.md"
    assert outcome.ok and outcome.markdown.startswith("# Quarterly report")  # plaintext allowed: the user unlocked it
    assert store.credential("secret.mdq.age").kind == "passphrase"


def test_wrong_passphrase_is_a_clean_error_and_not_kept(root):
    store = PackageStore(root)
    d = store.unlock("secret.mdq.age", Credential(passphrase="wrong"))
    assert d.code == "MDQ_SECURITY_DENIED" and d.hint == KEY_REJECTED_HINT
    assert "passphrase does not match" in d.message
    assert store.credential("secret.mdq.age") is None


def test_a_wrong_key_does_not_replace_a_good_one(root):
    store = PackageStore(root)
    store.unlock("secret.mdq.age", Credential(passphrase=PASS))
    store.unlock("secret.mdq.age", Credential(passphrase="wrong"))
    assert compile_document(store, "secret.mdq.age")[1].ok


def test_unlock_with_an_identity(root):
    store = PackageStore(root)
    assert isinstance(store.unlock("keyed.mdq.age", Credential(identities=(str(OTHER), str(IDENTITY)))), Package)
    assert compile_document(store, "keyed.mdq.age/sections/team.md")[1].ok


@pytest.mark.parametrize("cred,text", [
    (Credential(identities=(str(OTHER),)), "no identity matches"),
    (Credential(passphrase=PASS), "no identity matches"),  # mdq: the file has no passphrase stanza
])
def test_wrong_kind_or_identity(root, cred, text):
    d = PackageStore(root).unlock("keyed.mdq.age", cred)
    assert d.code == "MDQ_SECURITY_DENIED" and text in d.message


def test_a_malformed_identity_mdq_refuses_is_a_clean_error(root):
    d = PackageStore(root).unlock("keyed.mdq.age", Credential(identities=("AGE-SECRET-KEY-1" + "Q" * 58,)))
    assert d.code == "MDQ_READER_BAD_KEY" and d.hint == KEY_REJECTED_HINT


def test_a_package_that_is_not_encrypted_keeps_no_key(root):
    store = PackageStore(root)
    p = store.unlock("open.mdq", Credential(passphrase=PASS))
    assert isinstance(p, Package) and not p.encrypted
    assert store.credential("open.mdq") is None


def test_lock_forgets_the_key_and_the_contents(root):
    store = PackageStore(root)
    store.unlock("secret.mdq.age", Credential(passphrase=PASS))
    assert store.lock("secret.mdq.age") is True
    assert store.credential("secret.mdq.age") is None
    assert store._cache == {}
    assert compile_document(store, "secret.mdq.age")[1].diagnostics[0].hint == ENCRYPTED_HINT
    assert store.lock("secret.mdq.age") is False


# --- the API -----------------------------------------------------------------------------------------------------


def unlock(c, **body):
    return c.post("/api/unlock", json={"path": "secret.mdq.age", **body}).json()


def test_locked_package_in_the_api(root):
    c = client(root, None)
    r = c.post("/api/render", json={"path": "secret.mdq.age"}).json()
    assert r["needs_key"] is True and r["html"] == ""
    assert r["package"]["state"] == "locked" and r["package"]["encrypted"] is True and r["package"]["files"] == []
    assert "Quarterly" not in str(r)
    # nothing of it is served while locked
    assert c.get("/doc/secret.mdq.age/assets/chart.png").status_code == 404
    src = c.post("/api/source", json={"path": "secret.mdq.age/document.md"}).json()
    assert src["text"] is None and src["diagnostics"][0]["code"] == "MDQ_SECURITY_DENIED"
    assert client(root, None).post("/api/render", json={"path": "open.mdq"}).json()["needs_key"] is False


def test_unlock_and_lock_through_the_api(tmp_path, root):
    user = UserPolicy(tmp_path / "user")
    c = client(root, None, user, clock=lambda: NOW)
    wrong = unlock(c, passphrase="wrong")
    assert wrong["unlocked"] is False and wrong["diagnostics"][0]["hint"] == KEY_REJECTED_HINT
    ok = unlock(c, passphrase=PASS)
    assert ok == {"path": "secret.mdq.age", "unlocked": True, "diagnostics": []}
    r = c.post("/api/render", json={"path": "secret.mdq.age/sections/team.md"}).json()
    assert r["needs_key"] is False and "Led by Ana." in r["html"]
    assert r["package"]["key"] == "passphrase" and r["package"]["state"] == "open"
    assert c.get("/doc/secret.mdq.age/assets/chart.png").status_code == 200
    # another server (another launch) does not know the key
    assert client(root, None).post("/api/render", json={"path": "secret.mdq.age"}).json()["needs_key"] is True
    assert c.post("/api/lock", json={"path": "secret.mdq.age/document.md"}).json() == {
        "path": "secret.mdq.age", "locked": True}
    assert c.post("/api/render", json={"path": "secret.mdq.age"}).json()["needs_key"] is True
    # the audit log says what happened, never the key
    events = [(r["event"], r.get("key"), r.get("ok")) for r in reversed(c.get("/api/audit").json()["records"])]
    assert events == [("unlock", "passphrase", False), ("unlock", "passphrase", True), ("lock", None, None)]
    logged = (tmp_path / "user" / "audit.jsonl").read_text()
    assert PASS not in logged and "wrong" not in logged


def test_unlock_with_an_identity_through_the_api(root):
    c = client(root, None)
    a = c.post("/api/unlock", json={"path": "keyed.mdq.age", "identity": f"# my key\n{IDENTITY}\n"}).json()
    assert a["unlocked"] is True
    assert c.post("/api/render", json={"path": "keyed.mdq.age"}).json()["package"]["key"] == "identity"


@pytest.mark.parametrize("body,code", [
    ({"passphrase": PASS, "identity": str(IDENTITY)}, "MDQ_READER_BAD_KEY"),
    ({}, "MDQ_READER_BAD_KEY"),
    ({"identity": "not a key"}, "MDQ_READER_BAD_KEY"),
])
def test_unlock_refusals(root, body, code):
    a = unlock(client(root, None), **body)
    assert a["unlocked"] is False and a["diagnostics"][0]["code"] == code
    assert str(IDENTITY) not in str(a) and PASS not in str(a)


def test_a_bad_request_never_echoes_the_key(root):
    r = client(root, None).post("/api/unlock", json={"path": "secret.mdq.age", "passphrase": PASS * 100})
    assert r.status_code == 422
    assert PASS not in r.text and r.json()["error"]["code"] == "MDQ_READER_BAD_REQUEST"


def test_unlock_outside_a_package_is_404(root):
    c = client(root, None)
    assert c.post("/api/unlock", json={"path": "nothing.md", "passphrase": PASS}).status_code == 404
    assert c.post("/api/lock", json={"path": "nothing.md"}).status_code == 404


def test_unlocking_a_plain_package_changes_nothing(root):
    a = client(root, None).post("/api/unlock", json={"path": "open.mdq", "passphrase": PASS}).json()
    assert a["unlocked"] is False and a["diagnostics"] == []


# --- the page ----------------------------------------------------------------------------------------------------

playwright_api = pytest.importorskip("playwright.sync_api")
expect = playwright_api.expect


@pytest.mark.browser
def test_unlock_in_the_page(serve5, open_page, tmp_path):  # noqa: F811
    root = tmp_path / "s"
    shutil.copytree(SAMPLES / "10-packages", root)
    w = open_page(serve5(root, "secret.mdq.age"))
    p = w.page
    expect(p.locator(".mdqr-needs-key")).to_contain_text("This package is encrypted")
    expect(p.locator("#mdqr-problems")).to_be_hidden()  # the missing key is a card, not an error
    form = p.locator(".mdqr-unlock")
    expect(form.locator(".passphrase")).to_be_focused()
    form.locator(".passphrase").fill("wrong")
    form.get_by_role("button", name="Unlock").click()
    expect(form.locator(".mdqr-unlock-note")).to_contain_text("Not unlocked")
    expect(form.locator(".mdqr-unlock-note")).to_contain_text("passphrase does not match")
    expect(form.locator(".passphrase")).to_have_value("")  # the page keeps no copy of what was typed
    form.locator(".passphrase").fill("harbour cafe")
    form.get_by_role("button", name="Unlock").click()
    expect(p.locator("#mdqr-document h1")).to_have_text("Harbour cafe pay review")
    expect(p.locator("#mdqr-path")).to_have_text("secret.mdq.age/pay.md")
    expect(p.locator(".mdqr-manifest")).to_contain_text("yes (age)")
    p.locator(".mdqr-lock").get_by_role("button", name="Lock").click()
    expect(p.locator(".mdqr-needs-key")).to_be_visible()
    assert "harbour cafe" not in p.evaluate("() => JSON.stringify(sessionStorage) + JSON.stringify(localStorage)")
    assert w.errors == [] and w.foreign == [] and w.dialogs == []
