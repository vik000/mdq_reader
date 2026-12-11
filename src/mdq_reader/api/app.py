"""The reader's HTTP API (R1.3). One contract: a document path in, `{html, diagnostics}` out.

The frontend (R1.4) reaches it only through `api.js`, so the Tauri port (R7) swaps HTTP for `invoke` in one
file and keeps this contract.
"""
from __future__ import annotations

from dataclasses import asdict
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, ConfigDict

from mdq_reader import __version__
from mdq_reader.api.security import Guard
from mdq_reader.host.mdq_adapter import compile_file
from mdq_reader.render.html import render

__all__ = ["RenderRequest", "create_app"]


class RenderRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # Root-relative, `/`-separated. Omitted: the document the server was launched with.
    path: str | None = None


def create_app(root: Path, entry: str, guard: Guard) -> FastAPI:
    """An app serving documents under `root`; `entry` is the launch document (root-relative)."""
    root = Path(root).resolve()
    if not root.is_dir():
        raise ValueError(f"root is not a directory: {root}")

    # No /docs, /redoc or /openapi.json: nothing is exposed beyond the routes below.
    app = FastAPI(title="mdq-reader", docs_url=None, redoc_url=None, openapi_url=None)
    app.middleware("http")(guard.middleware)

    @app.get("/", response_class=PlainTextResponse)
    def index() -> str:
        return "mdq-reader is running. The page arrives in R1.4; for now use POST /api/render.\n"

    @app.get("/api/health")
    def health() -> dict[str, object]:
        return {"ok": True, "version": __version__, "entry": entry}

    @app.post("/api/render")
    def render_document(req: RenderRequest) -> dict[str, object]:
        path = entry if req.path is None else req.path
        outcome = compile_file(root, path)  # confinement to `root` is enforced by mdq
        return {
            "path": path,
            "html": render(outcome.markdown) if outcome.markdown is not None else "",
            "diagnostics": [asdict(d) for d in outcome.diagnostics],
        }

    return app
