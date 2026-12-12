"""R1.3: the local API renders documents and refuses anything that isn't this launch's own client."""
import socket
import threading
import time
from pathlib import Path

import httpx
import pytest
import uvicorn
from fastapi.testclient import TestClient

from mdq_reader.api.app import create_app
from mdq_reader.api.security import SECURITY_HEADERS, TOKEN_HEADER, Guard, new_token
from mdq_reader.cli import bind_loopback, main

SAMPLES = Path(__file__).parents[1] / "samples"
PORT = 8765
TOKEN = "test-token-0123456789"


@pytest.fixture
def client() -> TestClient:
    app = create_app(SAMPLES / "02-team-handbook", "handbook/handbook.mdq", Guard(PORT, TOKEN))
    return TestClient(app, base_url=f"http://127.0.0.1:{PORT}", headers={TOKEN_HEADER: TOKEN})


def render(client: TestClient, body: dict | None = None, **kw) -> httpx.Response:
    return client.post("/api/render", json={} if body is None else body, **kw)


# --- the contract ----------------------------------------------------------------------------------------


def test_render_launch_document(client):
    r = render(client)
    assert r.status_code == 200
    data = r.json()
    assert data["path"] == "handbook/handbook.mdq"
    assert '<h1 id="team-handbook">Team handbook</h1>' in data["html"]
    assert data["diagnostics"] == []


def test_render_another_document_under_the_root(client):
    data = render(client, {"path": "handbook/glossary.md"}).json()
    assert '<h1 id="glossary">Glossary</h1>' in data["html"]


def test_document_problems_are_data_not_http_errors(tmp_path):
    root = SAMPLES / "05-problems"
    c = TestClient(create_app(root, "bad-calc.mdq", Guard(PORT, TOKEN)), base_url=f"http://127.0.0.1:{PORT}")
    r = c.post("/api/render", json={}, headers={TOKEN_HEADER: TOKEN})
    assert r.status_code == 200
    assert r.json()["html"] == ""
    assert r.json()["diagnostics"] == [
        {"code": "MDQ_CALC_ERROR", "message": "cannot add money (EUR) and a quantity in kg",
         "path": "bad-calc.mdq", "line": 6, "column": 15, "severity": "error", "hint": None}
    ]


def test_html_is_sanitised(tmp_path):
    c = TestClient(create_app(SAMPLES / "05-problems", "hostile.md", Guard(PORT, TOKEN)),
                   base_url=f"http://127.0.0.1:{PORT}")
    html = c.post("/api/render", json={}, headers={TOKEN_HEADER: TOKEN}).json()["html"]
    assert "<script" not in html and "onerror" not in html and "nothing above ran" in html


def test_health(client):
    health = client.get("/api/health").json()
    assert health.pop("rich_profile") in (True, False)  # added in R3.1
    assert health.pop("unit_catalogue") == "0.1.0-draft"  # added in R4.1
    assert health == {"ok": True, "version": "0.1.0", "entry": "handbook/handbook.mdq"}


@pytest.mark.parametrize("body", [{"path": 3}, {"path": "a.md", "extra": 1}, []])
def test_bad_request_body(client, body):
    assert render(client, body).status_code == 422


def test_no_openapi_or_docs(client):
    for path in ("/docs", "/redoc", "/openapi.json"):
        assert client.get(path).status_code == 404


# --- confinement -----------------------------------------------------------------------------------------


@pytest.mark.security
@pytest.mark.parametrize("path", ["../01-trip-budget/trip.mdq", "/etc/passwd", "handbook/../../05-problems/hostile.md"])
def test_paths_outside_the_root_are_denied(client, path):
    data = render(client, {"path": path}).json()
    assert data["html"] == ""
    assert [d["code"] for d in data["diagnostics"]] == ["MDQ_SECURITY_DENIED"]


# --- the lock-down ---------------------------------------------------------------------------------------


@pytest.mark.security
@pytest.mark.parametrize("headers", [{}, {TOKEN_HEADER: ""}, {TOKEN_HEADER: TOKEN + "x"}, {TOKEN_HEADER: TOKEN[:-1]}])
def test_api_needs_the_token(headers):
    c = TestClient(create_app(SAMPLES / "01-trip-budget", "trip.mdq", Guard(PORT, TOKEN)),
                   base_url=f"http://127.0.0.1:{PORT}")
    for r in (c.post("/api/render", json={}, headers=headers), c.get("/api/health", headers=headers)):
        assert r.status_code == 401
        assert r.json()["error"]["code"] == "MDQ_READER_BAD_TOKEN"
        assert TOKEN not in r.text


@pytest.mark.security
@pytest.mark.parametrize(
    "host", ["evil.example", f"evil.example:{PORT}", "127.0.0.1", f"127.0.0.1:{PORT + 1}", f"0.0.0.0:{PORT}",
             f"[::1]:{PORT}", f"localhost.evil.example:{PORT}"],
)
def test_wrong_host_is_refused_before_the_token(client, host):
    # DNS rebinding: the attacker's page holds a valid-looking request but its own domain as Host.
    r = render(client, headers={"Host": host})
    assert r.status_code == 400
    assert r.json()["error"]["code"] == "MDQ_READER_BAD_HOST"


def test_localhost_is_accepted(client):
    assert render(client, headers={"Host": f"localhost:{PORT}"}).status_code == 200


@pytest.mark.security
@pytest.mark.parametrize("origin", ["https://evil.example", "null", f"http://127.0.0.1:{PORT + 1}"])
def test_cross_site_origin_is_refused(client, origin):
    r = render(client, headers={"Origin": origin})
    assert r.status_code == 403


def test_same_origin_is_accepted(client):
    assert render(client, headers={"Origin": f"http://127.0.0.1:{PORT}"}).status_code == 200


@pytest.mark.security
@pytest.mark.parametrize("path", ["/", "/api/health", "/nope"])
def test_security_headers_on_every_response(client, path):
    for r in (client.get(path), client.get(path, headers={"Host": "evil.example"})):
        for name, value in SECURITY_HEADERS.items():
            assert r.headers[name] == value


def test_tokens_are_random_and_long():
    tokens = {new_token() for _ in range(100)}
    assert len(tokens) == 100 and all(len(t) >= 43 for t in tokens)


def test_create_app_needs_a_folder(tmp_path):
    with pytest.raises(ValueError):
        create_app(tmp_path / "missing", "a.md", Guard(PORT, TOKEN))


# --- the real server (uvicorn on a loopback socket) ------------------------------------------------------


def test_bind_loopback_listens_on_127_0_0_1_only():
    sock = bind_loopback()
    try:
        host, port = sock.getsockname()
        assert host == "127.0.0.1" and port > 0
    finally:
        sock.close()


@pytest.mark.security
def test_real_server_end_to_end():
    sock = bind_loopback()
    port = sock.getsockname()[1]
    token = new_token()
    app = create_app(SAMPLES / "01-trip-budget", "trip.mdq", Guard(port, token))
    server = uvicorn.Server(uvicorn.Config(app, log_level="warning", server_header=False))
    thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
    thread.start()
    try:
        for _ in range(100):
            if server.started:
                break
            time.sleep(0.05)
        base = f"http://127.0.0.1:{port}"
        ok = httpx.post(f"{base}/api/render", json={}, headers={TOKEN_HEADER: token})
        assert ok.status_code == 200 and "3960 EUR" in ok.json()["html"]
        assert "server" not in ok.headers
        assert httpx.post(f"{base}/api/render", json={}).status_code == 401
        assert httpx.get(f"http://localhost:{port}/", headers={"Host": "attacker.example"}).status_code == 400
    finally:
        server.should_exit = True
        thread.join(timeout=5)


def test_serve_usage_errors(tmp_path, capsys):
    assert main(["serve", str(tmp_path / "a.md"), "--root", str(tmp_path / "missing")]) == 2
    assert main(["serve", str(SAMPLES / "01-trip-budget" / "trip.mdq"), "--root", str(tmp_path)]) == 2


def test_serve_port_in_use(capsys):
    taken = socket.socket()
    taken.bind(("127.0.0.1", 0))
    taken.listen()
    try:
        port = taken.getsockname()[1]
        assert main(["serve", str(SAMPLES / "01-trip-budget" / "trip.mdq"), "--port", str(port)]) == 2
        assert "cannot listen" in capsys.readouterr().err
    finally:
        taken.close()
