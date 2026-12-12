"""The reader's HTTP API and page (R1.3, R1.4). One contract: a document path in, `{html, diagnostics}` out.

The frontend reaches it only through `static/api.js`, so the Tauri port (R7) swaps HTTP for `invoke` in one
file and keeps this contract.

Routes:
- `GET /` the page, `GET /static/...` its files (no token: they hold no document data).
- `POST /api/render`, `POST /api/source`, `GET /api/tree`, `GET /api/health` (token required).
- `GET /doc/<path>` image files under the root, so documents can show their pictures (an <img> cannot send the
  token header; see DECISIONS.md R1.4).
"""
from __future__ import annotations

import posixpath
from dataclasses import asdict
from importlib.resources import files
from pathlib import Path
from typing import Annotated, Literal
from urllib.parse import quote

from fastapi import FastAPI, HTTPException, Response
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field, StrictBool, StringConstraints

from mdq_reader import __version__
from mdq_reader.api.security import Guard
from mdq_reader.check import Checker
from mdq_reader.host.diagnostics import Diagnostic
from mdq_reader.host.mdq_adapter import RICH_PROFILE, compile_file, rich_profile_supported, unit_catalogue_version
from mdq_reader.host.project import SourceError, default_entry, list_documents, read_source
from mdq_reader.host.rates import choose_valuation, load_rates
from mdq_reader.render.html import render

__all__ = ["IMAGE_TYPES", "RenderRequest", "SourceRequest", "create_app"]

STATIC_DIR = Path(str(files("mdq_reader") / "static"))

# Only these are served from the document root, so /doc/ cannot be used to read documents, data or keys.
IMAGE_TYPES = {
    ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".gif": "image/gif",
    ".webp": "image/webp", ".avif": "image/avif", ".svg": "image/svg+xml",
}

# A document's image is shown inside <img>, where scripts never run. If someone opens it directly (an SVG can
# hold scripts), `sandbox` and `default-src 'none'` still stop anything from running or loading.
_FILE_HEADERS = {"Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; sandbox"}


class SourceRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    path: str  # root-relative, `/`-separated


class RenderRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # Root-relative, `/`-separated. Omitted: the document the server was launched with (if any).
    path: str | None = None
    # "rich" (R3): MDQ's rich constructs rendered as such; "plain": mdq's plain-Markdown fallbacks.
    mode: Literal["rich", "plain"] = "rich"
    # R4: values for the document's host-supplied variables, always as text (numbers are typed as exact decimals
    # by the adapter, never parsed as floats); "" = not supplied.
    inputs: dict[str, Annotated[str, StringConstraints(max_length=10_000)]] = Field(default_factory=dict,
                                                                                    max_length=200)
    # Valuation time for currency conversions; None = the latest observation in .mdq-reader/rates.json.
    valuation: Annotated[str, StringConstraints(max_length=64)] | None = None
    # Keep the ```calc blocks' source in the document (calc source toggle, R4.5).
    show_calc: StrictBool = False


def _image_base(doc_path: str) -> str:
    """The /doc/ URL of the folder holding `doc_path`, ending in `/`."""
    folder = posixpath.dirname(posixpath.normpath(doc_path)).strip("/")
    return "/doc/" + (quote(folder) + "/" if folder and folder != "." else "")


def _inside(root: Path, rel: str) -> bool:
    """True if root-relative `rel` resolves (symlinks and `..` followed) to a place under `root`."""
    return (root / rel).resolve().is_relative_to(root)


def create_app(root: Path, entry: str | None, guard: Guard) -> FastAPI:
    """An app serving documents under `root`; `entry` is the launch document (root-relative), or None when a
    folder was opened that has no index document (the page then asks the user to pick one)."""
    root = Path(root).resolve()
    if not root.is_dir():
        raise ValueError(f"root is not a directory: {root}")

    # No /docs, /redoc or /openapi.json: nothing is exposed beyond the routes below.
    app = FastAPI(title="mdq-reader", docs_url=None, redoc_url=None, openapi_url=None)
    app.middleware("http")(guard.middleware)
    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

    @app.get("/", include_in_schema=False)
    def index() -> FileResponse:
        return FileResponse(STATIC_DIR / "index.html", media_type="text/html")

    @app.get("/favicon.ico", include_in_schema=False)
    def favicon() -> Response:
        return Response(status_code=204)  # no icon yet; answers the browser's automatic request quietly

    @app.get("/api/health")
    def health() -> dict[str, object]:
        return {"ok": True, "version": __version__, "entry": entry, "rich_profile": rich_profile_supported(),
                "unit_catalogue": unit_catalogue_version()}

    @app.post("/api/render")
    def render_document(req: RenderRequest) -> dict[str, object]:
        result = _render_document(req)
        # `mode` as asked; `rich_profile`: mdq kept the rich constructs (False: this mdq has no `rich` profile, or
        # plain mode), so the page can say why callouts and details look plain.
        return {**result, "mode": req.mode, "rich_profile": result.pop("profile", None) == RICH_PROFILE}

    def _render_document(req: RenderRequest) -> dict[str, object]:
        rich = req.mode == "rich"
        path = entry if req.path is None else req.path
        if path is not None and (path == "" or path.endswith("/")):
            # A link to a folder (`guides/`) opens its index document.
            folder = path.strip("/")
            index = default_entry(root, folder) if (root / folder).is_dir() and _inside(root, folder) else None
            if index is None:
                return {"path": path, "html": "", "diagnostics": [asdict(Diagnostic(
                    "MDQ_READER_NO_INDEX", "this folder has no index document (index.mdq, index.md, README.md...)",
                    path=path))]}
            path = index
        if path is None:
            return {"path": None, "html": "", "diagnostics": []}
        # R4: exchange rates are read fresh for every render (the file may have changed), like the documents.
        rates = load_rates(root)
        valuation, valuation_problem = choose_valuation(rates, req.valuation)
        notes = tuple(d for d in (rates.problem, valuation_problem) if d is not None)
        outcome = compile_file(root, path, rich=rich, inputs=req.inputs, observations=rates.observations,
                               valuation=valuation.value, show_calc=req.show_calc)  # mdq confines it to `root`
        data = {
            "data": None if outcome.data is None else asdict(outcome.data),
            "inputs": [asdict(i) for i in outcome.inputs],
            # R4.8: inputs the document still needs before it can be shown (not a failure of the document)
            "needs_inputs": list(outcome.needs_inputs),
            "valuation": {"value": valuation.value, "default": valuation.is_default, "choices": list(valuation.choices),
                          "observations": len(rates.observations)},
            "unit_catalogue": unit_catalogue_version(),
            "show_calc": req.show_calc,
        }
        if outcome.markdown is None:
            return {"path": path, "html": "", "diagnostics": [asdict(d) for d in (*outcome.diagnostics, *notes)],
                    "profile": outcome.profile, **data}
        calc = outcome.data.calc if outcome.data is not None and req.show_calc else ()
        html = render(outcome.markdown, document=path, rich=rich, calc=calc)
        # Links and images that go nowhere become warnings (R2.5). A new Checker per request: files change.
        warnings = Checker(root).check(path, outcome.markdown)
        return {"path": path, "html": html,
                "diagnostics": [asdict(d) for d in (*outcome.diagnostics, *notes, *warnings)],
                "profile": outcome.profile, **data}

    @app.post("/api/source")
    def source(req: SourceRequest) -> dict[str, object]:
        """The text of a document or data file, for the source view. Problems are data, like /api/render."""
        try:
            src = read_source(root, req.path)
        except SourceError as e:
            return {"path": req.path, "text": None, "truncated": False,
                    "diagnostics": [asdict(Diagnostic(e.code, str(e), path=req.path))]}
        return {"path": src.path, "text": src.text, "truncated": src.truncated, "diagnostics": []}

    @app.get("/api/tree")
    def tree() -> dict[str, object]:
        listing = list_documents(root)
        return {
            "root": root.name,
            "entries": [asdict(e) for e in listing.entries],
            "truncated": listing.truncated,
        }

    @app.get("/doc/{path:path}", include_in_schema=False)
    def document_file(path: str) -> FileResponse:
        media_type = IMAGE_TYPES.get(Path(path).suffix.lower())
        # resolve() follows symlinks and `..`, so the check below sees where the file really is.
        target = (root / path).resolve()
        if media_type is None or not _inside(root, path) or not target.is_file():
            raise HTTPException(status_code=404)
        return FileResponse(target, media_type=media_type, headers=_FILE_HEADERS)

    return app
