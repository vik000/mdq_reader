"""Shared helpers for the R5 tests: an API client and a real server with the R5 options (the user's policy folder,
a fixed clock, a scripted transport), and a fake transport that never touches the network."""
from __future__ import annotations

import copy
import threading
import time
from pathlib import Path

import pytest
import uvicorn
from fastapi.testclient import TestClient

from mdq_reader.api.app import create_app
from mdq_reader.api.security import Guard, new_token
from mdq_reader.cli import bind_loopback
from mdq_reader.host.policy import UserPolicy

SAMPLES = Path(__file__).parents[1] / "samples"
TOKEN = "r" * 43
NOW = "2026-12-12T10:00:00Z"
PUBLIC_IP = "93.184.216.34"


def client(root: Path, entry: str | None, user: UserPolicy | None = None, **options) -> TestClient:
    app = create_app(root, entry, Guard(8765, TOKEN), user=user, **options)
    return TestClient(app, base_url="http://127.0.0.1:8765", headers={"X-MDQ-Token": TOKEN})


class FakeTransport:
    """mdq's transport contract (dict in, dict out) answered from `routes` {url: body bytes | response dict |
    exception}. Every call is recorded. DNS answers a public address unless `dns` says otherwise."""

    def __init__(self, routes: dict | None = None, dns: dict | None = None):
        self.routes = dict(routes or {})
        self.dns = dict(dns or {})
        self.calls: list[dict] = []

    @property
    def gets(self) -> list[dict]:
        return [c for c in self.calls if c["op"] == "get"]

    def __call__(self, req: dict) -> dict:
        self.calls.append(copy.deepcopy(req))
        if req["op"] == "resolve":
            return {"addresses": list(self.dns.get(req["host"], [PUBLIC_IP]))}
        r = self.routes.get(req["url"])
        if r is None:
            raise ConnectionError("no route")
        if isinstance(r, BaseException):
            raise r
        if isinstance(r, bytes):
            r = {"status": 200, "headers": {}, "body": r}
        r = dict(r)
        r.setdefault("peer", req["address"])
        return r


class NoNetwork:
    """A transport that fails the test if it is ever called."""

    def __init__(self):
        self.calls: list[dict] = []

    def __call__(self, req: dict) -> dict:
        self.calls.append(req)
        raise AssertionError(f"the network was used: {req['op']}")


class Served:
    """A real uvicorn server with the R5 options, like R1.6's fixture."""

    def __init__(self, root: Path, entry: str | None, **options):
        self.sock = bind_loopback()
        self.port = self.sock.getsockname()[1]
        self.token = new_token()
        self.base = f"http://127.0.0.1:{self.port}"
        self.url = f"{self.base}/#t={self.token}"
        app = create_app(root, entry, Guard(self.port, self.token), **options)
        self.server = uvicorn.Server(uvicorn.Config(app, log_level="warning", server_header=False))
        self.thread = threading.Thread(target=self.server.run, kwargs={"sockets": [self.sock]}, daemon=True)
        self.thread.start()
        for _ in range(200):
            if self.server.started:
                return
            time.sleep(0.02)
        raise RuntimeError("server did not start")

    def stop(self) -> None:
        self.server.should_exit = True
        self.thread.join(timeout=5)


@pytest.fixture
def serve5():
    """`serve5(root, entry, **create_app options)` starts a real server; all are stopped after the test."""
    started: list[Served] = []

    def start(root: Path, entry: str | None, **options) -> Served:
        s = Served(root, entry, **options)
        started.append(s)
        return s

    yield start
    for s in started:
        s.stop()
