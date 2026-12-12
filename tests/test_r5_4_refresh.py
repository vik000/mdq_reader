"""R5.4: Refresh is the only action that uses the network, and only for an approved document. mdq's resolver
decides everything (policy, DNS answers, pinned address, limits, types); the reader supplies the trusted layers and an
HTTPS transport that connects to exactly the address mdq picked. All or nothing: a failed value records nothing."""
import http.server
import json
import os
import shutil
import ssl
import subprocess
import threading
import time
from decimal import Decimal

import pytest

from mdq_reader.host.policy import Settings, UserPolicy
from mdq_reader.host.snapshots import load_snapshot
from mdq_reader.host.transport import HttpsTransport, TransportFailed
from r5_helpers import NOW, PUBLIC_IP, FakeTransport, NoNetwork, client, serve5  # noqa: F401

PRICE = "https://api.example.org/price"
RATE = "https://data.example.net/r"


def project(tmp_path, front=""):
    root = tmp_path / "p"
    root.mkdir(exist_ok=True)
    (root / "d.mdq").write_text(
        "---\nvariables:\n  price:\n    type: number\n    unit: USD\n    source:\n      kind: http\n"
        f"      url: {PRICE}\n      format: json\n      select: /p\n"
        f"  rate:\n    type: number\n    source:\n      kind: http\n      url: {RATE}\n      format: text\n"
        f"{front}---\nPrice {{{{price}}}} at {{{{rate}}}}\n")
    return root


ON = Settings("on")


def setup(tmp_path, transport, *, approve=True, settings=ON, front=""):
    root = project(tmp_path, front)
    user = UserPolicy(tmp_path / "user")
    user.save(settings)
    c = client(root, "d.mdq", user, clock=lambda: NOW, transport=transport)
    if approve:
        assert c.post("/api/permission", json={"path": "d.mdq", "allow": True}).json()["changed"]
    return root, c


OK = {PRICE: b'{"p": 187.250000000000000000000000001}', RATE: b"1.0842\n"}


def test_refresh_records_and_replays(tmp_path):
    t = FakeTransport(OK)
    root, c = setup(tmp_path, t)
    before = c.post("/api/render", json={}).json()
    assert before["needs_refresh"] == ["price", "rate"] and t.calls == []  # opening fetched nothing
    a = c.post("/api/refresh", json={"path": "d.mdq"}).json()
    assert a["refreshed"] is True and a["snapshot"] == ".mdq-reader/snapshots/d.mdq.json" and a["diagnostics"] == []
    assert a["fetched"] == [{"name": "price", "host": "api.example.org", "ok": True, "code": None},
                            {"name": "rate", "host": "data.example.net", "ok": True, "code": None}]
    gets = t.gets
    assert [g["url"] for g in gets] == [PRICE, RATE] and all(g["address"] == PUBLIC_IP for g in gets)
    assert gets[0]["headers"] == {"User-Agent": "mdq-reader/0.1.0"} and gets[0]["timeout_ms"] == 10_000
    assert gets[0]["max_bytes"] == 1048576
    s = load_snapshot(root, "d.mdq")
    assert s.refreshed_at == NOW and [e["value"] for e in s.entries] == [Decimal("187.250000000000000000000000001"),
                                                                          Decimal("1.0842")]
    after = c.post("/api/render", json={}).json()
    assert "Price 187.250000000000000000000000001 USD at 1.0842" in after["html"]
    assert [x["status"] for x in after["sources"]["declared"]] == ["recorded", "recorded"]
    n = len(t.calls)
    c.post("/api/render", json={})
    assert len(t.calls) == n  # opening again replays, never fetches


@pytest.mark.parametrize("approve,settings", [(False, Settings("on")), (True, Settings("off")), (False, Settings())])
def test_nothing_is_fetched_without_network_and_approval(tmp_path, approve, settings):
    t = NoNetwork()
    root, c = setup(tmp_path, t, approve=approve and settings.network == "on", settings=settings)
    if approve:
        UserPolicy(tmp_path / "user").save(settings)  # approved earlier, network switched off since
    a = c.post("/api/refresh", json={"path": "d.mdq"}).json()
    assert a["refreshed"] is False and a["diagnostics"][0]["code"] == "MDQ_READER_NOT_APPROVED"
    assert t.calls == [] and not (root / ".mdq-reader").exists()


def test_document_switching_the_network_off_is_never_fetched(tmp_path):
    t = NoNetwork()
    root = project(tmp_path, "security:\n  network: none\n")
    user = UserPolicy(tmp_path / "user")
    user.save(Settings("on", ("api.example.org", "data.example.net")))  # trusted for every document
    c = client(root, "d.mdq", user, transport=t)
    assert c.post("/api/refresh", json={"path": "d.mdq"}).json()["permission"]["state"] == "document_off"
    assert t.calls == []


@pytest.mark.security
@pytest.mark.parametrize("dns", [["10.0.0.7"], ["127.0.0.1"], ["169.254.169.254"], [PUBLIC_IP, "192.168.1.1"]])
def test_mdq_refuses_private_addresses_even_when_approved(tmp_path, dns):
    t = FakeTransport(OK, dns={"api.example.org": dns})
    root, c = setup(tmp_path, t)
    a = c.post("/api/refresh", json={"path": "d.mdq"}).json()
    assert a["refreshed"] is False and a["fetched"][0] == {"name": "price", "host": "api.example.org", "ok": False,
                                                           "code": "MDQ_SECURITY_DENIED"}
    assert [g["url"] for g in t.gets] == [RATE]  # the private one was never asked for
    assert not (root / ".mdq-reader").exists()


@pytest.mark.parametrize("reply,code", [
    ({"status": 500, "headers": {}, "body": b""}, "MDQ_SOURCE_FETCH_FAILED"),
    ({"status": 302, "headers": {"location": "https://api.example.org/elsewhere"}, "body": b""},
     "MDQ_SECURITY_DENIED"),  # the reader's policy allows no redirect
    (b'{"p": "not a number"}', "MDQ_SOURCE_TYPE_ERROR"),
    (b'{"q": 1}', "MDQ_SOURCE_UNRESOLVED"),
    (b"x" * 2000, "MDQ_SOURCE_FETCH_FAILED"),
    (ConnectionResetError("secret detail https://api.example.org"), "MDQ_SOURCE_FETCH_FAILED"),
])
def test_a_failed_value_records_nothing(tmp_path, reply, code):
    t = FakeTransport({**OK, PRICE: reply})
    root, c = setup(tmp_path, t, settings=Settings("on", max_bytes=1000))
    from mdq_reader.host.snapshots import save_snapshot
    old = [{"name": "rate", "type": "number", "value": Decimal(1), "unit": None, "retrieved_at": "2026-01-01T00:00:00Z",
            "source": {"kind": "http", "named": None, "origin": "https://data.example.net:443", "key": "b" * 64}}]
    save_snapshot(root, "d.mdq", old, "2026-01-01T00:00:00Z")
    a = c.post("/api/refresh", json={"path": "d.mdq"}).json()
    assert a["refreshed"] is False and a["fetched"][0]["code"] == code and a["fetched"][1]["ok"] is True
    assert "secret detail" not in json.dumps(a) and "elsewhere" not in json.dumps(a)
    assert load_snapshot(root, "d.mdq").refreshed_at == "2026-01-01T00:00:00Z"  # untouched
    assert len([g for g in t.gets if g["url"] == PRICE]) == 1  # no redirect followed


def test_limits_come_from_the_settings(tmp_path):
    t = FakeTransport(OK)
    _, c = setup(tmp_path, t, settings=Settings("on", timeout=3, max_bytes=5000))
    c.post("/api/refresh", json={"path": "d.mdq"})
    assert {(g["timeout_ms"], g["max_bytes"]) for g in t.gets} == {(3000, 5000)}


@pytest.mark.security
def test_refresh_refuses_to_write_through_a_link(tmp_path):
    t = FakeTransport(OK)
    root, c = setup(tmp_path, t)
    outside = tmp_path / "outside"
    outside.mkdir()
    (root / ".mdq-reader").mkdir()
    os.symlink(outside, root / ".mdq-reader" / "snapshots")
    a = c.post("/api/refresh", json={"path": "d.mdq"}).json()
    assert a["refreshed"] is False and a["diagnostics"][0]["code"] == "MDQ_READER_SNAPSHOT_NOT_WRITTEN"
    assert list(outside.iterdir()) == []


def test_refresh_needs_a_document_under_the_root_and_the_token(tmp_path):
    _, c = setup(tmp_path, NoNetwork(), approve=False)
    assert c.post("/api/refresh", json={"path": "../d.mdq"}).status_code == 404
    assert c.post("/api/refresh", json={"path": "d.mdq", "x": 1}).status_code == 422
    assert c.post("/api/refresh", json={"path": "d.mdq"}, headers={"X-MDQ-Token": "no"}).status_code == 401


def test_a_document_without_sources_has_nothing_to_refresh(tmp_path):
    (tmp_path / "plain.md").write_text("# Hi\n")
    a = client(tmp_path, "plain.md", transport=NoNetwork()).post("/api/refresh", json={"path": "plain.md"}).json()
    assert a["refreshed"] is False and a["permission"] is None and a["diagnostics"] == []


# --- the HTTPS transport against a real local TLS server --------------------------------------------------------


@pytest.fixture(scope="module")
def tls_server(tmp_path_factory):
    if shutil.which("openssl") is None:
        pytest.skip("openssl is needed to make a test certificate")
    d = tmp_path_factory.mktemp("tls")
    subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1", "-subj", "/CN=localhost",
                    "-addext", "subjectAltName=DNS:localhost", "-keyout", str(d / "k.pem"), "-out", str(d / "c.pem")],
                   check=True, capture_output=True)
    seen = []

    class Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            seen.append({"path": self.path, "headers": dict(self.headers)})
            if self.path == "/slow":
                time.sleep(1.5)
            if self.path == "/redirect":
                self.send_response(302)
                self.send_header("Location", "https://localhost/elsewhere")
                self.end_headers()
                return
            body = b"0123456789" * 100 if self.path == "/big" else b'{"p": 1.5}'
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(d / "c.pem", d / "k.pem")
    httpd.socket = ctx.wrap_socket(httpd.socket, server_side=True)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    client_ctx = ssl.create_default_context(cafile=str(d / "c.pem"))
    yield httpd.server_address[1], client_ctx, seen
    httpd.shutdown()


def req(port, path="/x", max_bytes=1_000_000, timeout_ms=5000, headers=None, address="127.0.0.1"):
    return {"op": "get", "url": f"https://localhost:{port}{path}", "address": address, "headers": headers or {},
            "timeout_ms": timeout_ms, "max_bytes": max_bytes}


def test_transport_gets_from_the_pinned_address(tls_server, monkeypatch):
    port, ctx, seen = tls_server
    monkeypatch.setenv("HTTPS_PROXY", "http://127.0.0.1:9")  # never used: the connection goes to the address
    looked_up = []
    t = HttpsTransport(context=ctx, resolver=lambda *a, **k: looked_up.append(a) or [])
    r = t(req(port, headers={"User-Agent": "mdq-reader/test"}))
    assert r["status"] == 200 and r["body"] == b'{"p": 1.5}' and r["peer"] == "127.0.0.1"
    assert r["headers"]["content-type"] == "application/json" and isinstance(r["elapsed_ms"], int)
    assert looked_up == []  # the name is never resolved again
    got = seen[-1]
    assert got["headers"]["User-Agent"] == "mdq-reader/test" and got["headers"]["Accept-Encoding"] == "identity"
    assert got["headers"]["Host"] == f"localhost:{port}"


def test_transport_reads_at_most_one_byte_too_many(tls_server):
    port, ctx, _ = tls_server
    assert len(HttpsTransport(context=ctx)(req(port, "/big", max_bytes=100))["body"]) == 101


def test_transport_does_not_follow_redirects(tls_server):
    port, ctx, seen = tls_server
    n = len(seen)
    r = HttpsTransport(context=ctx)(req(port, "/redirect"))
    assert r["status"] == 302 and r["headers"]["location"] == "https://localhost/elsewhere" and len(seen) == n + 1


def test_transport_checks_the_certificate(tls_server):
    port, _, _ = tls_server
    with pytest.raises(ssl.SSLError):
        HttpsTransport()(req(port))  # the system trust store does not know the test certificate
    other = ssl.create_default_context()
    with pytest.raises(ssl.SSLError):
        HttpsTransport(context=other)(req(port))


def test_transport_time_limit(tls_server):
    port, ctx, _ = tls_server
    with pytest.raises((TimeoutError, OSError, TransportFailed)):
        HttpsTransport(context=ctx)(req(port, "/slow", timeout_ms=300))


def test_transport_refuses_non_https_and_resolves_every_address():
    with pytest.raises(TransportFailed):
        HttpsTransport()({"op": "get", "url": "http://x.example/", "address": "1.2.3.4", "headers": {},
                          "timeout_ms": 10, "max_bytes": 1})
    import socket
    fake = [(socket.AF_INET, 1, 6, "", ("93.184.216.34", 443)), (socket.AF_INET6, 1, 6, "", ("2001:db8::1%en0", 443, 0, 0)),
            (socket.AF_INET, 1, 6, "", ("93.184.216.34", 443))]
    assert HttpsTransport(resolver=lambda *a, **k: fake)({"op": "resolve", "host": "x.example"}) == {
        "addresses": ["93.184.216.34", "2001:db8::1"]}


# --- the page ----------------------------------------------------------------------------------------------------

playwright_api = pytest.importorskip("playwright.sync_api")
expect = playwright_api.expect


@pytest.mark.browser
def test_refresh_in_the_page(serve5, open_page, tmp_path):  # noqa: F811
    root = project(tmp_path)
    user = UserPolicy(tmp_path / "user")
    user.save(Settings("on"))
    t = FakeTransport(OK)
    w = open_page(serve5(root, "d.mdq", user=user, clock=lambda: NOW, transport=t))
    p = w.page
    box = p.locator(".mdqr-permission")
    box.get_by_role("button", name="Allow for this document").click()
    expect(box).to_have_attribute("data-state", "approved")
    assert t.calls == []
    box.get_by_role("button", name="Refresh").click()
    expect(p.locator("#mdqr-document")).to_contain_text("Price 187.250000000000000000000000001 USD at 1.0842")
    expect(p.locator(".refresh-note")).to_contain_text("Fetched 2 values and recorded them in "
                                                       ".mdq-reader/snapshots/d.mdq.json.")
    expect(p.locator(".mdqr-sources")).to_contain_text(f"1.0842 · retrieved {NOW}")
    t.routes[RATE] = b"oops"
    p.locator(".mdqr-permission").get_by_role("button", name="Refresh").click()
    expect(p.locator(".refresh-note")).to_contain_text("Not recorded: rate (MDQ_SOURCE_TYPE_ERROR) failed")
    expect(p.locator("#mdqr-document")).to_contain_text("at 1.0842")  # the recorded values stay
    assert w.errors == [] and w.foreign == [] and w.dialogs == []
