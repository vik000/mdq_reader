# mdq_reader — Decisions, sacrifices, open questions

Per feature. Veto by editing or telling me.

## R1.0 Scaffold
**Decisions**
- Own repo; mdq is a dependency, never vendored.
- mdq declared as a uv git source pinned to a commit (`0b20746`) because no wheels are published. Local `../mdq`
  path override only when developing both repos at once. Switch to a version pin (`mdq==0.1.*`) once wheels exist.
- Python 3.11+ for the reader (mdq itself supports 3.9+ through its abi3 wheel).
- uv + hatchling, `src/` layout, pytest, ruff.
- The `mdq-reader` console script is added in R1.5, when `cli.py` exists.

**Open**
- mdq compile is fail-fast (first error only, no warnings, no severity or end span): the R1 problems list shows at
  most one entry. Library follow-up for F24: a collected diagnostics list.

## R1.1 mdq adapter
**Decisions**
- `compile_file(root, path) -> Outcome(markdown, diagnostics)`. Document problems never raise; only programming
  errors do (root not a directory: ValueError; path not str/PurePath: TypeError).
- Only `mdq.MdqError` is caught. Any other exception is a bug and surfaces as a traceback.
- Confinement is mdq's (`DirectoryFS`): absolute paths, `..` escapes and symlinks out of the root are
  MDQ_SECURITY_DENIED. The adapter adds no path logic of its own.
- Profile `gfm`: keeps tables, task lists and `$maths$` as written for the renderer.
- mdq's default limits are used; the reader does not tune them yet.
- `Diagnostic.severity` is always `"error"` (mdq is fail-fast); the field is kept for warnings later.
- A test fails if any module other than `host/mdq_adapter.py` imports `mdq`.

**Open**
- Missing files and confinement errors carry no line/column; the problems list shows them file-only.

## R1.2 Render adapter and `mdq-reader render`
**Decisions**
- `render(markdown) -> str`: markdown-it-py `gfm-like` (tables, strikethrough, autolinks via linkify-it-py) plus the
  tasklists, footnote and anchors plugins from mdit-py-plugins, then nh3 with an explicit allowlist (nh3's
  defaults plus `input`, `section`, `id` on headings/`a`/`li`/`sup`, `text-align` on table cells, and the
  plugins' classes only).
- Raw HTML is enabled in markdown-it (CommonMark allows it) because nh3 runs on every render; nothing reaches a
  browser without it.
- Every `<input>` is forced to a disabled checkbox (only task lists need inputs).
- `<img src>` must be a relative path: remote, protocol-relative and `data:` sources are dropped, so viewing a
  document never fetches anything.
- Heading ids are not prefixed, so mdq's `[[toc]]` links (`#first-week`) work. The page runs no scripts of its
  own yet, so DOM clobbering through ids is not a risk; revisit in R1.4.
- `mdq-reader render FILE [--root DIR] [-o OUT] [--open]` writes a standalone page: CSP meta tag with no scripts
  and images only from `file:`; `<base href>` = the root, so relative images work wherever the page is written;
  a Problems box; diagnostics also on stderr as `path:line:col: CODE: message`. Exit 0 ok, 1 problems, 2 usage.
- The `mdq-reader` console script is introduced here instead of R1.5, so documents can be checked by hand early.
- `samples/05-problems/`: hostile HTML plus one file per error class (undefined variable, calc, missing import,
  escape, bad UTF-8).

**Sacrifices**
- Maths stays as `$...$` text and callouts as bold labels (mdq's fallbacks) until R3.
- A password input in a document becomes a disabled checkbox rather than disappearing.

**Open**
- Heading slugs come from mdit-py-plugins, not mdq. They agree on the samples; non-ASCII or duplicate headings
  may differ. Better: mdq exposes its heading ids (library follow-up). *Resolved in R2.3.*

## R1.3 Locked-down local server and `mdq-reader serve`
**Decisions**
- Contract: `POST /api/render {"path": optional}` -> `{"path", "html", "diagnostics": [...]}`. Omitted path = the
  launch document. Document problems are data (HTTP 200 with diagnostics), not HTTP errors. `GET /api/health`.
- Any document under the launch root can be requested (R2 needs it); confinement stays mdq's `DirectoryFS`.
- Checks on every request, in order: Host must be `127.0.0.1:<port>` or `localhost:<port>` (400, DNS
  rebinding); an `Origin` header, if sent, must be this server's (403); `/api/*` needs `X-MDQ-Token` (401,
  constant-time compare). Refusals are JSON `{"error": {code, message}}` with `MDQ_READER_*` codes.
- Security headers on every response, refusals included: CSP `default-src 'none'` plus `'self'` for scripts,
  styles, images and fetch; nosniff; no-referrer; no-store; CORP same-origin. No `Server` header.
- No OpenAPI, /docs or /redoc routes.
- `serve` binds its own socket on 127.0.0.1 (port 0 = any free port) before starting uvicorn, so the real port
  is known for the Host check; there is no option to listen on other interfaces. The token (256 bits) is
  printed to the terminal with a ready-made curl command.
- `GET /` is a plain-text placeholder until the page lands in R1.4; it needs no token because it holds no data.

**Open**
- `[::1]` (IPv6 loopback) is not accepted as Host; the server only listens on IPv4 127.0.0.1.
- Starlette warns that its TestClient's use of httpx is deprecated; harmless for now.

## The `mdq-reader` command is a dev-only tool (decided 2026-12-11)
- The reader has no CLI as a product. `mdq-reader render|serve` (R1.2, R1.3) stay as a development tool for
  testing by hand and are labelled as such in the help text, README and CLAUDE.md.
- R1.5 becomes a dev launcher (start the server, open the page); Tauri replaces it in R7.
- Nothing in host/, render/, api/ or static/ may depend on `cli.py`.

## R1.4 Browser page
**Decisions**
- Plain HTML, CSS and ES modules in `static/`: `index.html`, `app.css`, `api.js` (the only module that calls the
  backend), `main.js` (view, problems list, Reload button and the `R` key; keeps the scroll position on reload).
- The token reaches the page as `/#t=TOKEN` (a fragment is never sent to the server, so it stays out of logs).
  `api.js` keeps it in `sessionStorage` for that tab and removes it from the address bar.
- Document HTML is inserted with `innerHTML` (sanitised by nh3 on the server; the CSP forbids inline scripts
  too). Diagnostics are inserted as text only. The page's own elements are looked up once, before any document
  HTML exists, and use an `mdqr-` id prefix, so ids inside a document cannot shadow them.
- Images: `render(markdown, image_base=...)` rewrites relative image sources to `/doc/<folder of the document>/...`.
  `GET /doc/<path>` serves only image types (png, jpg, gif, webp, avif, svg) from under the root, resolving
  symlinks and `..` first, with `CSP: default-src 'none'; sandbox` so an SVG opened directly cannot run scripts.
  It needs no token because an `<img>` cannot send one; the Host check and `Cross-Origin-Resource-Policy:
  same-origin` still apply, so other sites cannot embed or read them.
- The CSP gains `style-src-attr 'unsafe-inline'` so table alignment (`style="text-align:..."`) shows; nh3 lets no
  other style property through.
- `serve` now prints the page address with the token (`open: http://127.0.0.1:PORT/#t=...`).
- `GET /favicon.ico` answers 204.

**Sacrifices**
- Links to other documents (`glossary.md#terms`) still navigate away to a 404; following them inside the reader
  is R2.
- Clicking a problem does not jump to the source yet (R2). *Done in R2.4.*

## R1.5 Dev launcher
**Decisions**
- `mdq-reader serve FILE [--root DIR] --open`: a background thread waits for uvicorn's `started` flag, then
  opens `http://127.0.0.1:PORT/#t=TOKEN` in the default browser (10 s timeout, then it gives up quietly).
- A flag on `serve` rather than a separate command: it stays inside the dev-only tool and Tauri replaces it.
- Default root (render and serve, when `--root` is not given): walk up from the file's folder and take the
  outermost folder holding a `.mdq.yaml`, never above the enclosing git repository or the home folder; with
  none, the file's folder. A document may read anything in its project, so the project folder is the natural
  root; the walk-up limits keep it from silently widening to a whole disk. `--root` always wins.
- Hint: when mdq reports MDQ_SECURITY_DENIED because a `..` path "leaves the root", the diagnostic carries a
  `hint` ("open its project folder instead (mdq-reader: --root DIR)"), shown in the page, the API and on stderr.
  Absolute paths and symlinks out of the root get no hint: a wider root would not be the fix.
- `Diagnostic` gains an optional `hint` field; the API's diagnostics now always include `"hint"` (null when
  none), so the R1.3 contract test was updated for the new key.

## R1.6 Gate (browser tests)
**Decisions**
- Playwright (Python, sync API) as a dev dependency; one test file runs every test in Chromium and WebKit.
  Browsers are installed once with `uv run playwright install chromium webkit`. A browser that is not
  installed is skipped with that hint; Chromium falls back to an installed Google Chrome.
- Tests start a real uvicorn server on a loopback socket per test (the same code path as `serve`).
- The page's CSP forbids `eval`, so tests wait with locators and `expect(...)`, never `wait_for_function`.
- A test fails on any console error, dialog, or request to a host other than the server (the hostile sample
  allows only the 404 of its `<img src="x">`).

**Open**
- WebKit was not run in the development container (its browser download is blocked there); the gate needs one
  run on macOS: `uv run playwright install webkit && uv run pytest -q -m browser`. Watch for: table alignment
  depends on CSP `style-src-attr`.

## R2 plan (decided 2026-12-12)
- Built unsupervised on the epic branch `r2`: one PR per feature into `r2`, merged once its tests pass, then one
  PR `r2` -> `main` for review.
- Features: R2.1 open a folder, R2.2 links between documents, R2.3 anchors and outline, R2.4 source view and
  jump-to-problem, R2.5 broken-link check, R2.6 gate. "Source-relative images" already work since R1.4 (mdq
  rebases image links of imported files to the entry; the reader resolves them against the document's folder);
  R2.2 tightens and tests them across folders.

## R2.1 Open a folder
**Decisions**
- `host/project.py`: `list_documents(root) -> Tree(entries, truncated)`. Documents are `.md` and `.mdq` (any
  case). Depth-first, folders first, case-insensitive order. Folders with no document are left out.
- Skipped: hidden entries (`.git`, `.mdq.yaml`, `.draft.md`), symbolic links (files and folders, so the list
  can neither leave the root nor loop), and `node_modules`, `__pycache__`, `target`, `venv`. Limits: 5,000
  documents (then `truncated: true`), 32 folder levels.
- `GET /api/tree` (token required) -> `{root: <folder name>, entries: [{path, kind: "dir" | "doc"}], truncated}`.
  Only names are listed; contents are read only when a document is rendered.
- `create_app(root, entry=None)`: a folder can be opened without a document. `POST /api/render {}` then answers
  `{"path": null, "html": "", "diagnostics": []}` and the page says "Pick a document from the files list".
- Index document, in order: `index.mdq`, `index.md`, `README.mdq`, `README.md`, `readme.md`.
- Dev tool: `mdq-reader serve FOLDER` opens the folder as the root (or `--root` around it) and shows its index
  document. `render` still takes one file.
- Page: a files list on the left (folders as `<details>`, documents as buttons), the open document marked with
  `aria-current`. Opening another document scrolls to the top; Reload keeps the position and refreshes the list.
  When several renders overlap, only the newest answer is shown.
- `samples/06-wiki`: a five-document project in three folders with wiki links, a section import, relative
  links with `..`, source-relative images, duplicate and accented headings, a block anchor and an external link.

**Sacrifices**
- The list is read once per page load and on Reload; new files on disk need a Reload (no file watching yet).
- Images, data files and other non-documents are not listed.
- Fixed a flaky R1.6 test (`test_multi_file_project_with_image_and_toc`): it read the image's width right after
  "Rendered" and failed about 1 run in 4 when the image had not loaded yet; it now waits for it.
- Feature branches are named `r2.<n>-<name>` (git cannot hold both a branch `r2` and branches `r2/...`).

## R2.2 Links between documents
**Decisions**
- `render/links.py`: `resolve(href, folder) -> Target(kind, path, fragment, url)`. mdq exports links relative to
  the compiled document (it rebases imported files' links), so relative links resolve against that document's
  folder; the result is root-relative. A leading `/` means the project root. Kinds and page URLs:
  `#x` kept; `.md`/`.mdq` -> `/view/<path>#x`; a folder (`guides/`) -> `/view/guides/` (its index document);
  images -> `/doc/<path>`; `http`, `https`, `mailto` kept; anything climbing above the root, any other scheme
  (`javascript:`, `file:`, `data:`), `//host`, backslashes and NUL -> href dropped (the text stays).
- `render(markdown, document=PATH)` applies it to every `<a href>` and `<img src>`, raw HTML included (it runs
  inside nh3's attribute filter, after sanitising). The API passes `document=path`. Without `document` (the
  standalone `mdq-reader render` page) links stay as written.
- Images now use the same resolver, so an image path climbing above the root is dropped instead of being turned
  into a URL outside `/doc/`.
- `/view/...` is not a server route: the page intercepts clicks on those links and renders the document through
  the API. The address bar stays `/` (+ `#anchor`), keeping the roadmap's "no URL routes" rule for Tauri.
- Browser Back/Forward move between documents: each history entry stores `{path, anchor}`
  (`pushState`/`replaceState`); in-page `#anchor` jumps record their document on `hashchange`.
- External links and `/doc/` images open in a new tab with `noopener,noreferrer`; middle-click on a document link
  is swallowed instead of opening a 404 tab.
- `POST /api/render {"path": "guides/"}` (or `""`) renders the folder's index document and answers with its real
  path; a folder with none, or outside the root, gives `MDQ_READER_NO_INDEX`.
- Sticky header: document elements with an id get `scroll-margin-top`, so a jump does not hide the heading.

**Sacrifices**
- Links to non-document, non-image files (`data/team.yaml`, `refs.bib`) lose their href until R2.4 can show them.
- Reloading the browser tab returns to the launch document (there are no URL routes to restore from).

## R2.3 Anchors and outline
**Decisions**
- Heading ids follow the MDQ spec's portable slug (`render/anchors.py`, a markdown-it core rule replacing
  mdit-py-plugins' anchors plugin): NFC, `str.casefold()`, keep letters/numbers/marks/`-`/`_`, runs of anything
  else -> `-`, trim, empty -> `section`; duplicates `-2`, `-3`; author block ids (`<a id>` in the exported
  Markdown) are reserved. This resolves the R1.2 open question: ids now match mdq's `[[toc]]` and
  `[[file#Heading]]` links, including accents, `ß`, Greek final sigma, CJK, ligatures and duplicates.
- Cross-checked, not assumed: a test compiles 17 awkward headings with mdq and compares its TOC links with the
  rendered ids. mdq's own `slugify` is only in `mdq._internal`, which the reader must not import.
- Heading text for the slug = text and code spans, image alt text, line breaks as spaces (what mdq strips to).
- Ids keep Unicode (`id="café-open-questions"`); links stay percent-encoded as mdq writes them; the page decodes
  before looking an id up.
- "On this page" panel under the files list: the document's h1-h3 as links to their anchors, built from the
  rendered headings (text only). Hidden when a document has fewer than two headings.

**Open**
- The slug uses Python's Unicode tables (`unicodedata`), mdq uses its own generated tables; a character new in
  one Unicode version but not the other could differ. Better: mdq exposes `slugify` publicly (library follow-up).

## R2.4 Source view and jump to a problem
**Decisions**
- `host/project.py: read_source(root, path) -> Source(path, text, truncated)`; `POST /api/source {"path"}` (token
  required) -> `{path, text, truncated, diagnostics}`. Problems are data (HTTP 200, `text: null`):
  `MDQ_READER_NOT_TEXT`, `MDQ_READER_NOT_FOUND`, `MDQ_READER_OUTSIDE_ROOT`.
- Only text types are shown: `.md .mdq .yaml .yml .json .bib .csv .tsv .txt .toml`, hidden ones included
  (`.mdq.yaml` problems must be viewable). Keys, archives and images are refused by suffix, before the disk is
  touched. Symlinks and `..` are resolved before the root check. At most 2 MiB (then `truncated`). Invalid UTF-8
  is shown with U+FFFD rather than refused, so a broken file can still be inspected.
- The source view is for reading only; mdq still reads its own files through `DirectoryFS` when compiling.
- Page: a "Source" button (and the `S` key) toggles the current document's source; a problem's `path:line:col`
  is a button that opens that file with the line highlighted and the column's character marked, scrolled to the
  middle. Columns count Unicode code points, as mdq does (`Array.from(line)` in JS); a test pins this down.
  `Esc` or "Back to document" returns. File text is inserted as text nodes only.
- The source view is an overlay, not a history entry: Back/Forward still move between documents.
- Links to non-document files (`data/team.yaml`) now open in the source view (`/source/<path>`), replacing the
  R2.2 sacrifice. The R2.2 test for that case was updated to the new behaviour.

**Sacrifices**
- No syntax highlighting, and mdq gives no end of span, so one character is marked rather than a range.

## R2.5 Broken-link check
**Decisions**
- mdq already fails on broken references, missing imports and import cycles (fail-fast errors). Plain Markdown
  links and images are the host's business, so the reader checks them after compiling (`check.py`) and reports
  **warnings**: `MDQ_READER_BROKEN_LINK` (missing document or file, missing heading/anchor in this or the target
  document, folder without an index document, a path leading out of the root) and `MDQ_READER_BROKEN_IMAGE`
  (missing file, not a shown image type, outside the root, remote or `data:` images, which are never loaded).
- Links are taken from the compiled Markdown's token stream (`render.html.references`, raw HTML included) and
  resolved with R2.2's `links.resolve`; anchors are compared with the ids of the rendered target
  (`render.html.element_ids`), so the check sees exactly what the page will do.
- An anchor in a target that does not compile on its own (a chapter that needs its parent's variables) is not
  judged: opening it shows its own problem.
- Warnings have the document as `path` and no line: links are found in the compiled output, whose lines are not
  the source's. Each distinct broken link is reported once per document.
- `check.py` sits above host/ and render/ (it compiles and renders); the API and tests use it, never the lower
  layers. Every `/api/render` runs a fresh `Checker` (files may have changed), compiling each linked target at
  most once; at most 500 documents per check.
- `check_project(root, entry=None)`: breadth-first through every document reachable by links from the index
  document (with none: every document in the folder), returning compile errors and warnings per document. This
  is what "a multi-file project has no broken links" means in the gate. Dev tool: `mdq-reader check FILE|FOLDER`
  (exit 0 clean, 1 problems).
- Page: warnings show in the problems list with an amber code.
- `samples/05-problems/broken-links.md`: one line per kind of broken link. `hostile.md` now also shows two image
  warnings (its `src="x"` and its tracking pixel).

**Open**
- No source line for a broken link. Better: mdq reports links with their source spans (library follow-up), or
  the reader maps output lines back to sources.
- A link whose target exists only with a different letter case works on macOS/Windows but is reported missing
  on Linux only if the file system is case-sensitive; the check uses the real file system, as mdq does.

## R2.6 Gate
**Decisions**
- "A multi-file project has no broken links" = `check_project` finds no compile error and no warning in any
  document reachable from the index, for `06-wiki` (every one of its documents is reachable) and
  `02-team-handbook`. The browser tests then click through the same links in Chromium and WebKit: files list,
  `..` links, Back/Forward, a heading in another document, an imported section's rebased link, mdq's `[[toc]]`
  link to an accented heading, the outline to a duplicate heading, a source-relative image in a subfolder.
- "Import cycles and missing targets show diagnostics": new samples in `05-problems`: `cycle-a.mdq` <->
  `cycle-b.mdq` (MDQ_IMPORT_CYCLE), `missing-heading.mdq` (MDQ_UNRESOLVED_REFERENCE), `missing-link-target.mdq`
  (a `[[wiki link]]` to a missing file: MDQ_MISSING_IMPORT), plus R1's `missing-import.mdq` and R2.5's
  `broken-links.md` (warnings). Each is checked for code, file, line and column, and a browser test clicks the
  cycle's diagnostic and lands on the right line of the other file.
- `tests/conftest.py` re-exports R1.6's browser fixtures, so later gates reuse them without copying.

**Open**
- WebKit could not run in the development container (its download is blocked). The gate needs one run on
  macOS: `uv run playwright install webkit && uv run pytest -q -m browser`.
- mdq is fail-fast, so a document with two problems shows only the first (as in R1); a cycle shows on the file
  that closes the loop.
- Fix found in the final review (R2.4): the source view inserted lines with `replaceChildren(...lines)`, which
  throws past the engine's argument limit on very long files; it now builds a fragment. Covered by a browser
  test with 300,000 lines.

## R2.7 Dev tool paths (fix after review)
- Victor's first try of `serve samples/06-wiki` showed the R1 page (no files list) with
  `MDQ_MISSING_IMPORT 06-wiki`: the R1 code path, which serves any non-folder argument as a document. A fresh
  clone of `r2` serves the folder correctly, so the run was most likely not on the `r2` code. Still, the R1 path
  turned a mistyped or missing path into a confusing page: `render`, `serve` and `check` now refuse a path that
  does not exist ("no such file or folder", exit 2) before starting anything.

## R3 plan (decided 2026-12-12)
- Built unsupervised on the epic branch `r3` like R2: one PR per feature into `r3`, then one PR `r3` -> `main`.
- **Open question from the roadmap ("library fallbacks only, or markdown-it-py plugins?") — decided: plugins, fed by
  a new mdq export profile.** `mdq.compile` applies every rich fallback before the reader sees the Markdown
  (details become a heading, columns are linearised, callouts a bold label, `==` is removed, optional containers
  lose their fences), so fallbacks-only would make details, columns, highlights and extension containers
  impossible to render as such, and plugins alone would have nothing to parse. The library therefore gains
  export profile `rich` (mdq E5.5: `gfm` without those five fallbacks; same validation, citations, footnotes,
  TOC), and the reader renders the kept syntax with markdown-it-py plugins. The reader still never parses or
  evaluates anything mdq owns: conditions, loops, variables, imports and citations arrive evaluated.
- Until the pinned mdq has `rich` (it is detected once per process), rich mode compiles with `gfm`: maths,
  Mermaid and footnotes still render richly; details, columns, callouts and highlights show mdq's fallbacks.
- Features: R3.1 two renderers, R3.2 callouts and highlights, R3.3 details, columns and extension containers,
  R3.4 footnotes, citations, conditions and loops, R3.5 maths, R3.6 Mermaid, R3.7 gate.

## R3.1 Two renderers
**Decisions**
- "Rich renderer" = mdq profile `rich` + markdown-it with the rich plugins (`render(..., rich=True)`); "plain-Markdown
  fallback" = mdq profile `gfm` + the R2 renderer unchanged (`rich=False`). Both go through the same nh3 pass.
- `compile_file(root, path, rich=True)`; `Outcome.profile` says which profile was used.
- API: `POST /api/render {path?, mode: "rich" | "plain"}` (default rich, anything else 422); the answer adds `mode`
  and `rich_profile` (mdq kept the rich constructs). `GET /api/health` adds `rich_profile`. Two R1/R2 contract
  tests were updated for the new keys (`test_health`, `test_a_folder_without_index_renders_nothing_until_a_document_is_picked`).
- Page: a **Plain** button (and `P`) switches renderer and re-renders at the same position; remembered per tab.
  In rich mode with an mdq that lacks the profile, the status tooltip says why callouts and details look plain.
- `static/rich.js` typesets what needs a browser (maths, diagrams) after the document HTML is inserted; nothing
  in plain mode.
- Dev tool: `mdq-reader render --plain`.
- Shared fixtures (`tests/fixtures/r3/`, `tests/r3_fixtures.py`): each document lists text that must survive in
  both renderers, HTML each renderer must produce, HTML that needs mdq's `rich` profile, and HTML neither may
  contain; both outputs are also checked for anything executable. Every R3 feature adds documents; R3.7 runs all.
- The broken-link check (R2.5) compiles and renders in rich mode (links are the same in both).

## R3.2 Callouts and highlights
**Decisions**
- Callouts use markdown-it-py's own GitHub-alert parser (`alerts` option, markdown-it-py >= 4.1), whose rules match
  mdq's: `[!TYPE]` alone on the quote's first line, the five types, any letter case. The reader only renames the
  output: `<div class="mdq-callout mdq-callout-<type>">` with a `<p class="mdq-callout-title">` label.
- Highlights: a small inline rule (`render/rich.py`) with the same delimiter rules as `~~strikethrough~~` (left- and
  right-flanking `==`, odd runs split), giving `<mark>`.
- Styles in `static/rich.css`, a file of its own so the standalone `mdq-reader render` page inlines it too.
- The sanitiser allows exactly these classes; a document's raw HTML can use them (harmless styling) but nothing
  else.

**Sacrifices**
- Callout titles are the type's name (no custom titles: not in the MDQ spec).

## R3.3 Details, columns, extension containers
**Decisions**
- mdq is pinned to `e65c4cd` (mdq PR 1, branch `claude/project-thread-7k0bgp`: 0b20746 + the `rich` profile).
  Once that PR is merged, pin the merge commit on master instead.
- A block rule recognises MDQ containers as mdq writes them: 3+ colons at column zero of the real line (not
  indented, not inside a quote or list item), a name, optional `{attributes}`; the close fence has exactly the
  same number of colons (a nested container uses more); `:::` lines inside code fences are code. mdq has already
  validated them, so the rule recognises and never judges.
- `:::details {title}` -> `<details class="mdq-details"><summary>` (closed). The title is text only (mdq treats it
  as plain text too); empty -> "Details".
- `:::columns` -> a CSS grid (`auto-fit`, 12rem minimum), so columns stack on a narrow window.
- An optional extension container (`:::vendor.name {...} optional="true"`) shows its body in a dashed box labelled
  with its name (`data-mdq-ext`). Its attributes are never rendered or acted on (spec: declarative only).
- Jumping to an anchor inside a closed details (a link, the outline, Back/Forward) opens it first.

**Open**
- mdq does not interpolate variables in container attributes: `:::details {title="{{plan}}"}` fails with
  MDQ_UNDEFINED_VARIABLE even when `plan` is defined (also for a `:::for` loop variable). Library follow-up.

## R3.4 Footnotes, citations, conditions and loops
**Decisions**
- All four are evaluated by mdq before the reader sees the Markdown, in both profiles: conditions and loops are
  replaced by their result (an excluded branch's imports are never read), citations become `(Knuth 1984, p. 12)`
  plus a `## References` list, footnotes are renamed on import. The reader adds nothing but styling: no
  second evaluation, no citation formatting of its own.
- Footnotes keep the R1.2 markdown-it plugin (both renderers). The References list gets a hanging indent
  (`#references + ul`).
- Fixture `r3_4_notes_logic.mdq` covers all four, including a kept and an excluded `:::if` (with an import) and a
  `:::for` producing task-list items; a test nests a loop in a details and a condition around a callout.

**Sacrifices**
- Citations are not links to their bibliography entry and have no hover preview: mdq emits plain text.

## R3.5 Maths
**Decisions**
- The server marks maths up and sends the TeX as text: `$x$` -> `<span class="mdq-math">`, `$$x$$` on its own
  lines -> `<div class="mdq-math mdq-math-display">`, `$$x$$` inside a paragraph -> a display-style `<span>`.
  Inline rules follow mdq's maths scan (no space just inside the `$`, no digit right after the closer), so
  "$5 and $6" stays text. Plugin: mdit-py-plugins' `dollarmath` with a custom renderer.
- KaTeX 0.19.1 is bundled in `static/vendor/katex/` (min JS, CSS, the 20 woff2 fonts, licence: about 600 KB),
  fetched by `scripts/vendor_assets.py`, which checks npm's sha512 integrity; `VENDOR.json` records each file's
  sha256 and a test checks the files against it. Upgrading = change the version there and re-run it.
- Typeset in the browser (`static/rich.js`), loaded only when a document has maths: `trust: false` (no `\href`,
  `\url`, `\includegraphics`, `\html*`), `maxSize: 20em`, `maxExpand: 500`, `throwOnError: false` (a bad
  formula shows KaTeX's error in place), at most 2,000 formulas of 10,000 characters each. MathML output too,
  for screen readers.
- "Never runs as trusted code": KaTeX parses TeX itself (no TeX engine), and the page's CSP still forbids inline
  scripts, handlers and eval. CSP gains `font-src 'self'` for the fonts. A browser test feeds hostile maths
  (`\href{javascript:...}`, `\includegraphics{http://...}`, a macro bomb, a huge `\rule`, `</span><img onerror>`):
  no link, no image, no request, no dialog.
- The page sets `data-rich="done"` on the document once typesetting has finished (tests wait for it).
- The standalone `render` page runs no scripts, so maths stays as TeX text there (styled as code).
- R1.4's "nothing is loaded from the network" test now skips the `vendor/` folder: bundled libraries contain
  URLs in strings (docs links); the browser tests' "no request to another host" rule covers them instead.

**Sacrifices**
- In plain mode markdown-it reads `\,` in maths as an escaped comma (CommonMark), so plain mode can lose a
  backslash in TeX. Plain mode is the fallback; rich mode is exact.

## R3.6 Mermaid
**Decisions**
- The server turns a fence whose info string starts with the word `mermaid` into `<pre class="mdq-mermaid">`
  holding the source as text; any other fence stays code. Plain mode shows it as code.
- Mermaid 12.4.1 is bundled (`static/vendor/mermaid/mermaid.min.js`, the single-file classic build, 5.7 MB;
  the ESM build is 200+ chunk files). Same vendoring script, integrity check and `VENDOR.json` as KaTeX. It is
  loaded with a `<script>` element (its top-level `var` must be global) and only when a document has a diagram.
- Config: `securityLevel: "strict"` (no click handlers, sanitised labels), SVG text labels (`htmlLabels: false`),
  `suppressErrorRendering`, `maxTextSize` 20,000, `maxEdges` 500, at most 50 diagrams per document, and a
  `secure` list so a diagram's `%%{init}%%` cannot change the security level, theme or CSS.
- The SVG is shown as an `<img>` made from a `blob:` URL: an image never runs scripts or fetches anything,
  whatever the SVG holds. It gets its natural size from its viewBox (shrunk to the column when wider). The CSP
  gains `img-src blob:`; documents still cannot use `blob:` (the sanitiser keeps relative sources only).
  The page releases the previous document's blob URLs.
- A diagram that does not parse keeps its source, marked with a red edge, with Mermaid's message as a tooltip.

**Open**
- Mermaid measures text by putting each SVG in the page for a moment. Two consequences, both contained by the
  page's CSP rather than by Mermaid: (1) the SVG's `<style>` is refused there (console: "Applying inline style
  violates..."), so its CSS only applies inside the image (layout is unaffected: the page and the diagrams use
  the same font); (2) with a hostile label, strict mode still let an `onerror` attribute reach the page briefly,
  and the CSP refused to run it ("Executing inline event handler violates..."). The hostile-diagram browser test
  pins this down. Stronger option for later (or for Tauri): draw diagrams in a sandboxed iframe with no access
  to the page. The browser tests accept exactly those two console messages in diagram tests.

## R3.7 Gate
**Decisions**
- mdq pinned to `9ae8575`, mdq master after its PR 1 (export profile `rich`) was merged; replaces R3.3's pin of
  the PR branch.
- "Rich renderer and plain fallback both pass the shared fixtures" = every document in `tests/fixtures/r3/`
  (one or more per feature, R3.1-R3.6) passes `r3_fixtures.check` in both modes: its text survives in both, each
  renderer produces its expected HTML, and neither output has executable or fetching markup (checked by parsing
  the HTML, so maths or diagram source that merely mentions `<script>` is fine). Plain mode must also be plain:
  no container fence, callout marker or highlight left in mdq's output. A test fails if a feature has no fixture,
  and another if the pinned mdq lacks the `rich` profile.
- "Maths and Mermaid never run as trusted code" = (1) the server sends their source only as text; (2) KaTeX runs
  with `trust: false` and limits; Mermaid with `securityLevel: "strict"`, a locked `%%{init}%%`, and its output is
  shown as an image; (3) the CSP forbids inline scripts, handlers and eval regardless. Browser tests feed
  hostile maths and diagrams (`samples/05-problems/hostile-rich.md` and the R3.5/R3.6 tests): no dialog, no
  link, no request to another host.
- `samples/07-rich` (open the folder) tours every construct; `03-field-notes` also passes. Browser test: callouts,
  highlights, columns side by side, details toggling, typeset maths, two diagram images, the extension box,
  footnote and citations, then Plain shows the fallbacks and back.

**Open**
- WebKit could not run in the development container (its download is blocked). The gate needs one run on
  macOS: `uv run playwright install webkit && uv run pytest -q -m browser`. Watch for: `color-mix()` and
  `:has()` in rich.css (Safari 16.2+ / 15.4+), Mermaid's text measurement, KaTeX fonts.

## R3.8 Ctrl+C stops `serve` cleanly (fix after review)
- Victor's Ctrl+C on `mdq-reader serve` printed two long tracebacks: uvicorn re-raises the interrupt after shutting
  down (KeyboardInterrupt), and its lifespan task logged a CancelledError. `serve` now runs uvicorn with
  `lifespan="off"` (the app has no startup or shutdown hooks) and treats the interrupt as the normal way out:
  one line, "mdq-reader: stopped", exit 0. Tested with one, two and three presses.

## R4 plan (decided 2026-12-12)
- Built unsupervised on the epic branch `r4` like R2/R3: one PR per feature into `r4`, then one PR `r4` -> `main`.
- Features: R4.1 document data in the API, R4.2 variables panel with inputs, R4.3 calc results with units, R4.4
  valuation-time picker, R4.5 calc source toggle, R4.6 gate.
- **Library change (mdq PR 3, E8.1e)**: R4 needed two things mdq computed but did not expose publicly: which
  exchange-rate observation a conversion applied (F15 provenance; `CalcValue.observations`) and the unit
  catalogue with names and version (F14; `mdq.unit_catalogue()`). The reader may not use `mdq._internal`, so the
  library got them (with tests). The reader pins mdq `7561059`, the head of that PR's branch
  `claude/project-thread-mhgtl9`; once Victor merges it, pin the merge commit on master instead.

## R4.1 Document data in the API
**Decisions**
- No number passes through binary floating point. mdq computes with exact decimals and gives `Decimal`; the
  adapter turns each into its canonical decimal text at that boundary (`host/data.py: decimal_text`, never
  exponent notation), so every value in the API is a JSON string. Inputs come in as strings too (the API
  refuses JSON numbers, 422) and a number input becomes `Decimal(text)` after a strict pattern check (no
  exponent, separators, NaN or infinity). The rates file is parsed with `parse_float=Decimal`.
- `POST /api/render` adds `inputs: {name: text}`, `valuation`, `show_calc` to the request; the answer adds
  `data` (`document` and `variables` rows, `declared` values, `calc` blocks with results, `unit_catalogue`),
  `inputs` (the document's host-supplied variables, offered even when compiling fails), `valuation` (value,
  default or not, the observation times to pick from, how many observations) and `unit_catalogue`.
  `GET /api/health` adds `unit_catalogue`. R1.3's `test_health` was updated for the new key.
- Variables are shown as rows, depth first in document order: `rooms[0].floor`, a list or map row says how many
  items it has (they cannot be interpolated). At most 2,000 rows and 8 levels (then `truncated`).
- Host-supplied variables (declared with `type` and no `source`, F16) are the reader's inputs: the user types
  them. Only those names are accepted; a source variable cannot be overridden (mdq refuses it too) and an
  unknown name is an error, not ignored. An empty field = not supplied. A missing input's MDQ_SOURCE_UNRESOLVED
  gets a hint pointing at the Inputs panel.
- **Where exchange rates come from (until R5):** `.mdq-reader/rates.json` in the project root,
  `{"observations": [{id?, from, to, rate, observed_at, provider, market?}]}`, read fresh on every render.
  The reader checks its shape; mdq checks the values. A broken file is one warning (`MDQ_READER_BAD_RATES`) and
  documents render without rates rather than all failing. A rate mdq refuses gets a hint naming the file.
  R5 (sources, refresh, snapshots) may replace the file with recorded observations.
- **Default valuation time:** the latest observation time in the rates file, never the clock, so reopening the
  same files gives the same numbers. A malformed requested time is a warning and the default is used.
- `show_calc=true` compiles with mdq's `calc_blocks="keep"`.

**Open**
- Calc results of a document that fails to compile are not shown (mdq is fail-fast: no partial results).
- Observations are passed to mdq for every document; mdq validates them all up front, so one bad rate stops
  every document from compiling until it is fixed (the hint says where).

## R4.2 Variables panel with inputs
**Decisions**
- A data panel on the right of the document (`<aside id="mdqr-data">`, `static/data.js`), shown when a document has
  inputs, variables or declared values. The **Data** button (and `D`) hides or shows it, remembered per tab.
  On a narrow window it moves under the document.
- **Inputs**: one field per host-supplied variable (text; `date` fields for dates; true/false/not set for
  booleans; numbers are typed as text with `inputmode=decimal`, never `type=number`, so the browser does not
  reformat or round them). Apply (or Enter) re-renders with the values; problems show in the problems list.
  The values are kept per document for this tab (`sessionStorage`) and survive Reload and a reload of the tab.
- **Variables**: `document.*` metadata first, then `variables:`, as name/value rows; nested names are indented,
  lists and maps show their size. Numbers are right-aligned and shown exactly as the server sent them.
- **Declared values**: value and unit, and where it came from (`snapshot <time>` or `input`); the tooltip has the
  type and source.
- Everything is inserted as text. `data.js` contains no `innerHTML`, `parseFloat`, `Number(`, `Math.*` on values,
  `toFixed` or eval (a test checks the source): the page never computes with a value.

## R4.3 Calc results with units
**Decisions**
- A **Calculations** section in the data panel: one table per calc block, headed by its `path:line` (a button that
  opens the source at the fence, like a problem), one row per result in evaluation order.
- A result shows mdq's exact value text and its unit or currency code. A unit is an `<abbr>` whose tooltip is its
  catalogue name and the catalogue version ("kilometre (MDQ unit catalogue 0.1.0-draft)"), with the name also
  written under the value; a currency's tooltip says it is an ISO 4217 code (mdq has no currency names).
  Names come from `mdq.unit_catalogue()` via the adapter (mdq E8.1e), never from a table of the reader's own.
- Under the section: "Units: MDQ unit catalogue <version>" whenever a document has calc blocks.
- A conversion to another currency shows the observation mdq applied (rate, pair, provider, market, observed
  time, id), from `CalcValue.observations` (mdq E8.1e). Only the converting line has it: a later line that uses
  the converted amount does not repeat it.
- When mdq's `display` is not "value unit" the panel shows `display` as is rather than rebuilding it.

**Sacrifices**
- Results are not highlighted where they appear in the document: mdq interpolates them as plain text and gives
  no output positions.

## R4.4 Valuation-time picker
**Decisions**
- A **Valuation** section at the top of the data panel, shown when the project has exchange rates or a
  conversion is unresolved for want of one. A list offers "Latest observation (<time>)" (the default) and every
  observation time in the rates file, newest first; "Other time" takes any time in mdq's form
  (`2026-12-01T16:00:00Z`, seconds and a zone required). The panel says which time is in use and how many
  observations the rates file holds.
- The choice applies to every document in the tab (a project is valued at one time) and survives reloads
  (`sessionStorage`). "Latest observation" sends no time, so the server picks the newest observation again on
  every render: adding a rate to the file moves the default forward.
- mdq picks the observation (spec 8.8: the latest at or before the valuation time, same pair and market); the
  reader only passes the time. A time before every observation is MDQ_SOURCE_UNRESOLVED (no stale or later rate
  is substituted); a malformed time is a warning and the latest observation is used.
- Times are shown exactly as written in the rates file (with their offset); the page never reads the clock or
  converts zones.

## R4.5 Calc source toggle
**Decisions**
- A **Calc** button (and `C`) compiles with mdq's `calc_blocks="keep"`, so each ```calc block stays in the
  document where it was written. The reader renders it as `<pre class="mdq-calc">`: the source as text, and after
  each assignment line `= <result>` (mdq's `display`), in green. Comments and blank lines keep their place.
- Results are matched to a fence by its exact source text, in document order (two identical blocks take their
  results in turn), and to a line by mdq's line numbers (`result.line - block.line - 1`). Nothing is evaluated
  or re-parsed by the reader; a fence that matches no block shows its source only.
- The toggle works in both renderers (it is the reader's own markup, not an MDQ rich construct) and is remembered
  for the tab. The interpolated text in the document does not change.
- The sanitiser allows exactly the classes `mdq-calc` (on `pre`) and `mdq-calc-result` (on `span`).

**Sacrifices**
- The standalone `mdq-reader render` page has no calc toggle (dev tool; not needed to check documents).

## R4.6 Gate
**Decisions**
- "Results match library vectors" = every calc, unit and currency conformance case of the pinned mdq (86 cases,
  rule families CALC, UCAT, UNIT, FX; spec 8.9's ten vectors included) runs through the reader's own API in both
  renderers. An expected output must render to exactly the HTML of the library's expected Markdown (so every value
  matches digit for digit); an expected diagnostic must have the same code, path and line. The cases are copied
  by `scripts/sync_library_vectors.py` into `tests/fixtures/r4/library-vectors.json` with the mdq commit and the
  source files' sha256; a test fails if that commit is not the pinned one. The two cases that give undeclared
  `inputs` go in through a declaration and the Inputs API instead (the reader only asks for declared variables).
- "Decimals never pass through binary float" = (1) no JSON number with a fraction in any API answer (all samples,
  all vectors; the tests parse with a `parse_float` that fails); (2) no `float(` in the reader's Python and every
  `json.loads` uses `parse_float=Decimal`; no `parseFloat`, `Number(`, `toFixed`, `toPrecision` or
  `valueAsNumber` in the page's JavaScript, and no `<input type="number">`; (3) a 29-digit input and mdq's
  28-digit results reach the variables, the panel and the document unchanged (browser test).
- "Units shown with the catalogue version" = every unit in the Calculations section carries "(MDQ unit catalogue
  <version>)" with the version of the pinned mdq, and the section ends with "Units: MDQ unit catalogue <version>".
- Browser tour (`08-calc`): inputs, units, exact results, a different valuation time changing the converted
  amounts in the document and the panel, calc source with results.

**Open**
- WebKit could not run in the development container (its download is blocked). The gate needs one run on macOS:
  `uv run playwright install webkit && uv run pytest -q -m browser`.
- mdq PR 3 (E8.1e) must be merged before `r4` goes to main, then the pin moved to the merge commit and the
  vectors re-synced (`uv run python scripts/sync_library_vectors.py ../mdq`). *Done in R4.7.*

## R4.7 mdq pin moved to master (after mdq PR 3 merged)
- mdq PR 3 (E8.1e) was merged; the reader now pins its merge commit `4e93132` on master instead of the PR branch
  head `7561059`, and the library vectors were re-synced from it (same 86 cases). Resolves the R4.6 open point.

## R4.8 A document waiting for inputs asks for them (fix after review)
- Victor opened `solar.mdq` before filling its inputs and saw MDQ_SOURCE_UNRESOLVED and "Nothing to show", which
  read as a failure. When the ONLY reason compiling stopped is a host-supplied variable without a value, the API
  now says `needs_inputs: [names]` (every unfilled input, not just the first one mdq names), and the page shows
  "This document needs a few values from you: fill in client and discount..." instead of the error. The data
  panel opens (even if hidden), Inputs move to its top, the needed fields are marked and the first is focused.
- Not chosen: defaults in the sample (MDQ declarations have no `default:`, and inventing one would hide the
  inputs feature), or rendering with placeholders (mdq cannot compile without the values, and the reader may not
  invent them: numbers would flow into calc results).
- R4.2's browser test expected the problem in the problems list; it now expects the request card (updated).

## R4.9 Mermaid no longer trips the CSP in WebKit (fix after review)
- Victor's Mac run: 4 WebKit tests failed on "Refused to apply a stylesheet because its hash, its nonce, or
  'unsafe-inline' does not appear in the style-src directive". It is R3.6 open point (1): Mermaid measures each
  diagram in the page and puts the diagram's CSS in a `<style>` element there. The CSP refused it in both browsers;
  R3's tests only allowed Chromium's wording of that refusal.
- Fix, with the CSP unchanged (`style-src 'self'`, no nonce, no hash, no 'unsafe-inline'): while
  `mermaid.render` runs, `document.createElement("style")` returns an inert `<mdqr-inert-style>` element instead.
  No browser applies or checks an unknown element, so nothing is refused. Mermaid's sanitiser drops that element
  and leaves its CSS as bare text in the SVG; `sized()` removes that text and puts the exact CSS Mermaid wrote
  back into a real SVG `<style>`, first child of the image. Images are their own world: that CSS applies only
  inside the image, which never runs scripts or loads anything. The original `createElement` is restored in a
  `finally`; diagrams are drawn one at a time, so nothing else runs meanwhile.
- Not chosen: a CSP hash (Mermaid's CSS changes per diagram id and theme), a nonce (any script on the page could
  read and reuse it), 'unsafe-inline' for styles (lets document-controlled CSS through), or a sandboxed iframe
  (bigger change; still the option for Tauri).
- Result: diagram pages log no style refusals in Chromium (checked here) and should not in WebKit (Victor's run).
  Layout is unchanged, since the CSS never applied in the page before either. `tests/test_r4_9_diagram_styles.py`
  checks: no style refusals, one `<style>` at the top of each image SVG holding that diagram's CSS, no CSS left
  as text, `createElement` restored, and the CSP strings unchanged. R3's tests still tolerate the old message;
  they simply no longer see it.
- R3.6 open point (2) (a hostile label's `onerror` refused by the CSP while measuring) is unchanged.

## R4.10 Ctrl+C pressed many times always exits cleanly (fix after review)
- Victor's Mac run: `test_ctrl_c_stops_serve_cleanly[3]` exited -2 (killed by SIGINT). uvicorn handles SIGINT while
  it runs, then puts back the handler it found (Python's default, which raises KeyboardInterrupt) and re-sends the
  presses it caught; a press landing in that window escaped as an uncaught KeyboardInterrupt, and Python then ends
  the process with SIGINT. Reproduced here on Linux with 20 quick presses.
- Fix: `serve` installs its own SIGINT handler that only asks the server to stop (never raises), and ignores SIGINT
  once the server has stopped. Only the main thread sets handlers (tests run `serve` in threads); when `main()` is
  called from Python, the previous handler is put back, while the `mdq-reader` command keeps ignoring it until it
  exits. R3.8's test is unchanged; `tests/test_r4_10_ctrl_c_presses.py` adds 3 to 20 presses at several speeds.

## R5 plan (decided 2026-12-12)
- Built unsupervised on the epic branch `r5` like R2-R4: one PR per feature into `r5`, then one PR `r5` -> `main`.
- Features: R5.1 policy settings, R5.2 snapshots and offline replay, R5.3 per-document permission prompt, R5.4
  explicit refresh, R5.5 audit log, R5.6 gate.
- **Library change (mdq PR 4, E8.1f)**: the reader must show a document's `requirements.network/hosts` as a request
  and log the policy it applies, but only `test_source` (which fetches) knew the combined requests.
  `mdq.source_policy(entry, fs, host_policy, library_policy)` returns them per file, combined, and the effective
  policy, offline. The reader first pinned `b31ed38` (that PR's head); after Victor merged it (R5.7)
  the pin moved to the merge commit `c1d908f` on master and the library vectors were re-synced (same 86 cases).
- **Who decides what (roadmap rule "policy lives in the reader, default deny")**: mdq computes the policy and makes
  every request (DNS check, pinned address, limits, redirects); the reader supplies the two trusted layers and the
  transport. Trusted layers: the user's (settings + approvals, R5.1/R5.3) and the reader's own ceiling
  (`READER_POLICY`: no redirects, one request at a time). A document's requests can only narrow them (mdq).
- **Where snapshots live (open question in the roadmap) — decided: in the project, `.mdq-reader/snapshots/<document
  path>.json` under the root**, beside R4's `.mdq-reader/rates.json`. Reasons: offline replay must reproduce the
  same view on any machine that has the project (commit the folder and a colleague, CI or a fresh clone sees the
  refreshed numbers without network); a per-user cache would give two people different numbers for the same
  files; a `.mdq` package is read-only and is R6's business (a package may carry a snapshot later). A snapshot is
  data, never permission: it cannot grant a fetch, and mdq refuses an entry whose declaration changed.
- **Where grants live: never in a project.** Settings, per-document approvals and the audit log are the user's:
  `~/.mdq-reader/` (`MDQ_READER_HOME` overrides it for the dev tool). A project folder therefore cannot approve
  itself, and approving one copy of a project does not approve another copy elsewhere.

## R5.1 Policy settings
**Decisions**
- `host/policy.py`: `Settings(network "off"|"on", trusted_hosts, timeout, max_bytes)` and `UserPolicy(folder)`, the
  only writer of `settings.json` (atomic replace, mode 0600). **Default deny**: no file, a broken file or an unknown
  key all mean network off (a broken file is shown as a warning).
- `network: "on"` does not fetch anything by itself: it lets documents ask (R5.3) and Refresh fetch (R5.4).
  `trusted_hosts` are hosts the user approves for every document (mdq host patterns: exact, IP, `*.suffix`).
- The user's layer for mdq is `{"network": allow|deny, "hosts": [...], "timeout", "max_bytes"}`; the reader's own
  layer (`READER_POLICY`) is `{"network": "allow", "max_redirects": 0, "max_concurrency": 1, "timeout": 60,
  "max_bytes": 16 MiB}` so the user's limits decide up to mdq's hard caps.
- mdq judges host patterns and limits (`adapter.check_policy_layer`, through `mdq.source_policy`): a value it refuses
  is reported (`MDQ_READER_BAD_SETTINGS`, "invalid policy: ...") and nothing is saved. The answer shows the limits
  mdq really applies (a 100 s time limit is capped at 60 s).
- API: `GET /api/settings`, `PUT /api/settings {network, trusted_hosts, timeout, max_bytes}` (token required;
  malformed bodies 422). `create_app(..., user=UserPolicy | None, clock=...)`: None keeps settings in memory with
  the network off, so tests never write to the home folder. `serve` uses `~/.mdq-reader` and prints it.
- Page: a **Settings** button (and `,`) opens a view like the source view: Network Off/On, trusted hosts (one per
  line), the two limits, Save. Esc or "Back to document" returns. Approved documents (R5.3) and the audit log
  (R5.5) are added to this view.
- Two R2 tests replace `create_app` with a fake taking `(root, entry, guard)`; they now accept `**options`, because
  `serve` also passes the user policy.
- Re-synced the library vectors from the new pin (same 86 cases; only the recorded commit changed).

**Sacrifices**
- Settings are global for the user, not per project (a per-project setting would have to live outside the project
  anyway, so it is the same as a per-document approval, R5.3).

## R5.2 Snapshots and offline replay
**Decisions**
- `host/snapshots.py`: one file per document, `.mdq-reader/snapshots/<document path>.json` under the root:
  `{version: 1, document, refreshed_at, entries: [mdq snapshot entries]}`. A number's value is written as decimal
  text and read back as `Decimal` (never a JSON float). The file is checked strictly (keys, types, size 4 MiB,
  1000 entries); a broken one is one warning (`MDQ_READER_BAD_SNAPSHOT`) and the document opens as if nothing were
  recorded. mdq checks the values (key form, type, unit) and refuses an entry whose declaration changed.
- The project is untrusted: reading and writing never go through a symbolic link anywhere under `.mdq-reader/`
  (a link as the snapshot file is refused too, never written through), so a project cannot make Refresh write
  outside it. Writes are atomic (temporary file + rename).
- Every render replays the document's snapshot: `compile_file(..., snapshot=entries)`. Entries for variables the
  document no longer declares are left out (mdq would refuse them) and listed as `unused`.
- **Opening never fetches.** A sourced variable with no recorded value stops mdq (fail-fast). Like R4.8's inputs,
  that is a request, not a failure: the API says `needs_refresh: [names]` and the page shows "This document gets
  values from the network ... Nothing has been fetched" instead of an error. A recorded value whose declaration
  changed since (mdq: "does not match its declaration") is marked `changed` and also needs a refresh.
- API: `POST /api/render` adds `sources: {declared: [{name, type, unit, url, host, kind, named, status, value,
  retrieved_at}], snapshot: {path, exists, refreshed_at}, unused}` and `needs_refresh`.
- Page: a **Sources** section at the top of the data panel: each sourced value with its recorded value and time
  (exact text), or "not fetched yet", and its host (URL in the tooltip); a line saying where the snapshot is.
- The dev tool's `render` and `check` replay snapshots too.
- `samples/04-portfolio` gets `.mdq-reader/snapshots/portfolio.mdq.json` (the same recorded price as its
  `snapshot.json`, which stays for the library's own `mdq build --snapshot` example), so it opens with its value.

**Sacrifices**
- mdq is fail-fast: with two sourced values missing, the document shows nothing until both are recorded (no
  partial results). The card lists every missing one.

## R5.3 Per-document permission prompt
**Decisions**
- `host/permission.py: decide(...)` describes a document's situation for the page; mdq still enforces the policy
  when Refresh runs. States, checked in this order: `unsupported` (a `reader:` source), `document_off` (one of its
  files says `network: none`), `network_off` (the user's setting, the default), `not_requested` (a host its sources
  use is missing from its own `requirements.hosts`: mdq would refuse it), `needs_approval`, `approved`.
- An approval covers **the hosts the document's sources use** (their URLs' host names, from mdq's
  `validate_sources`), computed by the server; the page cannot choose hosts (`POST /api/permission {path, allow}`,
  extra keys 422). A document that later needs another host needs a new approval ("it now also asks...").
- Approvals are stored in the user's `grants.json`, keyed by the document's real absolute path: approving one copy
  of a project does not approve another, and a project cannot carry approvals.
- `trusted_hosts` (R5.1) count as approved for every document. Approving is refused (`changed: false`) unless the
  state is `needs_approval` or `approved`: with the network off or the document off, there is nothing to approve.
- The user's layer passed to mdq is the settings with `hosts` = trusted hosts + this document's approved hosts;
  `mdq.source_policy` (E8.1f) gives the requests per file and the effective policy, shown in the page.
- API: `POST /api/render` adds `permission: {state, message, hosts, missing, trusted, network, grant, requested:
  {network, hosts, files}, effective}` (null without sourced variables). `POST /api/permission`, `POST /api/revoke
  {document}`; `GET /api/settings` adds `grants`.
- Page: the Sources section shows the state's sentence, what each file requests, and buttons: **Allow for this
  document**, **Withdraw approval**, or **Open settings** when the network is off. The Settings view lists approved
  documents with **Withdraw**.
- `host_matches` mirrors mdq's host pattern rule (exact or `*.suffix`, not the apex) for display only.
- R5.1's `test_get_settings_defaults` now expects the new `grants` key.

## R5.4 Explicit refresh
**Decisions**
- `POST /api/refresh {path}` is the only route that uses the network. It fetches nothing unless the permission state
  (R5.3) is `approved`; otherwise `MDQ_READER_NOT_APPROVED` and no transport call. Opening, rendering, checking and
  the dev tool never call the transport.
- mdq does the fetching (`mdq.test_source`, through `adapter.fetch_source`): it intersects the user's layer
  (settings, trusted hosts and this document's approved hosts), the reader's layer (no redirects, one request at a
  time) and every request in the document's files; checks every DNS answer against its blocked ranges (loopback,
  private, link-local, metadata, CGNAT...), pins the connection to one checked address and verifies the peer;
  enforces the time and size limits and the value's type. The reader supplies `retrieved_at` from its clock (mdq
  never reads one) and a `User-Agent: mdq-reader/<version>` header (some APIs refuse requests without one).
- **All or nothing**: every sourced value is fetched; if one fails, nothing is written and the previous snapshot
  stays as it was. A refreshed view is therefore always one consistent recording, and a failed fetch never mixes
  fresh and old values or replaces a value with nothing (spec 5: no silent stale substitution).
- `host/transport.py: HttpsTransport` implements mdq's transport contract with the standard library: `resolve` =
  `getaddrinfo` (every address; mdq checks them all); `get` connects to the address mdq chose (the name is never
  resolved again: DNS rebinding cannot change the destination), TLS with the URL's host for SNI and certificate
  checking against the operating system's trust store (`truststore`, new dependency: Python builds on macOS often
  have no CA bundle of their own), HTTP/1.1 GET, `Accept-Encoding: identity`, no redirects followed, reads at most
  `max_bytes + 1` bytes within the overall time limit, reports the socket's real peer address.
- No proxy: a proxy makes the connection itself, so the pinned address could not be checked. A machine that can
  only reach the internet through a proxy cannot refresh (documented sacrifice).
- Errors carry only mdq's code and message; mdq reports a transport exception by its class name only, so no URL,
  header or body text reaches the page.
- Page: **Refresh** button in the Sources section when approved; afterwards the section says "Fetched N values and
  recorded them in .mdq-reader/snapshots/..." or which values failed and that the snapshot was left as it was.
- `create_app(..., transport=...)`: tests pass a scripted transport; the HTTPS transport itself is tested against a
  local TLS server with a throw-away certificate (pinning, peer, limit, redirect not followed, certificate check,
  time limit).

**Sacrifices**
- No proxy support, no HTTP/2, no retries, no parallel fetches (one request at a time, by the reader's policy).
- A refresh fetches every sourced value of the document, not a chosen one.

## R5.5 Audit log
**Decisions**
- `host/audit.py: AuditLog`: `~/.mdq-reader/audit.jsonl` beside the settings (never in a project), one JSON object
  per line, append-only, mode 0600; past 5 MiB it becomes `audit.1.jsonl`. A damaged line is skipped when reading.
- Events: `settings` (the saved settings), `approve` / `withdraw` (document and hosts), `refresh` (the effective
  policy mdq applied, and per value: name, host, ok or mdq's code, origin, mdq's declaration key, retrieval time;
  whether anything was recorded and where), `refused` (Refresh asked for a document that is not approved).
- **"Auditable without exposing secrets" (F18)**: no values, no full URLs (a path or query can name an account or
  carry a token), no headers, no response text; hosts, origins and declaration keys identify the source. Documents
  are stored by real path and shown root-relative when under the open root.
- `GET /api/audit?limit=N` (1-2000, default 200), newest first. Settings view: an **Audit log** table.
- Sources section: a recorded value says **fetched here** when a Refresh on this computer recorded exactly that value
  (same declaration key and retrieval time in the audit log), otherwise **came with the project** (recorded
  elsewhere, e.g. a committed snapshot). Both are replayed the same way; the mark is about trust, not freshness.
- R5.2's `test_sample_portfolio_replays_its_snapshot` now expects the new `fetched_here` key.

## R5.6 Gate
**Decisions**
- "**Default deny holds**" = with no settings (and with a broken settings file) nothing is fetched for any document,
  whatever it requests (`requirements.network: required` + `hosts` is shown as a request; the effective policy stays
  `deny`); with the network on, a document is fetched only once the user approved it (approving one document does
  not approve another); a document that switches the network off is never fetched, even with every host trusted;
  mdq refuses private, loopback, link-local and metadata addresses even for an approved document (R5.4 tests). In
  each case the test transport records that it was never called.
- "**No network call on open**" = every document in `samples/` (rich, plain and calc modes) plus the tree, settings
  and audit routes, with the network on and the hosts trusted, never call the transport and never touch
  `socket.getaddrinfo`, `socket.create_connection` or `socket.socket.connect` (patched to fail). In the browser the
  page makes no request to another host (R1.6's watcher) and the transport is first called by Refresh.
- "**Offline replay reproduces a refreshed view**" = `samples/09-sources` refreshed from real crates.io answers
  (recorded 2026-12-12 into `tests/fixtures/r5/`, served by a scripted transport), then rendered by a new server with
  no transport, no sockets and another user's (empty) settings: `html`, `data` and diagnostics identical in rich,
  plain and calc modes. A changed upstream value does not change the view until the next Refresh.
- Browser tour (`09-sources`): request card (not an error) -> Settings: network on -> Allow -> Refresh -> table with
  the values, "fetched here" -> a second server with no network shows the same table, "came with the project".
- `samples/09-sources` ("Crate watch"): four values from `https://crates.io/api/v1/crates/{name}?include=` (two named
  sources with arguments, `requirements.hosts: [crates.io]`) and a calc on them. Its `.mdq-reader/` is git-ignored so
  a refresh does not dirty the checkout; a real project would commit it.
- Checked by hand in the container: `serve samples/09-sources` first open shows the request card, Settings on,
  Allow, state approved, the audit log has both events. A real Refresh needs the internet (not available in the
  container); the transport's HTTPS path is covered against a local TLS server.

**Open**
- WebKit could not run in the development container. The gate needs one run on macOS:
  `uv run playwright install webkit && uv run pytest -q -m browser`.
- mdq PR 4 (E8.1f) must be merged before `r5` goes to main; then pin the merge commit and re-sync the library
  vectors (`uv run python scripts/sync_library_vectors.py ../mdq`).

## R6 plan (decided 2026-12-13)
- Built unsupervised on the epic branch `r6` like R2-R5: one PR per feature into `r6`, then one PR `r6` -> `main`.
- Roadmap M6: "Open `.mdq` packages, manifest view, decryption prompts via host key callbacks". Gate: "Round-trip
  fixture opens; hostile-archive fixtures fail safely; wrong or missing key shows a clean error".
- Features: R6.1 packages in the host layer, R6.2 packages in the API and page (tree, links, images, source view,
  sources), R6.3 manifest view, R6.4 encrypted packages (unlock prompt), R6.5 gate.
- **No library change needed**: mdq already has `PackageFS(data, identities=, passphrase=)` (E7.1-E7.3, E8.1c),
  which checks the whole archive on open, and `compile`/`source_policy`/`test_source` accept it. Pinned mdq stays
  `c1d908f`.

## R6.1 Packages in the host layer
**Decisions**
- **Which files are packages.** The spec says a `.mdq` MUST be a ZIP archive, but R1-R5 (and every sample) open
  Markdown text saved as `.mdq`. The reader decides by content: a `*.mdq` whose first bytes are a ZIP header
  (`PK\x03\x04`, or `PK\x05\x06` for an empty archive) or an `age` header is a package; any other `*.mdq` stays a text
  document, as before. Every `*.mdq.age` is a package (mdq then says what is wrong with it if it is not one).
  Nothing else is sniffed.
- **Addressing.** A package is addressed like a folder: `report.mdq` (its entrypoint), `report.mdq/sections/costs.md`
  (a member). `PackageStore.locate(path)` finds the first component that is a package file under the root (symlinks
  resolved, never outside the root, `..` never). The package's own path compiles its entrypoint and the reader then
  uses the entrypoint's path (`report.mdq/document.md`), so links that mdq exports relative to the compiled member
  resolve inside the package (the same rule as a folder opening its index document, R2.1).
- **Opening.** `mdq_adapter.open_package(path, data, passphrase=, identities=)` wraps `mdq.PackageFS`; it is the only
  place that sees the PackageFS (still the only module importing `mdq`). mdq checks everything on open (hostile
  names, duplicates, symbolic links, zip bombs, member sizes, manifest, entrypoint); any refusal is ONE diagnostic,
  `package <path>: <mdq message>`, at the package's path. Members are never extracted to disk.
- **Inside a package mdq reads only its members**: imports such as `![[../outside.md]]` cannot reach the folder
  around it. Diagnostics and calc-block locations from mdq are member paths; the adapter prefixes `<package>/`, so a
  problem in a member points to `report.mdq/sections/bad.md:3`.
- **Memory.** A package file is read whole (at most 256 MiB, `MAX_PACKAGE_BYTES`; beyond that `MDQ_RESOURCE_LIMIT`)
  and kept opened in memory while its size and modification time are unchanged (8 packages at most, least recently
  used dropped first), so clicking between members does not unzip it again.
- Tests build packages in memory (`tests/r6_helpers.py`, fixed timestamps); hostile archives are written by hand
  where Python's zipfile would refuse them (duplicates, symbolic links, a 200 MiB zip bomb of a few hundred KB).
- `pyrage` (dev dependency only) makes `age` test files; the reader itself never encrypts.

**Sacrifices**
- A leading `/` in a link inside a package still means the project root (R2.2), not the package root.

## R6.2 Packages in the API and page
**Decisions**
- One `PackageStore` per server, shared by render, source, `/doc/`, permission, refresh and the link checker, so a
  package is opened once while it is unchanged.
- Routes take `<package>/<member>` paths. `POST /api/render` with `report.mdq` or `report.mdq/` answers with the
  entrypoint's path (`report.mdq/document.md`), so the page, links, snapshots and approvals all use the member path.
- Files list: `GET /api/tree` gives `kind: "package"` for packages (and lists `*.mdq.age`); the page shows a
  "package" badge and keeps the package marked while any of its documents is shown. Members are not listed in the
  tree (the manifest view lists them, R6.3).
- `GET /doc/<package>/<member>` serves image members from memory with the same headers as files (`sandbox` CSP).
  `POST /api/source` shows text members (manifest, documents, data); the package itself is "not text".
- Sources in a package: `document_policy`, `declared_sources` and `fetch_source` read the package; the manifest's
  `requirements` appear as `report.mdq/manifest.yaml`. Snapshots go to
  `.mdq-reader/snapshots/<package>/<member>.json` beside the package (a package stays read-only). Approvals are
  stored under the member's real path (`/abs/report.mdq/document.md`).
- Link checks (R2.5) look inside packages: a missing member, anchor or image in a package is a warning, links from
  the folder into a package are followed by `mdq-reader check`.
- `samples/10-packages`: `report.mdq` ("Harbour cafe, first quarter": manifest metadata and variables, calc, two
  sections, a YAML data file, an SVG) built from `.src/report/` (hidden, so not in the files list) by
  `scripts/build_sample_packages.py`: manifest first, then name order, fixed timestamps, so the build is
  byte-for-byte reproducible (`--check`; a test runs it).

**Sacrifices**
- `mdq-reader render report.mdq` (the dev tool's static page) cannot show images inside a package (they are not
  files); `serve` can.

## R6.3 Manifest view
**Decisions**
- `POST /api/render` answers with `package` (null outside a package): `path`, `member` shown, `state` (`open`,
  `locked`: encrypted and no accepted key, `broken`: mdq refused it), `encrypted`, `manifest` (format, version,
  entrypoint, features), `files` (name, kind, uncompressed size) and `requests` (`requirements`, `security`). Built by
  `host/packages.py: package_view` from the opened package; nothing is read for a package that does not open.
- Member kinds decide what the page offers: `document` (`.md`, `.mdq`) opens in the reader, `text` (yaml, json, bib,
  csv, tsv, txt, toml) opens in the source view, `image` and `other` are listed only.
- Page: a **Package** section first in the data panel (`static/package.js`): the package path, a manifest table
  (`encrypted: yes (age)`, the network request marked "(a request)": never a grant), and the files with sizes, the
  entrypoint and the shown member marked. Manifest metadata (title, author, variables) is already in Variables
  (`document.*`), so it is not repeated.

## R6.4 Encrypted packages
**Decisions**
- **"Decryption prompts via host key callbacks" (roadmap M6)**: mdq takes the key up front
  (`PackageFS(data, passphrase=, identities=)`), not through a callback. The reader's prompt plays the callback's
  part: a locked package renders as a card ("This package is encrypted") and the Package section asks for a
  passphrase or age identities (text like an age identity file: `AGE-SECRET-KEY-1...` lines, `#` comments).
- `POST /api/unlock {path, passphrase | identity}`: exactly one; identities are checked for form first
  (`MDQ_READER_BAD_KEY`, "Nothing was tried"), then mdq tries the key. **Only an accepted key is kept**, in the
  server's memory (`PackageStore`), by the package's real path; a wrong key never replaces a good one. A package that
  is not encrypted keeps no key. `POST /api/lock {path}` forgets the key and every decrypted copy (cache).
- **Keys are never written, logged or sent back**: not to disk, not in the audit log (events `unlock` with
  `key: passphrase|identity`, `ok`, mdq's code; `lock`), not in any answer (`package.key` says only which kind was
  used), not in `repr()` (`Credential`, `UnlockRequest`). FastAPI's default 422 answer echoes the request's values,
  so every 422 now answers `{"error": {"code": "MDQ_READER_BAD_REQUEST", "message": "<field>: <problem>"}}` without
  them (status codes unchanged). The page empties the fields after each try and stores nothing.
- Keys live per server launch: a second launch (or a restart) asks again. Not shared between projects.
- **Plaintext**: compiling an encrypted package needs mdq's `allow_plaintext=True`; the reader passes it only for a
  package the user unlocked in this session (the act of unlocking is the permission). While locked, nothing of the
  package is served: render, `/doc/` images and the source view all refuse.
- Wrong or missing key is a clean error: missing -> `MDQ_SECURITY_DENIED` with the hint "Unlock the package...", shown
  as the card, not as a problem; wrong passphrase or identity -> mdq's message ("the passphrase does not match", "no
  identity matches the encrypted package") in the unlock form; an identity mdq cannot parse -> `MDQ_READER_BAD_KEY`.
- `mdq-reader check` cannot open a locked package: it prints a note (`MDQ_READER_LOCKED`, severity `info`) and does not
  count it as a problem.
- `samples/10-packages/secret.mdq.age` ("Harbour cafe pay review"): the sample passphrase is `harbour cafe`, written
  in the sample (never protect anything real with a published passphrase). age encryption is random, so the build
  script re-encrypts it only when its plaintext changed, and `--check` compares the plaintext.

**Sacrifices**
- No keychain or identity files from disk yet: the key is typed or pasted each launch (Tauri, R7, can use the OS
  keychain).
- A snapshot of a value fetched for an encrypted package is written in plain text in `.mdq-reader/snapshots/`, like
  any snapshot (it holds fetched values, not package contents).
- mdq caps the passphrase work factor at 2^20 (its default); a package encrypted with a higher one is refused.

## R6.5 Gate
**Decisions**
- "**Round-trip fixture opens**" = `tests/fixtures/r6/roundtrip/` is a folder project (`.mdq.yaml` metadata and
  variables, calc, callout with highlight, `:::for`, display maths, footnote, a section import, an SVG, a CSV, links
  with anchors). Packed into a `.mdq` (its `.mdq.yaml` becomes the manifest's metadata), the reader shows exactly
  what it shows for the folder: same HTML, data, inputs, sources and diagnostics (none) in rich, plain and calc
  modes, with links, images and paths pointing into the package. Encrypted with age and unlocked: the same again.
  Members are served byte for byte (source view, images) and unpacking gives the folder's files. Both forms have no
  broken links. `samples/10-packages` is its build (`--check`).
- Packing needs a `.md` entrypoint: mdq refuses a `.mdq` entrypoint inside a package ("the entrypoint must be a
  Markdown file (.md)"), so the R1-R5 samples, whose entries are text `.mdq` files, cannot be packed as they are.
- "**Hostile-archive fixtures fail safely**" = 13 committed archives in `tests/fixtures/r6/hostile/` (made by
  `make_hostile.py`): `..` and absolute names, backslashes, duplicates, a symbolic link, a 200 MiB zip bomb, a
  truncated archive, not a zip, no manifest, a manifest that is not `format: mdq`, an entrypoint that escapes or is
  missing, a YAML alias bomb in the manifest. For each, through the API: listed as a package; the package, `p/` and
  `p/document.md` render as ONE diagnostic at the package's path (`state: broken`); nothing of it is served (image,
  source), approval and unlock refuse; nothing is written anywhere under the temporary folder (sizes compared before
  and after) or at the absolute name; another document still renders; `mdq-reader check` reports the same. A hostile
  archive inside an encrypted package fails the same way after the right key, and the key is not kept.
- "**Wrong or missing key shows a clean error**" = missing: the card (`needs_key`, the hint, not a problem); wrong
  passphrase, wrong identity, a passphrase for an identity-encrypted file and the reverse, an identity mdq cannot
  parse, text that is not an identity, a damaged encrypted file: each one diagnostic in the unlock answer (HTTP 200),
  the package stays locked, and the key appears neither in the answer nor in the audit log.
- A damaged `.mdq.age` ("the encrypted data was modified or truncated") is no longer shown as "unlock it": the unlock
  hint is given only when mdq says no key was given.
- No network: rendering every document of `samples/10-packages` in both modes, before and after unlocking, with the
  network on and every host trusted, never calls the transport and never resolves a name.
- Browser tour (Chromium here, WebKit on macOS): folder -> package link -> image from the package -> member link ->
  Back; a hostile package shows one problem and "cannot be opened"; the files list still works; the encrypted package
  shows the card, a bad identity gives a message, the passphrase shows it.

**Open**
- WebKit could not run in the development container. The gate needs one run on macOS:
  `uv run playwright install webkit && uv run pytest -q -m browser`.

## R6.6 Sample age identity (after review)
- Victor asked for an age key to try. `samples/10-packages/keyed.mdq.age` is the report encrypted to the X25519
  identity in `samples/10-packages/sample-identity.txt`, which is published on purpose (its first line says so).
  Paste the file into the identity box to unlock it. Built (and re-encrypted only when its plaintext changes) by
  `scripts/build_sample_packages.py`.
- The mdq library only decrypts (`PackageFS(data, identities=, passphrase=)`); it has no writer. Packages are
  encrypted with the `age` tool (or `rage`, or `pyrage` from Python): the whole `.mdq` ZIP becomes one age file.
- A package explorer in the files list was built and parked on branch `r6.6-explorer` (Victor: not now).

## R7 plan (decided 2026-12-13)
- Built unsupervised on the epic branch `r7`: one PR per feature into `r7`, then one PR `r7` -> `main`.
- **Changed from the roadmap doc** (agreed with Victor 2026-12-13): the doc said M7 ports the backend to Rust
  (comrak + ammonia). Instead, R7 is a **thin Tauri shell** around the same page, with the same Python server bundled
  as a "sidecar" (a child process the app starts). Reasons: no second renderer to keep in step; bundling Python is
  the riskiest part, so it is tackled first, before more features are built on it.
- **Later, the same page and server also become a hosted web app.** So the page must never assume it runs on the
  desktop. Decision: **the page gets no native API at all** (no Tauri `invoke`, no `window.__TAURI__`). Everything
  desktop-specific (open dialog, menus, links to the outside, starting and stopping the server) lives in the Rust
  shell, and the shell talks to the backend only through the sidecar protocol (R7.1). The page stays a plain web
  page served by the server, unchanged. This also keeps native powers away from the one place that shows
  untrusted documents.
  - Sacrifice: features that need the page to ask the shell for something (e.g. a "Save as" button inside the page)
    are not possible yet. When one is needed (editing, v2), add ONE small `host.js` module with a browser and a
    desktop implementation, chosen at start-up, like `api.js` is for the server.
- Out of scope (v2 or undecided): editing, sync, how the web app and the desktop app "connect", code signing and
  notarisation, auto-update.
- Features: R7.1 sidecar, R7.2 Python bundle, R7.3 Tauri shell, R7.4 desktop behaviour (links, menus, title),
  R7.5 gate (earlier browser tests against the bundled build).

## R7.1 Sidecar
**Decisions**
- `python -m mdq_reader.sidecar PATH [--root DIR]` runs the same locked-down server as `mdq-reader serve` (127.0.0.1,
  per-launch token, Host/Origin checks, CSP). No new console script: the sidecar is internal, not a product CLI.
- **Handshake**: exactly one line on stdout, `MDQ-READER-READY {json}` (protocol 1: url, port, root, entry,
  version) once the server accepts connections, or `MDQ-READER-ERROR {json}` (code, message) and exit 2. Nothing
  else ever goes to stdout; logs go to stderr. The shell opens `url` (token in the `#t=` fragment, as before).
- **It can never outlive the app**: it stops when its stdin is closed. The shell keeps that pipe open and never
  writes to it, so when the shell exits or crashes the OS closes it. Works the same on macOS, Linux and Windows
  (no parent-PID polling). SIGTERM and Ctrl+C also stop it.
- One sidecar per opened file or folder (per window). The server's root is fixed at launch, as with `serve`, so
  nothing in the server had to change; opening something else starts another sidecar.
- `--self-test` checks a build has what it needs (mdq's compiled core with the rich profile, the page and its
  vendored KaTeX and Mermaid, a real render, the server stack) and prints JSON. Used to test the bundle (R7.2).
- `launch.py` now holds `locate`, `default_root` and `bind_loopback`, shared by `cli.py` and the sidecar, so the
  app never imports the development tool (tested). `cli.py` re-exports the old names.
- Settings, grants and the audit log stay in `~/.mdq-reader` (or `$MDQ_READER_HOME`), shared with `serve`.

**Open**
- On macOS an app would normally keep settings in `~/Library/Application Support/`. Kept `~/.mdq-reader` so the
  dev server and the app share settings; can move later.

## R7.2 Python bundle
**Decisions**
- **PyInstaller, one folder.** `uv run python scripts/build_sidecar.py [--check]` freezes `desktop/sidecar_main.py`
  (which just calls `mdq_reader.sidecar.main`) into `desktop/src-tauri/sidecar/mdq-reader-sidecar/`: a launcher
  program plus `_internal/` holding a Python interpreter, the reader, the page and its vendored assets, mdq's
  compiled core and every dependency. Nothing has to be installed on the user's machine. About 60 MB on Linux.
  - Not "one file": that unpacks itself to a temporary folder on every launch (slower start; antivirus tools dislike
    it). Not python-build-standalone + a copied virtualenv: more moving parts for the same result.
  - Package data is collected explicitly (`--collect-data mdq_reader`, `--collect-all mdq`) and uvicorn's
    name-based imports (`--collect-submodules uvicorn`). Dev tools are excluded, and so is `mdq_reader.cli`.
- The build is for the machine it runs on (a Mac builds the Mac app; there is no cross-building). The folder is
  ignored by git.
- `--self-test` gained an `https` check: Refresh (R5.4) needs truststore's native bindings to read the operating
  system's trust store; the check builds the TLS context (no network).
- Tests (`-m bundle`) build the bundle into a temporary folder once per run (about 15 s here), then run the frozen
  program with a clean environment (no virtualenv, no PYTHONPATH): self-test, a rich sample served end to end, the
  protocol error, no dev tools inside. `MDQ_READER_SIDECAR=path/to/program` tests an existing build instead.

**Open**
- macOS will refuse to run an unsigned app downloaded from the internet. Building it yourself is fine; signing and
  notarisation (an Apple Developer account) are out of scope for R7.

## R7.3 Tauri shell
**Decisions**
- Tauri 2 (2.13), in `desktop/src-tauri` (Rust). How to build and run it: `desktop/README.md`.
- **What the shell does**: a small start window ("Open file…", "Open folder…"), or the path given on the command
  line; for each opened file or folder, one sidecar and one window on its address; the sidecar is stopped when its
  window closes and when the app quits. On macOS the app stays open with no window (as Mac apps do) and clicking
  the Dock icon shows the start window again.
- **Permissions**: our two commands are declared in `build.rs`, so they are denied unless a capability allows
  them. `capabilities/start.json` gives them to the window labelled `start` only. Document windows (`doc-1`, ...)
  load `http://127.0.0.1:PORT/` and have no capability at all; their CSP (`connect-src 'self'`) also blocks the IPC
  channel. `withGlobalTauri` is on so the start page can call `invoke` without a JavaScript bundler.
- The window title is the opened file or folder's name (R7.4 makes it follow the page).
- The start page has its own CSP (`default-src 'self'`, IPC only).
- **Finding the backend**: `MDQ_READER_DEV_PYTHON` (`python -m mdq_reader.sidecar`, for development: Python changes
  show without rebuilding), else `MDQ_READER_SIDECAR` (a built program), else the bundled one in the app's resources
  (`sidecar/mdq-reader-sidecar/`). `build.rs` creates an empty `sidecar/` folder so the app compiles before the
  backend is built; it then says "the reader's backend is missing" instead of failing.
- **Handshake checks**: protocol must be 1, the URL must be on `127.0.0.1:<port>`; an error line, garbage, an early
  exit or 90 s of silence is a native error box, and the child is stopped (dropping the `Sidecar` stops it).
- `--sidecar-check PATH` runs the shell's own sidecar code with no window and prints JSON, so Python tests can check
  the Rust side on any machine (CLAUDE.md: all tests are Python).
- Icon: drawn by `scripts/make_app_icon.py` (no dependencies), turned into platform icons with `cargo tauri icon`.
- Identifier `dev.mdq.reader`, product name "MDQ Reader", binary `mdq-reader-app`.

**Sacrifices**
- No signing or notarisation: the app runs on the Mac that built it; a downloaded copy is blocked by Gatekeeper.
- No file associations yet (double-clicking a `.mdq` in Finder): needs macOS "open file" events; can follow.
- Tests drive real windows only on Linux (xvfb): the app is SIGKILLed and SIGTERMed and its sidecar must go. The
  GTK Open dialog itself was checked by hand (the start window's button opens it); the macOS run is by hand.

## R7.4 Desktop behaviour
**Decisions**
- **Links** (`desktop/src-tauri/src/links.rs`): a document window may only load its own server's pages (same
  scheme, host and port). `https`/`http` links to websites and `mailto:` go to the default browser or mail app.
  Everything else is refused: other local addresses (another sidecar or another program's server: `127.0.0.1`,
  `localhost`, `*.localhost`, `::1`, `0.0.0.0` on any port), `file:`, `javascript:`, `data:`, custom schemes.
  The page is unchanged: it still calls `window.open(url, "_blank")`; the shell intercepts both new-window requests
  (always denied as windows) and in-window navigation. `--classify-link ORIGIN URL...` prints the decision (tests).
- **Window title** follows the page's own title (`guides/setup.md · mdq-reader`), so it changes as you navigate.
- **Menus**: File (Open File… Cmd+O, Open Folder… Shift+Cmd+O, Close Window), Edit (undo, redo, cut, copy, paste,
  select all; on macOS a web view needs these menu items for Cmd+C to work), Window (minimise, full screen), and on
  macOS the app menu (About, Hide, Quit).
- **Finder "Open With" / double-click**: `.mdq` files are associated with the app (role Viewer). `.md` is not: the
  app should not claim every Markdown file on the machine. On macOS the file arrives as an "opened" event; on
  Linux and Windows as a command-line argument (both open a window).
- The Mac and Windows builds were type-checked here (`cargo check --target aarch64-apple-darwin`, and
  `x86_64-pc-windows-msvc`); only Linux was run.

**Sacrifices**
- A second launch on Linux/Windows (e.g. double-clicking another `.mdq`) starts a second app process rather than
  a new window in the first. macOS does not have this problem. A single-instance plugin can fix it later.
- No "Recent files" menu, no Reload menu item (the page has Reload).

## R7.5 Gate
Roadmap M7 gate: "Installable on target platforms; every earlier milestone gate re-run on the Tauri build; security
review done".

**How each part is met**
- "**Every earlier milestone gate re-run on the Tauri build**": the app's backend IS the frozen program, so the
  gates run against it. `MDQ_READER_GATE_SIDECAR=<program>` makes the shared `serve` browser fixture start the
  frozen program the way the app does (`tests/r7_helpers.py`); `test_r7_5_gate.py` re-runs the R1-R4 browser gates
  and browser feature tests that way (14 files; here 42 passed in Chromium, WebKit skipped). R5 and R6 gates use
  test doubles (clock, fake network), so their essentials are checked through the frozen program's API instead:
  default deny and no fetch on open; packages, wrong key, passphrase and identity unlock, a hostile archive.
  The page shown in the app's window is the same page from the same server, so what the browser gates check is
  what the window shows. The window itself (WebKit on macOS) is checked by hand (see Open).
- "**Installable**": Linux `.deb` built and its installed backend starts (`--sidecar-check`). macOS: `cargo tauri
  build` makes `MDQ Reader.app` and a `.dmg` on Victor's Mac (not possible here: no macOS). The Mac and Windows code
  type-checks. Windows is not built or tried.
- "**Security review**", below.

**Security review (R7 changes)**
- *Document windows have no native powers.* No capability names them; our commands are denied by default
  (`build.rs` app manifest) and allowed only for the `start` window; the page's CSP (`connect-src 'self'`) also
  blocks Tauri's IPC channel. `withGlobalTauri` puts a `window.__TAURI__` object in every window, but calls from
  document windows are refused, and document HTML cannot run scripts anyway (sanitised, `script-src 'self'`).
- *Navigation is pinned*: a document window loads only its own `127.0.0.1:PORT`; no second webview is ever created;
  other local servers and non-web schemes are refused (tested list of 20 URLs).
- *The token never appears on a command line or in a terminal.* The app gets it through the stdout pipe and puts
  it in the window's URL fragment (never sent over HTTP, removed from the address by `api.js`). Other local users
  can reach the port but not the token. Host/Origin checks and CSP are unchanged from `serve`.
- *No orphaned servers*: the sidecar stops when the pipe closes; tested by SIGKILL and SIGTERM of the app.
- *Environment overrides* (`MDQ_READER_DEV_PYTHON`, `MDQ_READER_SIDECAR`) let whoever sets the app's environment run
  another program as the backend. Not an escalation: they can already run programs as the user. Kept in release
  builds so the installed app can be tested against a development backend.
- *Finder "Open With" on a downloaded file*: the root is the file's folder (or its outermost `.mdq.yaml` project),
  as for `serve FILE`. A hostile `.mdq` in `~/Downloads` can import other text files from `~/Downloads` and show them
  to the user. Nothing leaves the machine without the user (network off by default, refresh needs approval, images
  only from the root, external links only on click). Accepted for now; see Open.
- *Unsigned app*: macOS integrity checks (Gatekeeper, notarisation) are not used. Building it yourself is fine.

**Open**
- **Victor's Mac run**: build and use the app (`desktop/README.md`), and the WebKit browser gate:
  `uv run python scripts/build_sidecar.py && MDQ_READER_SIDECAR=desktop/src-tauri/sidecar/mdq-reader-sidecar/mdq-reader-sidecar uv run pytest -q tests/test_r7_5_gate.py`.
  Things only a Mac shows: the start window, Open dialogs, Cmd+C/Cmd+O, external links opening Safari, Dock reopen,
  double-clicking a `.mdq`, and that WKWebView loads `http://127.0.0.1` (App Transport Security allows local
  addresses, as `cargo tauri dev` relies on).
- Possibly narrower roots for files opened from Finder (e.g. only the file itself unless it has a `.mdq.yaml`
  project): a product decision.
- Signing/notarisation, Windows build, single-instance on Linux/Windows, auto-update: later.

## R8 plan (Roadmap 2, started 2026-12-13)
- Built unsupervised on the epic branch `r8`: one PR per feature into `r8`, then one PR `r8` -> `main` for review.
- Scope from the Roadmap 2 doc (R8 tab): settings location, recent files, one app at a time, reload, reopen
  windows, gate. Distribution (signing, Windows builds, PyPI) stays deferred. Desktop-only code stays in the Rust
  shell; the page keeps no native API (R7), so a hosted web app can share it later.
- **D4 (decided by Victor 2026-12-13): encrypted packages are allowed in Recent files, by path only.** The key or
  passphrase is never stored; it is asked again each time (R6.4 keeps keys in the server's memory only).

## R8.1 Settings location
**Decisions**
- The user's folder (settings, approvals, audit log) is the OS's settings folder for the app, named after the Tauri
  identifier: macOS `~/Library/Application Support/dev.mdq.reader`, Linux `$XDG_CONFIG_HOME/dev.mdq.reader`
  (`~/.config/...`), Windows `%APPDATA%\dev.mdq.reader` (roaming). Python finds it with `platformdirs`
  (`host/userdir.py`); the shell repeats the rule in `desktop/src-tauri/src/appdir.rs` for its own files (R8.2,
  R8.5). `mdq-reader-app --app-dir` prints the shell's answer and a test compares the two.
  - Not Tauri's `app_config_dir()`: it needs a running app and does not know `MDQ_READER_HOME`.
- `MDQ_READER_HOME` still overrides it, for the dev `serve`, the sidecar and the shell alike.
- **One-time move**: when the server starts (sidecar or `serve`) and `MDQ_READER_HOME` is not set, the files of
  `~/.mdq-reader` are copied into the new folder. A file the new folder already has is never overwritten. Only
  regular files directly in the folder are copied (no links, no sub-folders). The old folder stays where it was
  with a `MOVED.txt` note saying where the files went; the note also marks the move as done, so it never runs
  twice. A failure is reported on stderr and the reader starts anyway.
  - Copy, not move: if anything goes wrong the old folder is still complete, and an older build of the app keeps
    working.
- `policy.default_user_dir()` stays pure (no folder created, no copy); only the server's start-up calls
  `userdir.prepare()`.
- Changed an R5.1 test: it asserted the old default (`~/.mdq-reader`).
- Fixed on the way: `python -m mdq_reader.cli` failed (the `__main__` guard was in the middle of the file).

## R8.2 Recent files
**Decisions**
- The shell keeps `recent.json` in the app's folder (R8.1): up to 10 entries, newest first, each `{path, kind,
  opened}` (`kind` = file, folder or package; `opened` in seconds since 1970). Paths are stored absolute and real
  (links resolved), so the same file opened two ways is one entry.
- Something is remembered only once its window has opened (the server started), so a path that fails to open
  never enters the list.
- **Missing paths** stay in the list, greyed: disabled in File > Open Recent, and in the start window with a
  Remove button. The list is not pruned by itself (a disconnected drive comes back); entries fall off the end.
- **D4**: encrypted packages are listed by path; their passphrase or key is asked again (never stored).
- File > Open Recent lists the entries ("name — folder", `~` for the home folder) and Clear Menu. The submenu is
  refilled whenever the list changes. The start window shows the same list (name, kind, folder).
- The start window gets three new commands (`recent_list`, `open_recent`, `forget_recent`), declared in
  `build.rs` and allowed only for the `start` window. `open_recent` opens only a path that is in the list.
  Document windows still have no commands. The R7.3 test that listed the start window's permissions was updated.
- **Never trusted**: the file is the user's and may be damaged. Reading never fails: bad JSON, another version,
  relative paths, duplicates, more than 10 entries or a file over 1 MiB are dropped (an empty list at worst).
  Writing is atomic (temporary file, flushed, renamed) and private (0600, folder 0700); a test stops the program
  between writing the temporary file and renaming it and finds the old list intact.
- `mdq-reader-app --recent-check list|add PATH...|remove PATH|prune|clear` runs the same code with no window
  (tests).
- Known gap: on Windows, paths would be shown with the `\\?\` prefix that `canonicalize` adds (Windows builds are
  deferred).

## R8.3 One app at a time
**Decisions**
- `tauri-plugin-single-instance` (Tauri 2), registered first. A second launch hands its command line and working
  folder to the running app and exits with 0; the running app opens the path in a new window (a relative path is
  resolved in the second launch's folder), or shows the start window if no path was given.
- On Linux the plugin uses the session D-Bus (a name derived from the app identifier); on Windows a named mutex
  and a hidden message window. Enabled on macOS too, where the system already sends a second open to the running
  app (RunEvent::Opened, R7.4); there it only catches a second launch from a terminal.
- The JSON checks (`--app-dir`, `--sidecar-check`, `--classify-link`, `--recent-check`) run before the app is built,
  so they never talk to a running app.
- Tests run each scenario inside its own `dbus-run-session` and `xvfb-run`, so they never reach a real session's
  app. Windows is not tested here (Windows builds are deferred).

## R8.4 Reload
**Decisions**
- View > Reload (Cmd+R on macOS, Ctrl+R elsewhere) reloads the document window in front with the web view's own
  reload, exactly like a browser's Reload. The start window is not reloaded.
- **The page keeps its token** across a reload: `api.js` keeps it in `sessionStorage` for the tab's (window's)
  lifetime, as since R1.4. No change was needed.
- **Small page change (not desktop-specific)**: the address now names the document being read, `/?doc=<path>`,
  unless it is the launch document (which keeps `/`). Before, the address was always `/` and a reload went back to
  the launch document. Needed by R8.5 too: the shell reads the document of each window from its address. The
  query is only a hint for the page: the server checks the path against the root as for any request (a test
  tries `?doc=../secret.md`). A hosted web app gets shareable links to a document for free.
  - Deviation from the Roadmap 2 doc ("nothing changes in the page"): needed for the window to come back on the
    same document; the page still has no native API.
- The page's own Reload button and `r` key (R1.4: re-render without reloading the page) are unchanged.

## R8.5 Reopen windows
**Decisions**
- `session.json` in the app's folder lists the document windows: `{path, document, width, height, x, y}` (path =
  what the window opened, real path; document = the page's `?doc=` from R8.4, or null for the launch document;
  logical pixels). `desktop.json` holds `{"reopen_windows": true}`, switched by File > Reopen Windows at Launch.
- **Kept up to date while the app runs**, not only at quit: when a window opens, when its page shows another
  document (the title changes), when it moves or is resized (at most once a second), and at exit if windows are
  still there. So Quit from the Dock, a crash or a forced stop still leave the last state.
  - Not "write at quit only": macOS Quit closes no window first and a crash runs nothing.
- **Closing a window** removes it from the session. Exception: closing the last document window on Linux and
  Windows, which is how the app quits there, keeps it (like Quit on macOS keeps every window).
- **At launch with no path**: the windows come back with their size, position and document. A path that is gone
  is skipped and listed in one notice. A position that no longer lands on any screen is dropped (the system
  places the window). Reopened windows do not reorder Recent files. With nothing to reopen, or the setting off,
  the start window shows. **With a path** (command line, Finder): only that path opens.
- **Encrypted packages come back locked**: only the path is stored (D4); the key lived in the old server's memory.
- **Never trusted**: a damaged file reopens nothing; relative paths are dropped; a document with `..`, a leading
  `/`, a backslash, control characters or empty parts is dropped (the window opens its launch document); sizes
  are clamped (480 x 360 up to 20000), absurd positions dropped; at most 20 windows. The server checks the
  document path again anyway. Writes are atomic and private, like recent.json.
- `mdq-reader-app --session-check write JSON | plan | reopen on|off` runs the same code with no window (tests).

## R8.6 Gate
Roadmap 2 R8 gate: "Recent list survives restart and drops missing files; old settings migrate once; one process on
a second launch; dev serve still works".

**How each part is met** (`tests/test_r8_6_gate.py`, plus each feature's tests)
- Runs as the shipped app does: the **frozen backend** (R7.2) and no `MDQ_READER_HOME`, so the shell and the server
  must find the same folder by themselves (Linux: `XDG_CONFIG_HOME`).
- "**Old settings migrate once**": the frozen backend copies `~/.mdq-reader` into the app folder; a second start
  copies nothing; the old folder stays with its note.
- "**One process on a second launch**": open a folder, launch again with another path: the second launch exits 0,
  one app runs, two windows show (virtual display, private D-Bus session).
- "**Recent list survives restart**": stop the app, launch it with no path: both windows come back on their
  documents, and Recent lists both, newest first.
- "**Drops missing files**": read as "missing files are not opened". A gone path stays in the list, greyed with
  Remove (as the R8 tab's workflow says), and is skipped with a notice when windows reopen. `prune` exists for
  the shell's own use but the list is never pruned behind the user's back.
- "**Dev serve still works**": `mdq-reader serve` uses the same folder (R8.1 test); the whole suite passes.
- R8.4's browser tests also pass against the frozen backend.
- Fixed on the way: the R8.3 window tests counted every `mdq-reader-app` on the machine; they now count only their
  own session's.

**Security review (R8 changes)**
- *The start window gained three commands* (`recent_list`, `open_recent`, `forget_recent`). Still denied to
  document windows (only `capabilities/start.json` names them, for the `start` window). `open_recent` opens only
  a path already in the list, so even the start page cannot open arbitrary paths through it.
- *New files written by the shell* (`recent.json`, `session.json`, `desktop.json`) hold paths and window geometry
  only, never keys, passphrases or content (D4). Private (0600 in a 0700 folder), atomic, size-capped when read,
  and every field checked when read.
- *The page's `?doc=` address* is only a hint: the server checks the path against the root as for every request.
  The token still lives in the fragment and `sessionStorage`, never in the query.
- *Single instance*: a second launch can only ask the running app to open a path or show the start window, the
  same as a double-click. On Linux this goes over the user's session D-Bus, which other users cannot reach.

**Open**
- **Victor's Mac run** (by hand): settings moved to `~/Library/Application Support/dev.mdq.reader`; Open Recent and
  the start window list; Cmd+R after editing a file elsewhere; quit with three windows and relaunch; the Reopen
  Windows setting; plus `uv run pytest -q` (WebKit).
- *Build targets*: `cargo tauri build` makes only the `.app` (`bundle.targets: ["app"]`). The DMG is opt-in
  (`--bundles app,dmg`) because its Finder layout step failed on Victor's Mac with "Resource busy"; `CI=true` skips
  that step. Distribution is deferred, so nothing needs the DMG yet.
- Windows: `\\?\` path prefixes in Recent, single instance untested (Windows builds deferred).

## R9 plan (asked for by Victor 2026-12-13, started 2026-12-14)
- A VS Code-like side: an **activity bar** of big icon buttons that switch the side pane, a hierarchical
  **Explorer** of the project, a **Projects** view, and drag and drop. Inserted as R9, before dark mode; the later
  Roadmap 2 epics move down by one (the Roadmap 2 doc still shows the old numbers).
- **A project** (Victor): a folder of many files, linked or not, at any depth, like an Obsidian vault or a Loop
  workspace. Today's "open a folder" (R2.1) is opening a project.
- **Dropping files onto the Explorer copies them into the project** (Victor's choice, 2026-12-13). It only ever
  creates files; a name already taken becomes "name 2". Dropping onto the start window opens what was dropped.
- **The page still has no native API** (R7 plan). Everything is plain web code, so a hosted web app can share it:
  a drop on the Explorer uploads the files to the reader's own server, which writes them; the Projects view asks
  the shell to switch project through a link only the shell acts on (R9.3).

## R9.1 Activity bar
**Decisions**
- A column of icon buttons left of the side pane: Explorer and Projects switch the pane; the gear at the bottom
  is the same as the Settings button (its pressed state follows the Settings view however it was opened).
  Clicking the view already shown hides the pane, as in VS Code; the `b` key does the same (VS Code's Cmd+B is
  the browser's own shortcut, and the page's keys have no modifiers).
- The page's outline ("On this page") stays inside Explorer, under the files, as VS Code's Outline does.
- Icons are inline SVG in index.html (nothing loaded, CSP unchanged); each button has a text name for screen
  readers and a tooltip.
- The view and whether the pane is open are remembered in `localStorage` (per server address; a damaged value
  is ignored).

## R9.2 Explorer
**Decisions**
- The Explorer lists **every** file and folder of the project (`GET /api/tree?all=true`, `project.list_files`),
  at any depth (up to 32 levels, 5000 entries: folders count too), not only documents: images, data and files
  copied in (R9.5) must show. Same exclusions as R2.1: hidden entries (`.git`, `.mdq.yaml`), symbolic links,
  `node_modules`/`target`/`venv`/`__pycache__`. Empty folders show. `/api/tree` without `all` is unchanged.
- Kinds: `dir`, `doc` (`.md`, `.mdq`), `package`, `data` (what the source view shows: yaml, json, csv, ...),
  `image`, `other`. Documents and packages open in the reader; data files open in the source view; images and
  other files are listed, greyed, and not opened (the reader is not an image viewer).
- Icons: small inline SVGs built with DOM calls (folder, Markdown, `.mdq`, package, table, image, file).
- Folders open by default; the ones the user folds are remembered per project name in `localStorage`. Opening a
  document unfolds the folders that lead to it. "Collapse folders" (button next to the project name) folds all.
- The earlier tests' `.file` buttons are still documents only; data files are `.data-file`, the rest `.other-file`.

## R9.3 Projects view
**Decisions**
- **The user's projects are the folders in the shell's `recent.json`** (R8.2): every folder opened before. The
  shown project comes first (even when not in the file, e.g. `mdq-reader serve`). `GET /api/projects` (token
  needed) reads the file read-only and tolerantly (damaged, linked or over 1 MiB: ignored); at most 10. Packages
  and single files in the recent list are not projects.
  - Not a separate "projects" file: one list to keep, and File > Open Recent and the Projects view always agree.
- **Switching (desktop app only)**: clicking a project asks the app to show it: its window is focused if it is
  open, otherwise it opens in a new window. "Open folder…" shows the Open Folder dialog.
  - **How the page asks the app without a native API**: it navigates to `/_desktop/open-project?path=P` or
    `/_desktop/open-folder` on its own server. The shell's navigation hook (R7.4) classifies same-origin
    `/_desktop/...` as a desktop request, acts on it and cancels the navigation, so the page stays as it was.
    Only in-window navigations count, never new-window requests (which is how a document's own links open), and
    `open-project` only acts on a path that is a folder in the recent list. So the worst a request can do is what
    File > Open Recent / Open Folder… already do.
  - `can_switch` in the answer says whether the page runs in the app (the sidecar starts the server with
    `desktop=True`). In a browser the list is information only, and if a `/_desktop/` request reaches the
    server anyway it answers 204 No Content, so the browser stays on the page.
  - This is a first, narrow piece of the host interface planned for the end of Roadmap 2 (R21 in the doc).
- A missing project is greyed and cannot be clicked.

## R9.4 Drop on the start window
**Decisions**
- Files and folders dropped on the start window open as if picked with Open file… / Open folder…: one window
  each, in the order dropped. At most 10 at once (dropping a big folder's contents by mistake must not start
  hundreds of servers); paths that are gone or over the limit are listed in one message.
- The shell takes the drop natively (`WindowEvent::DragDrop` on the window labelled `start`), so it gets real
  paths. No new command or permission for the page. While something is dragged over it, the shell switches a
  highlight on the start page with one line of script (the start page is the app's own page; document windows
  never get script from the shell).
- `mdq-reader-app --drop-check PATH...` prints what a drop would open (tests).

## R9.5 Drop on the Explorer to copy
**Decisions**
- Victor's choice (2026-12-13): dropping files or folders on the Explorer **copies** them into the project. The
  originals stay where they were. Nothing is ever overwritten: a taken name becomes "name 2", "name 3", ...
  (the suffix is kept: `notes 2.md`, `secret 2.mdq.age`). A dropped folder that clashes becomes "Folder 2" and
  its files go into it.
- The target is the folder under the pointer: a folder row is that folder, a file row is the folder it is in,
  anywhere else in the Explorer is the project's top folder. The row is highlighted while dragging.
- **The page copies through the server, not the shell.** Document windows hand drops to the page
  (`disable_drag_drop_handler`), which reads the dropped files and folders with the browser's own APIs
  (`webkitGetAsEntry`, supported by WebKit and Chromium) and sends them one at a time:
  `POST /api/folders?folder=&name=` creates a folder, `POST /api/files?folder=&name=` sends one file as the raw
  request body. The same code works in a browser (`mdq-reader serve`) and in the app, and the page still gets no
  native API. The start window keeps the shell's handler (R9.4: there a drop opens).
  - Raw body, not multipart: no extra dependency (python-multipart) and the server streams it to disk.
- **Safety** (both routes need the token and same origin, like every `/api/` route):
  - The target must be a real folder under the root, reached without symbolic links or hidden folders, and not
    a package. A name must be one plain, visible component: no `/`, `\`, `.`/`..`, control characters, leading
    or trailing spaces, or a leading dot; at most 255 bytes.
  - A file is written to a hidden temporary file in the target folder and only takes its name when complete; the
    name is reserved with create-if-absent (`O_EXCL`), so two drops at once never pick the same one. A cut
    connection or a file over the limit leaves nothing behind.
  - Limits: 200 MiB per file (refused up front when the size is announced), 2,000 files per drop (the rest is
    not copied, with a note). Copied files are ordinary files (mode 644).
- Hidden items in a drop (`.DS_Store`, `.git`) are skipped and counted in the note. An item that is refused is
  reported in the note ("1 not copied (name: reason)") and the rest is still copied.
- After a drop the Explorer reloads, and one line under it says what happened.

**Sacrifices**
- No progress bar for big drops: the note says "Copying into X..." until it is done.
- No undo. The copies are new files the user can delete in Finder; nothing of theirs was changed.
- No dragging inside the Explorer (moving files around the project). Possible later with the editing epics.

## R9.6 Gate
**Checks**: the whole suite on Linux (Chromium; desktop window tests under xvfb), ruff, `cargo build`. WebKit and the
Mac app are Victor's run (the container cannot install WebKit).

**Security review of R9**
- New ways in: `GET /api/projects`, `POST /api/files`, `POST /api/folders` (all behind the token, Host and Origin
  checks of every `/api/` route), `/_desktop/...` navigations (taken by the shell, R9.3), and drops (R9.4, R9.5).
- `/api/projects` shows the page the absolute paths of folders opened before. The page is ours; document HTML is
  sanitised and runs no script, so a document cannot read them.
- A document cannot copy files: copying needs a real drop by the user, or the token, and documents get neither.
  A document link to `/_desktop/...` opens as a new-window request, which the shell never treats as a desktop
  request (R9.3).
- Copies stay under the root (checked per path component: no links, no hidden folders, no packages) and never
  replace a file (`O_EXCL`). Known limits, accepted: someone who can already change the project folder could swap a
  checked folder for a link between the check and the write (they could write there anyway); a crash mid-copy can
  leave a hidden `.mdq-reader-copy-*` temp file; Windows-only reserved names (`CON`, `NUL`, ...) are not checked
  (Windows builds are deferred).
- Start-window drops open at most 10 windows; paths go through the same open path as File > Open.

**Not done in R9** (possible later): moving or renaming files inside the Explorer, a progress bar for big drops,
undo, multi-select. The Roadmap 2 doc still numbers dark mode as R9; later epics move down by one.

## R9.7 Fixes from Victor's Mac run
- **Settings folder on macOS ignores `XDG_CONFIG_HOME`.** Recent platformdirs (4.14.10 here) honours XDG variables
  on macOS too, while the shell (appdir.rs) uses `~/Library/Application Support` always. A Mac with
  `XDG_CONFIG_HOME` set would have split the settings in two. `userdir.app_dir` now writes the macOS folder out
  itself; Linux and Windows are unchanged.
- **Desktop tests use the newest build.** `find_app` (tests/test_r7_3_shell.py) took `target/debug` before
  `target/release`, so an old debug build hid the new `cargo tauri build` and the R9.3/R9.4 shell tests ran
  against old code (deliberate edit of that existing test helper). It now takes the most recently built one;
  `MDQ_READER_APP` still overrides.
- **R9.2 folded-folders test waits for the save**: the browser fires `toggle` a moment after the click, and a fast
  reload could come first (deliberate edit of the R9.2 test). The app behaves the same.

## R9.8 WebKit drop fix (Victor's run)
- WebKit gave the R9.5 test's dropped files a file-system entry with no file behind it ("Path does not exist").
  A dropped file is now always read with `getAsFile()` (every browser gives it during the drop); entries are used
  only for folders, and for a file only if there is no file object at all.
- I could not run WebKit here; the fix is checked in Chromium with entry-like objects (tests/test_r9_8) and needs
  Victor's WebKit run.

## R9.9 Desktop tests never touch the user's app folder
- On Victor's Mac an old build ignored `--drop-check` and started for real, so test files were saved in his
  real reopen list (the app then reported them missing at launch). The R9.3/R9.4 tests now set `MDQ_READER_HOME`
  to a temporary folder, as the older desktop tests already did.

## R9.10 Start window laid out at the wrong width (Victor's Mac)
- At launch, the "not reopened" message was shown while the start window was still being built; on Victor's Mac
  that window's page was then laid out wider than the window. The message now comes 1.5 s after the windows exist.
  Not reproducible here (Linux); a likely cause, to be confirmed on the Mac.

## R9.11 "No longer there" is said once (Victor: "this message persists")
- The windows of last time that are gone were reported at launch but kept in session.json, so the message came
  back at every launch until a document window was opened and closed. Now a launch reports them once and rewrites
  session.json without them (`session::plan_launch`; `--session-check launch` for the tests). Windows that still
  exist are kept.

## R9.12 Start window laid out wider than itself (Victor's Mac, second try)
- R9.10 (message after the windows) did not cure it. Now, when the start page has loaded, the shell sets the
  window's size again (one pixel wider, then back), which makes WKWebView take the window's real size. Matches a
  known WKWebView startup glitch (WebKit bug 228115); not reproducible on Linux. If it persists, next step: build
  the start window hidden and show it after the resize.

## R9.13 Start window content off to the right: the real cause
- A long path in Recent (a test folder) made the start page's grid column as wide as that unbroken line, so the
  centred content slid right, past the 560-point window. Fixed in start.css (`grid-template-columns:
  minmax(0, 1fr)`): the column is the window's width and long paths are cut with "…". Test: tests/test_r9_13.
- R9.12 (re-applying the window size) was a wrong guess and is removed. R9.10 (the message after the windows)
  stays: harmless, and the message no longer covers a half-built window.

## R10 plan (Dark mode)
- Numbering: R9 became the activity bar (inserted 2026-12-14), so the Roadmap 2 doc's "R9 Dark mode" is R10 here,
  and every later doc epic moves down by one (the doc is renumbered to match).
- Features as in the doc: R10.1 colour tokens, R10.2 Appearance setting, R10.3 rich content in both themes,
  R10.4 desktop follows, R10.5 gate. No mdq change, no new package, CSP unchanged.

## R10.1 Colour tokens
- All colours live in `static/theme.css`: one light set (exactly the old colours, so light screenshots of the
  samples are pixel-identical apart from the "Rendered" time) and one dark set, chosen by `data-theme` on
  `<html>`. `color-scheme` follows, so form controls and scroll bars match.
- `app.css` and `rich.css` hold no colour literal any more (a test checks). `mdq-reader render`'s standalone page
  includes theme.css (light only) so rich.css keeps its colours there.
- Dark palette: GitHub-like dark greys with brighter accent, red, green, yellow and purple, chosen for WCAG AA on
  the dark background (checked in R10.3/R10.5).

## R10.2 Appearance setting
- Settings > Appearance: System (default, follows the computer live), Light or Dark. A change applies at once and
  is saved; there is no Save button for it.
- Stored in `appearance.json` in the user's folder (`{"version": 1, "theme": ...}`), not in settings.json: that
  file is the network policy, where a damaged file means "network off"; a damaged appearance file means "system".
  `GET/PUT /api/appearance` (token required like every /api route).
- **No white flash**: `GET /` writes the choice into `<html data-theme-choice="...">` (one of three fixed words),
  and `static/theme.js`, a classic script at the top of `<head>`, turns it into `data-theme` before anything is
  drawn ("system" through `prefers-color-scheme`). Not localStorage: each desktop window has its own server port,
  so its own storage.
- Other windows pick up a change when they are focused (they ask the server again).

## R10.3 Rich content in both themes
- Mermaid draws with its "neutral" theme on a light page and its "dark" theme on a dark one. Pictures are SVG
  images (R3.6), so CSS can't recolour them: on a theme switch the page draws the shown diagrams again from their
  kept source, swaps each image and releases the old blob. `data-rich` says `pending` meanwhile (tests wait for
  it). A diagram's own `%%{init}%%` still can't pick the theme (`theme` is in Mermaid's `secure` list); tested.
- KaTeX already uses `currentColor`; its error red is now the theme's `--bad` (`errorColor: "var(--bad)"`, set as
  a style property by KaTeX, which the CSP allows). Light errors move from #cc0000 to #cf222e.
- Links in dark documents use `--accent`; light keeps the browser's own link colours (unchanged look).
- Contrast is checked in the browser, not by token pairs: every visible text of 13 sample documents, light and
  dark, against what is really behind it (ancestor backgrounds and opacity painted on a 1x1 canvas), WCAG AA
  (4.5:1, 3:1 for large text). Disabled controls are exempt (as in WCAG). Encrypted and problem samples are left
  out (they show cards already covered by the other samples).
- Sacrifice: light `--warn` goes from #9a6700 to #8f6000. The old one gave 4.44:1 for a warning callout's title on
  its own tint. This is the only change to the light look.
- Images in documents are never filtered, dimmed or given a background in either theme (tested).

## R10.4 Desktop follows the Appearance
- The server stays the only writer of `appearance.json` (R10.2). The shell only reads it (`appearance.rs`, same
  tolerance: missing or damaged means System) and calls Tauri's app-wide `set_theme`: Light, Dark, or `None` for
  System (follow the computer). That colours the title bars, menus and dialogs; on macOS it also sets the
  appearance the windows' web views report, so `prefers-color-scheme` agrees with the page.
- When: at launch, before the first window; when a page saves a new choice; and when any window gets the focus
  (another reader or the browser version may have changed the file). Unchanged choices are skipped.
- How a page tells the app: `/_desktop/appearance` (the R9.3 mechanism; the shell reads the file, the request
  carries nothing). The page only asks when the server says it runs in the app (`desktop` in
  `GET /api/appearance`). `askDesktop` moved from projects.js to a shared `desktop.js`.
- The start window gets one more command, `appearance` (capabilities/start.json; document windows still have
  none). The shell tells it about a change with an `mdqr-appearance` event. Its colours come from `color-scheme`
  (the system's own light and dark), plus a lighter blue for the drop highlight in dark.
- Existing tests edited on purpose: test_r7_3_shell's exact permission list (+`allow-appearance`), and
  test_r10_2's `/api/appearance` answer (+`desktop`).
- Not done: a View > Appearance menu (Settings is the one place to choose); Windows not tried.

## R10.5 Gate
- Full suite on Linux under xvfb + dbus (Chromium; WebKit skipped here, run on the Mac): 1,214 passed after two
  fixes found by the gate: `appearance.py` read JSON without `parse_float=Decimal` (the R4.6 no-floats rule), and
  an R10.4 test left a request route behind that a late focus refresh could trip over.
- Security review of R10:
  - No CSP change: themes are an attribute and CSS variables. KaTeX's error colour is set through the CSSOM
    (already allowed by `style-src-attr`), not inline markup.
  - `appearance.json` is written only by the server, from a closed list (`Literal`, extra keys refused); the
    first-paint attribute is injected from that list only, never from the request. Damaged file: System.
  - Mermaid: `theme` stays in `secure`, so a document cannot pick colours or CSS (tested with a forest directive).
    Redrawing reuses the same sanitising path (`withInertStyles`, `sized`) and releases old blob URLs.
  - Desktop: `/_desktop/appearance` carries nothing; the shell re-reads the file. The start window's new
    `appearance` command returns one of three words. Document windows still have no capability.
- Mac to check by hand: WebKit tests, title bar and start window in dark, System following macOS live.

## R11 plan (Workspace layout)
- Asked by Victor on 2026-12-15 after trying R10 in the app; built as its own epic before Versions (his choice), so
  Versions and every later Roadmap 2 epic move down by one (doc and tracker renumbered).
- His points: Projects goes first and works like an Open menu (open, recent, new project; a project is a vault and
  may be shared later); a click on a project must not open a new window (Cmd+click or right-click does); the
  Explorer is the main view; the page index (outline) and Data move to a right pane with two tabs and one
  show/hide button; the top bar loses Settings (the activity bar has it); Plain and Source become view types in
  one switcher that loops (Edit joins it when editing comes); Calc gets its own switch; Reload becomes a small icon.

## R11.1 Right pane
- `#mdqr-right` holds two tabs, Outline and Data (ARIA tabs). D and the pane button show or hide the whole pane
  (same key and session memory as the R4 data panel, so the Data behaviour is unchanged).
- Data is the default tab (it was always open before), the tab the user picks is remembered on this computer
  (localStorage), and a document that waits for inputs, a refresh or a key opens Data without changing that
  preference. A tab with nothing to show is disabled; with nothing in either tab the pane hides.
- The outline left the left pane, which now shows only the project's files.
- Existing tests edited on purpose: test_r2_6 clicks the Outline tab first; test_r4_2's markup check follows the
  new element.

## R11.2 Top bar
- One view switcher (`#mdqr-view`) replaces Plain and Source: a click moves Rendered -> Plain -> Source ->
  Rendered, as Obsidian's single icon does. P and S still jump to Plain and Source; Esc leaves Source. Plain is a
  rendering mode (it re-asks the server), Source an overlay, so the switcher reads both; leaving Source from Plain
  returns to Rendered, as the loop says. Edit joins the loop when editing comes.
- Calc is a switch (same button and `aria-pressed`, styled as a track and knob). Reload and the right pane are
  icon buttons with an `aria-label`. The top-bar Settings button is gone; the activity bar's gear is now the
  Settings button itself (main.js owns it).
- Existing tests edited on purpose: `#mdqr-plain` and `#mdqr-view-source` checks now read the switcher's
  `data-view` (test_r2_4, r3_1, r3_7, r4_2, r4_5), and test_r5_1 opens Settings with the gear.

## R11.3 Projects menu
- Projects is the first activity button and reads like an Open menu: New project…, Open folder…, then Recent.
  Explorer stays the default view.
- A click on a project shows it in THIS window; Cmd/Ctrl+click (or Shift+click), a middle click, or the
  right-click menu's "Open in new window" opens a new window. A project already open in another window is brought
  forward instead (never two windows on one project). Open folder… also uses this window. File > Open Folder…
  and the new File > New Project… (Cmd+Shift+N) keep opening new windows, as menus act on the app.
- How a window switches project: each window runs its own server for its folder (R7), so the shell starts a
  server for the new folder, records the window's new origin (`Origins`, label -> origin, read by the
  navigation check instead of a captured value), navigates the window there, and only then replaces (and so
  stops) the old server. Recent and session.json follow. A failure leaves the window as it was, with a message.
  Page preferences kept in localStorage are per origin, so they start fresh after a switch (as for any window).
- `in=new` is the only parameter a request adds; anything else means this window. The request still carries no
  folder for open-folder and new-project: the shell's own dialog picks it.
- New project: a save dialog names a folder that must not exist yet (never over a file or folder); the shell
  creates it with one `index.md` ("# <name>") so the project opens on a document. Sharing projects is for later.
- The right-click menu is page HTML (Open, Open in new window), positioned with the CSSOM (allowed by the CSP);
  Esc, a click elsewhere or leaving the window closes it.
- Not tested in a real window here (no way to drive the app's navigation from the tests): the switch is covered
  by the request tests, a source check of the order (origin, navigate, sidecar), and the Mac run.
- Existing tests edited on purpose: test_r9_1 (button order), test_r9_3 (actions hidden rather than absent; the
  shell's navigation hooks now pass the window label).

## R11.4 Gate
- Full suite on Linux under xvfb + dbus (Chromium; WebKit on the Mac): 1,227 passed and one failure in
  test_r9_5: it dropped on a tree file before the tree (loaded apart from the document) had drawn it. The test now
  waits for that file; passes alone and in the suite. Edited on purpose.
- Security: no CSP change (the context menu is positioned through the CSSOM). The new requests add only `in=new`;
  New project's folder comes from the shell's own dialog and is never an existing path. Switching a window
  records its new origin before navigating, so the navigation check never accepts another server's page for a
  window that did not ask for it. Document windows still have no capability.
- The Roadmap 2 doc and the tracker are renumbered for R11 (R8-R25).
- Mac to check by hand: switching project in one window, Cmd+click and right-click, New project, the right pane
  and view switcher in WebKit.

## R12 plan (Versions)
- Victor asked to start the next epic (2026-12-15). D5 and D6 of the Roadmap 2 doc were open; the doc's
  recommendations are used, so only R12.1 changes if Victor decides otherwise:
  - D5: versions live beside the project in `.mdq-reader/versions/<file path>/` (like the R5 snapshots), also
    for a package file.
  - D6: a version is a save (with an optional note); no autosave.
- The doc's R10.x feature numbers in the Versions tab are this epic's R12.1-R12.6.
- R12 has no editor yet (R13 Source editing is next): the only thing that writes in R12 is Restore. The save API
  is built and tested now so the editors use it from day one.
- No mdq change: a version is rendered by giving mdq a file system that serves the version's bytes for the
  document and the project's files for everything else (mdq's FileSystem is any object with `read(path)`).

## R12.1 Version store
- `host/versions.py` is the only code that writes a project file's content. Per file: `original` (the bytes
  before the first change, copied once, read-only), `v0001`, `v0002`, ... (full copies, read-only) and
  `index.json` (id, time, size, SHA-256, note).
- Every write is temporary file, fsync, rename, in this order: the version's copy, the file, the index. A crash
  before the file's rename leaves the old file and a valid index; an unlisted copy may stay and is overwritten by
  the next save. A crash after it leaves the new file, which the next save keeps as "changed outside the reader".
- A file changed by another program since the reader's last version is kept as a version before the next save
  (note "changed outside the reader"), so saving never loses bytes the reader has not seen in its history.
- What may be written: documents, metadata and data files (the source view's types) and whole packages, under
  the root, reached without symbolic links, not hidden, existing already (the store never creates files).
  A member of a package is never written on its own: the package is versioned whole, and an encrypted package's
  versions are the same ciphertext (mdq has no package writer yet; editing members needs one, see R14 plan).
- A damaged history (index unreadable, wrong shape, out of order, a copy whose SHA-256 no longer matches, a
  symbolic link in its path) is reported and never repaired: saves to that file are refused until the folder is
  moved away. Nothing in the reader deletes a version.
- Sacrifice: versions are full copies (no deltas) and nothing is cleaned up yet. Open question (from the doc):
  a size limit or a "delete old versions" action that always keeps the Original.
- Sacrifice: if `index.json` is deleted by hand while copies remain, the next save starts a new history from the
  kept `original`; later copies are overwritten. Deleting the folder is the user's way to start over.
- On Windows, a directory cannot be fsynced; that step is skipped there (the rename itself is still atomic).

## R12.2 Save API
- `PUT /api/file?path=&base=&note=` with the raw bytes as the body (like R9.5's copies: no JSON, so a package's
  bytes go as they are). `base` (required) is the SHA-256 the page loaded; `/api/source` now answers it as
  `sha256` (of the whole file, also when the text shown was cut short; null for a member of a package).
- A file changed on disk since it was loaded: 409 with `current` (its hash now) and nothing written. The page's
  "keep mine or reload theirs" question belongs to the editor (R13), the first thing in the page that saves.
- Sacrifice: the doc said "a file not used by the open document" is refused. The reader cannot list everything
  a document reads without compiling it, and the source editor (R13) is meant to edit data files too, so the
  rule is "a document, metadata or data file (or a whole package) of this project", with every other check kept
  (root, no symbolic links, not hidden, exists, size limit, token, Host and Origin).
- The package store forgets a saved package at once (it would be re-read anyway, as its size or time changes).

## R12.3 Versions tab
- Victor (2026-12-15): versions are a third tab of the right pane (Outline, Data, Versions), not a separate
  panel. V opens it. Current first, then versions newest first, the Original last, with time, size and note.
- Versions exist for every document, so the tab never opens the pane by itself: a document with no outline and
  no data still opens with the pane closed (as in R11). D or V opens it on Versions then.
- Clicking a version renders it read-only: `POST /api/render` with `version`. The bytes come from the version
  store (checked against their SHA-256); mdq reads them through a file system that serves the version for the
  document and the project as it is now for everything else (imports, data, rates, snapshots). So an older
  version shows with today's data files: only the document's own text is from the past. Sacrifice, noted.
- A document in a package shows the package's versions (the package is versioned whole) and renders the same
  member from the older package; if the older package has no such member and the document was its entry, the
  older package's entry is shown.
- A banner says which version is shown ("Version 2 of <time>, read-only") with "Back to current"; Esc does the
  same. Opening another document, or Back/Forward, always shows it as it is now. Viewing writes nothing.

## R12.4 Compare
- Tick two rows of the Versions tab (Current included) and Compare: the older one is "before", the newer one
  "after", whatever order they were ticked in. The diff replaces the document view, like the source view; Esc or
  "Back to document" closes it.
- Python's `difflib.unified_diff` with 3 lines of context, line endings normalised (CRLF is not a change).
  Removed and added lines are coloured with the theme's bad and good colours at 15%, so both themes work.
- A package is compared member by member: text members as lines, other members only as "changed, not text";
  added and removed members are listed. An encrypted package needs the key given this session (R6.4); a locked
  one answers 409. At most 20,000 diff lines per answer; more is cut short and says so.
- Comparing reads only.

## R12.5 Restore
- Every row but Current has Restore; the banner over a viewed version has "Restore this version". Both ask in
  the Versions tab itself (no browser dialog, which would block the desktop window): "Restore <version> as a new
  version? The current text stays in the history." Restore / Cancel.
- `POST /api/versions/restore {path, version, base}`: the version's bytes (checked against their hash) are saved
  like any other save, with the note "restored from the original" / "restored from version N". The history grows
  by one; the Original and every other copy are untouched. `base` is the current hash from the list: if the file
  changed on disk since, 409, nothing written, and the list is shown again (with "changed outside the reader").
- After a restore the document is shown as it is now, the Explorer is refreshed and the status says which new
  version was written. A package is restored whole.

## R12.7 App icon
- Victor (2026-12-15) chose concept L3 (a Q with a quill and inkwell, enlarged) and asked for it right after
  the current epic. Added as the last feature of R12 rather than a new epic, so the later epics keep their
  numbers.
- Source: `desktop/icon-src/icon.png` (1024x1024, transparent margin, rounded tile and shadow drawn in) and
  `icon.svg`. The SVG uses filters for its watercolour texture, so the platform icons are made from the PNG.
- `scripts/make_icons.py` (Pillow, run with `uv run --with pillow`, never needed by the app) writes the PNG
  sizes tauri.conf.json lists, `icon.icns` and `icon.ico`: the same files `cargo tauri icon` makes for these
  entries, without installing tauri-cli. `scripts/make_app_icon.py`, which drew the old blue page icon, is gone.
- macOS caches app icons: after installing the new build, the Dock may show the old icon until the app is
  started again (or `killall Dock`).

## R12.6 Gate
- Full suite on Linux under xvfb + dbus (Chromium; WebKit on the Mac): 1,314 passed, 4 failed. Fixed:
  - test_r12_3 (2): R12.5 added a Restore button to each row, so "the row's button" matched two. The tests now
    click `button.version`. Edited on purpose.
  - test_r4_6 (no floats in the reader's code): versions.js formatted sizes with `toFixed`. Sizes are now whole
    KB / MB, integer arithmetic only.
  - test_r5_6 tour: the permission card showed "network off" once under load; it passes alone and with the other
    gates, unchanged code. Left as is; watch it on the Mac run.
  After the fixes the failing files pass (with R12.4 and R12.5).
- Security review of R12:
  - Writes: only `host/versions.py` writes file content, only through `PUT /api/file` and the restore route,
    both behind the token, Host and Origin checks. A cross-site page cannot send PUT or a JSON POST with the
    token header without a preflight, which the server never grants.
  - Paths: plain root-relative paths only (no `..`, no absolute paths, no hidden components, no backslashes); no
    symbolic link on the way to the file or to its history; files must exist; types limited to the source
    view's; package members refused. The history's folder is derived from that clean path, so a request can
    never name `.mdq-reader/versions/...` itself (hidden).
  - Version ids are `original` or `v` + 4 digits, checked by the request models; copies are checked against
    their SHA-256 before use. A damaged history is never rewritten.
  - The page builds the Versions tab, the banner and the diff with textContent only; no innerHTML, no browser
    dialogs, no CSP change.
  - Known limit: a local program racing the reader (swapping a folder for a link between the check and the
    rename) is out of scope, as for R5 snapshots and R9.5 copies.

## R12.8 Versions as diffs
- Victor (2026-12-15): full copies bloat the history; keep the first and the latest whole and store diffs.
  Done, with one addition: every 20th version (`CHECKPOINT`) also stays whole, so a chain of diffs is at most 19
  long and one damaged diff cannot spoil the whole history (only the versions behind it, back to the previous
  whole copy).
- Reverse diffs, as RCS and git's packs do: the latest is always whole (fast to show, the one most restored);
  each older version is `vNNNN.diff`, the lines that turn the NEXT version back into it. Format: JSON
  `{"version": 1, "base": <sha256 of the next version>, "ops": [["=", from, to] | ["+", [lines]]]}`, from
  `difflib.SequenceMatcher` over lines split with their line endings, so the bytes come back exactly (CRLF, no
  final newline, any UTF-8). Every rebuilt version is checked against its SHA-256 at every step.
- When a version is added, the previous latest becomes a diff only if it is not the original or a checkpoint,
  both are UTF-8 text, and the diff is smaller than the copy. Packages (zip, age) stay whole: a line diff would
  not shrink them.
- Order: new version's copy, the file, the diff of the previous one, the index (which now says "diff"), and only
  then the old whole copy is removed. A crash before the index leaves the whole copy listed; after it, only an
  unused file. This is the one place the reader deletes a file in a history, and only once its replacement is
  written and listed.
- Index entries gain `"stored": "full" | "diff"`; an entry without it is whole (histories from R12.1-R12.7). The
  index may not call the original or the latest a diff.
- Robustness tests (test_r12_8_robustness.py): 25 random edit histories (adds, deletes, moves, line endings,
  Unicode, restores, changes by another program) read back byte for byte throughout; a crash injected at every
  rename of a save, for histories of 0, 1, 2, 19, 20 and 21 versions: the file is the old or the new bytes, the
  history loads, every listed version reads back exactly, nothing listed before is lost, and the next save works.
- Existing test edited on purpose: test_r12_1's index entry now includes `"stored"`.

## R12.6 gate, second run (after R12.8)
- Full suite on Linux: 1,370 passed, 1 failed: test_r5_3 permission prompt (the same failure as the R5.6 tour in
  the first gate run). Not a flake: a real race, exposed because R12.3 makes the page do one more request on
  every render. The Settings form was filled from the server AFTER it was shown; a choice made in between
  (network On) was overwritten, and Save sent the old values. The form is now disabled (`aria-busy`) until the
  saved settings are in. test_r5_3 passed 10 of 10 alone afterwards (failed 1 of 3 before).


## R12.9 New Window (Cmd+N)
- Victor asked where the start window went and what Cmd+N should do. The start window still exists but only showed
  when no window was open (launch with nothing to reopen, Dock click), and Cmd+N did nothing.
- Decision: File > New Window (Cmd/Ctrl+N) shows the start window, or focuses it if it is open. The start window gains
  a "New project…" button (`start_new_project` command, allowed only for the start window). Cmd+Shift+N stays
  New Project… so both routes lead to the same dialog.
- `tests/test_r7_3_shell.py` edited on purpose: its expected permissions and command list now include
  `start_new_project`.

## R12.10 Activity bar icons
- Victor (2026-12-15) picked distinct icons for the left bar: Projects = stacked layers (three offset sheets),
  Explorer = a hierarchy (sitemap) diagram, Files = a page with a folded corner and a "+". Projects and Explorer
  change now (a two-path change in `index.html`); Files arrives with its pane in R15 New documents.
- Same 24px line style as the other icons; the Explorer tree's own file and folder icons are unchanged.

## R12.11 WebKit: screenshots in tests tripped the CSP (test only)
- Victor's Mac run: `test_diagrams_are_redrawn_when_the_theme_changes[webkit]` failed on three "Refused to apply a
  stylesheet" errors. A diagnostic (branch `diag/r10-3-webkit`, not merged) showed the theme switch and the redraw log
  nothing; every Playwright screenshot logged exactly one refusal in WebKit and none in Chromium.
- Cause: Playwright hides the text caret during a screenshot by adding a `<style>` to the page (`caret="hide"`, the
  default). Chromium adds it through the debugger, which bypasses the CSP; WebKit refuses it under `style-src 'self'`.
  The app is not involved, and the CSP stays as it is.
- Fix: `tests/test_r10_3_rich_dark.py` (edited on purpose) takes its screenshots with `caret="initial"`, so nothing
  is added to the page. Any future screenshot in a WebKit test should do the same.

## R12.12 WebKit screenshot refusals, second try (test only)
- R12.11's `caret="initial"` did not help on Victor's Mac: WebKit logs one "Refused to apply a stylesheet" for every
  Playwright screenshot, whatever the options. The app logs nothing while switching themes (diagnostic run).
- Fix: `first_diagram()` in `tests/test_r10_3_rich_dark.py` (edited on purpose) now takes the watched page, notes how
  many errors there were, takes the picture, waits 300 ms, and drops only that exact refusal from what was logged
  meanwhile. Errors logged at any other moment still fail the test. The CSP is unchanged.

## R13 plan: Source editing (Roadmap 2)
- Victor (2026-12-15): "source editing, let's go for it", with the left-bar Files icon (a page with a "+") and its
  pane, New file and New project, both with keyboard shortcuts. Those were R15 (New documents) in the roadmap doc;
  they move into R13 as R13.6, so the doc's R15 row is folded in and later epics keep their numbers.
- Shortcuts: Cmd+N stays New Window (the start window, R12.9), Cmd+Shift+N stays New Project…, and New File is
  Cmd+Option+N (Ctrl+Alt+N elsewhere). No clash with macOS or the existing menus.
- The editor is a view of the document area, not a separate window: the switcher loops Rendered, Plain, Source,
  Edit (E jumps there). Edit splits the area: source on the left, the live preview on the right.
- CodeMirror 6 is bundled once with esbuild from pinned npm packages (`editor-src/`, lockfile committed) into
  `static/vendor/codemirror/`, like KaTeX and Mermaid: nothing is loaded from the network, and the CSP stays
  unchanged (CodeMirror's styles go through constructable stylesheets, which `style-src 'self'` does not block).
- Every write goes through R12's version store (`PUT /api/file` with the loaded hash). Drafts are not versions.
- Package members (R13.7) need a package writer. mdq has none today; it is checked when that feature starts.

## R13.1 Edit mode
- CodeMirror 6 (state, view, commands, language, lang-markdown, search, lint, lezer highlight; versions pinned in
  `editor-src/package.json` and its lockfile) is bundled by `scripts/build_editor.py` (`npm ci` + esbuild) into one
  ES module, `static/vendor/codemirror/editor.js` (570 KB), with `LICENSES.txt`. VENDOR.json records the lockfile's
  hash and the files; `scripts/vendor_assets.py` now keeps entries it does not own. The page only uses the bundle's
  `createEditor()`, loaded the first time Edit is opened.
- CSP: CodeMirror styles itself with a `<style>` element in a normal page, which `style-src 'self'` refuses. Inside a
  shadow root it uses a constructable stylesheet instead, which the CSP does not cover. So the editor lives in a
  shadow root on `#mdqr-editor`, with our own `editor.css` linked inside it (theme colours arrive through inherited
  CSS variables). The CSP is unchanged. Every editor.css rule starts with `#frame` so it beats CodeMirror's theme.
- Keys: events from inside the shadow root reach the page with the host as `e.target`, so the page's one-letter
  keys now look at `e.composedPath()[0]` (typing "e" in the editor types it).
- Exactness: `/api/source` now says `editable` and `read_only_reason`. A file is editable only if its text is the
  file exactly: whole (not over 2 MB), valid UTF-8, a file of its own (package members wait for R13.7). The page
  adds one more rule: lines must all end the same way (LF or CRLF; CRLF is kept by joining lines with it). A file
  that mixes them opens read-only, since saving would change its endings.
- Entering Edit shows the rich preview of the document as it is now (it leaves Plain and any older version).
- MDQ marks in the editor: `{{...}}`, `:::` fences and the front matter block. Markdown highlighting is
  lang-markdown's (front matter is YAML, so its closing `---` no longer styles the line above as a heading).
- `tests/test_r11_2_top_bar.py` edited on purpose: the switcher now goes Source -> Edit -> Rendered.

## R13.2 Live preview and problems
- `POST /api/render` takes `drafts`: `{path: text}` (at most 20, each at most 4 MB of text). Each path is relative to
  the project root, must stay under it, must not be in `.mdq-reader/` and must not be a package member. The drafts
  replace those files for this one compile only (the adapter's in-memory overlay); nothing is written. A bad draft
  path is a `MDQ_READER_BAD_DRAFT` diagnostic, not a silent fallback to the file on disk. Drafts are refused for an
  older version and for a document inside a package (no live preview there yet; R13.7).
- Preview runs 300 ms after the last keystroke. When the draft does not compile, the last good preview stays,
  dimmed, with a note at its top ("stale"); the problems list and the editor underlines show why.
- Lint marks: CodeMirror draws them with `data:` SVG images, which our `img-src` refuses. editor.css turns those
  off and draws CSS wavy underlines and dots instead (CSP unchanged).
- A problem link in the list moves the editor's cursor to that line when the problem is in the edited file.
- Leaving Edit with unsaved text re-renders the file from disk (saving comes in R13.3).

## R13.3 Save, unsaved marker, drafts
- Save = Cmd+S (Ctrl+S elsewhere) in the editor or anywhere on the page while editing, the Save button, or Enter in
  the version-note box. It goes through `PUT /api/file` (R12.2) with the hash the editor loaded, so every save is a
  version and the note typed beside it is the version's note. Cmd+S never reaches the browser's "Save page".
- A 409 (the file changed on disk since it was opened) shows a banner: **Keep mine** saves over it with the new
  hash; the version store first records theirs ("changed outside"), so nothing is lost. **Reload theirs** drops the
  edits, as its label says (they are not kept as a draft).
- Unsaved marker: a dot after the path, a dot in front of the window title, Save disabled without changes.
- Drafts: one second after typing stops, the unsaved text is kept in `.mdq-reader/drafts/<file>.json` (beside the
  project, like the versions; never the file, never a version) through `PUT /api/draft`. Done keeps it at once.
  Saving, or coming back to the saved text, forgets it. When a file with a draft is edited again (also after a
  crash or a new window), a banner offers **Restore** / **Discard**, and says if the file changed since. While
  the offer is open, typing does not overwrite the kept draft.
- Drafts follow the save rules (VersionStore.target): only files the reader may save, no hidden files, no package
  members (R13.7), no symbolic links. A damaged draft file is ignored (no offer) and replaced by the next draft.
- Sacrifice: the last second of typing before a crash or a closed window may not be in the draft.
- The page's port changes every launch, so browser storage would not survive a restart: that is why drafts are
  kept on the server.
- Fixes found while testing: R13.2's preview stamp moved the page's only clock read out of the form
  `test_r4_4_valuation` checks (restored). `tests/test_r13_1_edit_mode.py` and `tests/test_r13_2_live_preview.py`
  edited on purpose: `Control+Home/End` -> `ControlOrMeta+Home/End`, so the editor tests also move the cursor on a Mac.

## R13.4 Watch files
- Polling, not file-system events: every 1.5 s (while the page is visible) the page asks `POST /api/fingerprints`
  for the hashes of the files the shown document was compiled from, plus the file in the editor. No new
  dependency (watchfiles is native code the desktop bundle would have to carry), the same in a browser and the app.
- Which files: the render answer now has `files` {path: hash}: every path mdq asked for while compiling (found or
  not, so an import created later is noticed; front-matter sidecars like `.mdq.yaml` too), with its hash at that
  moment as the starting point. A package document watches its package file. Sacrifice: a change between mdq's
  read and that hash is missed until the next one.
- The server hashes a file again only when its size, modification time or inode changed. It answers null for
  anything missing, outside the root, through a link out of it, or under `.mdq-reader/`. At most 200 paths.
- What happens: no unsaved edits to a changed file -> the document (and the editor) reload. Unsaved edits ->
  banner: Keep mine (the next save goes over theirs; the version store keeps theirs first, so no second question),
  or Reload theirs. A file gone from disk: the banner says the text cannot be saved there. An older version on
  screen is not reloaded (only its list). The page's own saves are not reported.
- A package's file system is passed to mdq unwrapped (mdq checks it is its own PackageFS), so for packages the
  list is just the package.

## R13.5 Other files
- The files the document reads (R13.4's `files`: imports, data files) open in the same editor. Three ways in: the
  file picker in the edit bar (shown when there is more than one file), the Edit button in the Source view (or E
  there), and, while editing, a problem link or a data panel source link to one of those files.
- Not listed: hidden files (front-matter sidecars like `.mdq.yaml`; the reader never writes hidden files) and files
  that are missing. A package document lists only itself (members are read-only until R13.7).
- Moving between files keeps their unsaved edits in the page (and as drafts on the server). Coming back to a file
  unchanged on disk shows the edits again without asking; if it changed on disk meanwhile, the draft is offered
  (R13.3 banner). The preview compiles every unsaved file of the session (at most 20, the drafts limit of
  `/api/render`; more stay kept as drafts only).
- Save saves the file in the editor only. The window title's dot shows when any file has unsaved edits; the
  picker marks each one.

## R13.6 Files view, New document, New project
- Activity bar: Projects, Explorer, Files (a page with a folded corner and a "+", Victor's pick A), then Settings.
  The Files view has the new-document form (name, folder, "Create and edit") and the 15 documents changed lately.
- New document: `POST /api/documents?folder=&name=`. A name with neither `.mdq` nor `.md` gets `.mdq`. A `.mdq`
  starts with front matter (`title`, written as a JSON string so `#` or quotes stay one YAML string) and the same
  title as a heading; a `.md` starts with the heading. It opens in the editor with the cursor under the title.
- Never overwrites: the name is given to the complete file with a hard link (fails if taken; a file system without
  links: O_EXCL then rename). A name the user typed that is taken is refused (409, said in the pane), not turned
  into "name 2" as a drop is. An empty name is "Untitled", then "Untitled 2", ... (the user did not pick it).
- Names: one visible component (R9.5's rules), and no colon: mdq reads "a:b" as a scheme or drive and refuses it.
  Folders: a real folder of the project, not hidden, not through a link, not inside a package.
- Shortcuts: Cmd+Option+N (Ctrl+Alt+N) in the page opens the Files view with the name box focused (`e.code`, since
  Option+N is a dead key on a Mac). In the desktop app, File > New Document… has the same shortcut: with a document
  window in front it asks that page (an `mdqr-new-document` event, like the appearance one), from the start window
  (or no window) a save dialog makes a document anywhere and opens it (the shell's `create_document`, same rules,
  `create_new` so even a "Replace?" answer in the dialog never overwrites). The start window has "New document…".
- New project stays Cmd+Shift+N (File menu, since R11.3); the Files view shows "New project…" in the desktop app.
  In a browser Cmd+Shift+N belongs to the browser (a private window), so it is not taken there.
- Tests edited on purpose: `test_r9_1_activity_bar.py`, `test_r11_3_projects_menu.py` (a 4th activity button) and
  `test_r7_3_shell.py` (the start window's new command and permission).

## R13.7 Packages
- mdq reads packages but has no writer. Chosen for now (recommended to Victor on a decision card, built while he
  decides): the reader rewrites the ZIP with Python's `zipfile` (`host/package_writer.py`, no mdq import) and lets
  mdq judge the result: the new bytes must open with mdq (`open_package`) and the member must read back as
  written, or nothing is saved (`MDQ_READER_BAD_PACKAGE`). The package is then saved whole through the version
  store (R12), so its original and every version stay. Decided by Victor (2026-12-16): keep this reader-side
  writer (not a writer in the mdq library).
- A member is saved with `PUT /api/file?path=<package>/<member>`; `base` is the PACKAGE's hash (what
  `/api/source` now answers for a member). 409 if the package changed. Only existing members are replaced: a
  save never adds, renames or removes one. Other members keep name, order, compression, date and attributes
  (their extra fields are dropped; mdq does not use them).
- Encrypted packages (`.mdq.age`) stay read-only: writing them would mean encrypting again, which the reader does
  not do (and would need the key kept longer than R6.4 allows). The editor says why.
- Live preview in a package: the unsaved members are put into a copy of the package in memory, which is compiled
  like an older version (R12.3's path). Drafts of members are kept as `.mdq-reader/drafts/<package>/<member>.json`.
- The edit-bar picker lists the package's text members (documents, YAML, ...) when the package is open and not
  encrypted.
- Tests edited on purpose (old behaviour was "members are read-only / no preview / no draft"):
  `test_r13_1_edit_mode.py`, `test_r13_2_live_preview.py`, `test_r13_3_save.py`, `test_r12_2_save_api.py`.

## R13.8 Gate
- Full suite on Linux (Chromium, desktop shell under Xvfb): all pass. WebKit is not available in the container:
  the WebKit run is Victor's, on his Mac, before merging.
- Checked: the CSP is unchanged; every new route (`/api/draft`, `/api/fingerprints`, `/api/documents`,
  `/api/recent-documents`) needs the token and the Host check like the rest; only `api.js` fetches; only the
  adapter imports mdq; saving still goes only through the version store (new files: drops and New document); a
  save keeps every byte (CRLF, UTF-8).
- Open questions:
  - Encrypted packages stay read-only.
  - `/api/fingerprints` answers hidden files under the root too (mdq reads sidecars like `.mdq.yaml`, which must
    be watched); never `.mdq-reader/`, never outside the root. It only gives hashes.
  - The last second of typing before a crash may be missing from the draft (drafts are kept 1 s after typing).

## Roadmap change (2026-12-16): R14 History inside packages
- Victor: a `.mdq` package keeps its own history inside it, as reader data (`.mdq-reader/history/` in the ZIP),
  with a "share without history" export. Plain `.md` files keep their history only in the reader's folder.
  Encrypted packages will keep it encrypted, once the reader can encrypt.
- Checked: mdq opens a package with such extra members unchanged, so no spec or library change is needed. The
  folder is not secret: anyone who unzips the package sees it (only encryption hides it).
- Placed right after R13 as R14. The Block editor moves from R14 to R15, the slot New documents left when it moved
  into R13, so R16 onwards keep their numbers.

## R14 plan (2026-12-16)
Victor: a `.mdq` package keeps its own history inside it; "share without history"; encrypted history ("excellent,
update the roadmap and proceed", 2026-12-16).
- **Format.** One JSON member per edited member: `.mdq-reader/history/<member>.json` =
  `{"version": 1, "member": "<name>", "entries": [{id, at, size, sha256, note, stored, text | diff}]}`. Same rules
  as R12.8: the original, the latest and every 20th version whole (`text`), the others a diff from the next
  version (`diff`, R12.8's diff object). Every rebuilt version is checked against its SHA-256. One member per file,
  not one per version, because mdq refuses a package with more than 1,000 members (its zip limits).
- **On by default** for packages: Victor asked for history in the package. Plain files keep R12's history in the
  project's `.mdq-reader/versions/`. The project folder still keeps the package's original once (the R12
  guarantee: the reader never loses what it found), but no longer a whole copy per save.
- Only text members are recorded (the editor only edits UTF-8 text).
- **Privacy.** Anyone who unzips a plain package can read the history, deleted text included. Two ways out: Share
  without history (R14.3) and an encrypted history (R14.5). The page says so in the Versions tab.
- **Encryption** through mdq's own age code (public API since mdq E8.1g), never a second age library.
  - R14.4: an encrypted package (`.mdq.age`) is saved by decrypting, rewriting and encrypting again to the same
    key the user unlocked it with (a passphrase, or the recipients of the identities given). Its history is inside
    the encryption. Drafts of its members are kept in memory only, never on disk.
  - R14.5: a plain package's history can be sealed: all history becomes one member `.mdq-reader/history.age`
    with its own passphrase. Losing it loses the history, not the document. The key is kept in memory only (like
    R6.4). With a sealed, locked history a save is refused until the history is unlocked.
- mdq zip limits (1,000 members, 16 MiB a member, 64 MiB in all, compression ratio 100) apply to the history too:
  a history member that would compress more than 50 times is stored uncompressed, and a save mdq would not open is
  refused with the reason.

## R14.1 History inside the package
- `host/package_history.py` (pure, in memory): record / read / parse / dump of `.mdq-reader/history/<member>.json`.
  Entry checks shared with R12 (`versions.check_entries`, `versions.next_id`).
- `package_writer.rewrite(data, changes)`: replaces members, and adds or removes members only under `.mdq-reader/`.
  `replace_member` is now a call to it. A new reader member that would compress more than 50 times is stored.
- `VersionStore.write`: writes a package without a new project version; the first change still keeps the
  package's original in `.mdq-reader/versions/<package>/` (R12 guarantee).
- A member save answers the package's new hash (`sha256`) and the MEMBER's new version (`version`).
- The Package section no longer lists `.mdq-reader/` members; a whole-package compare ignores them.
- Test edited on purpose: `test_r13_7_packages.py` (project versions of a package: the original only; the saves
  are inside the package).

## R14.2 Versions from the package
- `/api/versions` for a package member answers `history: "package"`, the member's versions from the package, and
  `folder`: the whole-package versions the project folder kept (ids `project:<id>`, labels "Package version N
  (project folder)"). `current.sha256` is the package's hash (what a restore sends back).
- View, compare and restore take those ids. Viewing an in-package version compiles the package as it is now with
  that member's old text; a `project:` version compiles that whole old package (as R12 did). Compare shows the
  member's text only. Restore saves the member's old text like an edit, so it is recorded in the package history.
- The package's own path (`report.mdq`) still means the whole package (R12 versions, compare, restore).
- The Versions tab says where the history is kept and that anyone who unzips the package can read it.
- Tests edited on purpose: `test_r12_3_versions_panel.py`, `test_r12_4_compare.py`, `test_r12_5_restore.py`
  (whole-package versions are now asked for with the package's own path; a member's path is the member).

## R14.4 Save encrypted packages
- Built before R14.3, so that Share without history handles encrypted packages too.
- An unlocked `.mdq.age` member is editable. The save decrypts with the key the user gave (memory only, R6.4),
  rewrites the archive (member + history), encrypts again and has mdq open the result with that key before it is
  written. Passphrase: the same passphrase (scrypt work factor 18). Identities: the recipients of the identities
  given (`mdq.recipient_of`). age files do not say who else they were encrypted to, so a package encrypted to
  several people is saved for the user's identity only: the editor says so before the first save. Open question
  for Victor: let the user add recipients (age1...) to keep the others.
- Locked: read-only; a save answers 423 `MDQ_READER_LOCKED`.
- The project folder's original of an encrypted package is the encrypted file as found (no plaintext on disk).
- Drafts of its members are kept in server memory only (`DraftStore`), never in `.mdq-reader/drafts/`.
- Encryption and decryption go through the adapter (`age_encrypt`, `age_decrypt`, `age_recipients`), which calls
  mdq's public API (E8.1g).
- `/api/versions` for a member of a locked or broken package answers its problem (200), not a 409.
- Tests edited on purpose: `test_r13_7_packages.py` (encrypted: read-only only while locked, 423),
  `test_r13_8_gate.py` (the project folder keeps the package's original only).

## R14.3 Share without history
- `POST /api/packages/share {path}`: a copy of the package without `.mdq-reader/` members, beside it, named
  "<name> (shared).mdq" (or `.mdq.age`); a number is added if taken (the R9.5 copy rule: never overwrite).
  An encrypted package is copied encrypted to the same key (R14.4); locked: 423. mdq must open the copy.
- The Versions tab of a package member has a "Share without history" button; the copy's name is shown and the
  Explorer is refreshed. Built after R14.4 (see R14.4).

## R14.5 Encrypt the history of a plain package
- `POST /api/packages/history/encrypt {path, passphrase, base}` moves every `.mdq-reader/history/*.json` member
  into one member `.mdq-reader/history.age`: an age file (passphrase, work factor 18) holding
  `{"version": 1, "histories": {member: <that member's history JSON as text>}}`. One member, so a save decrypts
  and encrypts once.
- `POST /api/packages/history/unlock {path, passphrase}`: kept in server memory only if it opens the history.
  `/api/lock` forgets it too. Never written, logged or sent back; a 422 never echoes it.
- With a sealed, locked history: the Versions tab asks for the passphrase; a save answers 423
  `MDQ_READER_HISTORY_LOCKED` (the document itself stays readable and renderable).
- Only for plain packages: a `.mdq.age` package's history is already inside its encryption (400).
- No way back to a plain history yet (Share without history gives a copy without any history). Open question.
- The page asks for the passphrase twice and says that losing it loses the history, not the document.

## R14.6 Gate
- Full suite on Linux (Chromium; desktop shell under Xvfb), two halves: 834 + 723 passed. One failure,
  `test_r10_3_rich_dark.py::test_maths_takes_the_text_colour[chromium]`, fails the same way on `r13` in this
  container (not caused by R14). WebKit is not available here: Victor's Mac run.
- `tests/fixtures/r4/library-vectors.json` re-synced from the new mdq pin (b8feb70).
- Checked (`test_r14_6_gate.py`): token and Host check on the new routes; CSP unchanged; only the adapter imports
  mdq and no other age library is used; the set of writing modules is unchanged; no plaintext of an encrypted
  package (member text, drafts, shared copy) and no passphrase is ever written to disk; mdq opens a package with a
  history and with an encrypted history.
- Open questions:
  - Identity-encrypted packages are saved for the user's identity only (age does not record other recipients).
    Add recipients (age1...) on save?
  - An encrypted history cannot be turned back into a plain one (only Share without history).
  - mdq PR 5 (E8.1g) must merge; then re-pin to its merge commit and re-run `scripts/sync_library_vectors.py`.

## R14.7 Fixes from Victor's Mac run
- An encrypted package's save (decrypt, check, encrypt, check: seconds) outlasted a watch round, so the page's
  own save was reported as "changed on disk" and the document reloaded. `watch.js` gains `hold()`: the save holds
  the watcher until the preview after it has re-read the files (a package is watched under its own path, which
  `expect(member)` did not cover). Reproduced in Chromium by slowing the save and preview answers.
- The desktop tests timed out on the Mac because the app had been built before the pull (the R14 instructions
  said pytest before `cargo tauri build`): the old app did not know `--new-document-check`, treated it as a file
  to open and showed a dialog. `find_app` now fails at once with "rebuild it first" when the app is older than
  the shell's source. Test edited on purpose: `test_r7_3_shell.py` (find_app).
- Desktop tests on Linux with a fresh build: 123 passed.

## R14.8 View modes
- Victor (2026-12-16, after testing R14): keep "Plain" but call it **MD native** (how an ordinary Markdown app shows
  the file: mdq's plain-Markdown fallbacks, R3.1). The view button becomes a segmented switch in the middle of the
  top bar (styled after his picture: a track with a white, shadowed thumb that slides to the view shown). Its
  colours are theme tokens (`--seg-track`, `--seg-thumb`, `--seg-shadow`, light and dark).
- Edit is no longer a view: an **edit lock** (padlock, E) beside the switch makes the shown source editable, and a
  **split** button (2) shows the source on the left and the rendered page on the right. Only the left side is ever
  editable; the right side is always rendered, as the switch says (Rendered or MD native).
- Until the block editor (R15) a rendered page cannot be edited itself, so unlocking a rendered view opens the
  split (the lock's tooltip says why), and Source + split off while editing shows the editor alone.
- Locking keeps the layout (the source stays, read-only); before, Done went back to the rendered page. Leaving the
  source (Back to document, Esc, Settings, a version, Compare) ends a read-only split; switching documents keeps it.
- The editor's live preview may now be MD native too (it was forced to Rendered).
- Placed inside R14 (like R12.7-R12.12) so later epics keep their numbers.
- Tests edited on purpose: `test_r11_2_top_bar.py` (the bar's buttons; the loop test became a pick test),
  `test_r13_1_edit_mode.py` (markup icon, the loop through Edit became the lock, Done -> Lock keeps the source).

## R14.9 Files it reads
- Victor (2026-12-16): the Data tab should show the files a document inserts, to edit each. The sample he tried
  (`report.mdq`) only links its sections, so nothing was inserted; `02-team-handbook` and the recipe in
  `11-package-shelf` embed files.
- The list is what mdq really read while compiling (the adapter's recorder notes the paths that were found), not
  a second parse of the document. In a package, mdq's PackageFS must stay a PackageFS (mdq reads the manifest
  through it), so a shallow copy of it reads through the recorder; the package itself is still watched as one
  file. When compiling stops early (an input missing) the list is empty.
- Kinds come from the file name: document, data, picture, metadata (`*.meta.yaml`), settings (`.mdq.yaml`), file.
  Documents first, settings last. Names are shown from the document's folder; the whole path is the tooltip.
- A click shows the file's source (the editor while editing); Edit opens it in the editor (when it can be edited
  here: R13.5's rule).

## R14.10 Split from Source
- Victor (2026-12-16, Mac): "Source doesn't allow split pane". In R14.8 the switch named the right (rendered) side
  while split, so picking Source ended the split. Now the switch names the main (left) pane and split only adds or
  hides the rendered page beside it: Source + split = source | rendered, editable when unlocked.
- Until R15 the left pane while split is always the source, so the switch shows Source there. Picking Rendered or
  MD native shows that view alone; while editing it closes the editor (unsaved text kept as a draft, as Lock does).
  The rendered side keeps the last rendered kind (Rendered or MD native).
- Split off now keeps the source (before: the rendered page).
- Victor decided the same day: keep the epic order (R15 Block editor next); variable editing stays in R19 and
  sources with Test in R18.
- Tests edited on purpose: `test_r14_8_view_modes.py` (unlocking a rendered view; split off keeps the source).

## R14.11 The split stays on
- Victor (2026-12-16, Mac, on R14.10): "when I click on source, the split pane disappears". Picking Rendered had
  ended the split, so Source came back alone. The split is now a setting that stays across views and documents;
  only its button (2) changes it, and the button shows the setting. Leaving Source no longer touches it.
- His model (for R15): the switch picks the left pane's view, editable when unlocked, for any view; split adds the
  live rendered result on the right. Until R15 a rendered view is shown alone (the split shows with the source).

## R14.12 mdq re-pinned
- mdq PR 5 (E8.1g) merged by Victor 2026-12-16 as 88993f4; the reader pins it (was the PR head b8feb70) and
  `tests/fixtures/r4/library-vectors.json` was re-synced from it. Closes that open question.

## R14.13 Rename the app to MDQ Studio (2026-12-16)
- Victor: the app now edits as well as reads, and "mdq" alone is unknown, so the desktop app (and the future web
  app) is called **MDQ Studio**. The `.mdq` format and the mdq library keep their names.
- Scope (Victor's choice: visible names only): Tauri `productName` (so `MDQ Studio.app` and the DMG name), window
  titles (`index.md · MDQ Studio`), the page's `<title>` and header label, the start window, the Mac app menu and
  About item, error dialog titles, `shortDescription`, the `MOVED.txt` note and the READMEs.
- Kept on purpose, because renaming them would move or orphan what users already have:
  - bundle identifier `dev.mdq.reader`: it names the settings folder (settings, approvals, Recent files, session,
    audit log) and macOS keys the app's permissions on it;
  - `.mdq-reader/` in projects and packages (versions, snapshots, drafts, R14 history);
  - Python package `mdq_reader`, the dev-only `mdq-reader` CLI, the binary `mdq-reader-app`, the `MDQ_READER_*`
    variables, the sidecar protocol lines and browser storage keys. None of these is shown in the app.
- The repository name (`vik000/mdq_reader`) is Victor's call on GitHub; GitHub redirects the old URLs.
- A new build installs as `MDQ Studio.app` beside an old `MDQ Reader.app`; delete the old one. Both use the same
  settings folder.
- Existing tests edited on purpose (they asserted the old window title): `test_r1_5_launcher.py`,
  `test_r7_4_desktop.py`, `test_r8_5_reopen.py`, `test_r8_6_gate.py`, `test_r13_3_save.py`,
  `test_r13_5_other_files.py`. New: `test_r14_13_studio_name.py`.

## R15 plan (Block editor)
- Victor (2026-12-16): every view can be edited when unlocked; the view switch picks the left pane, and the split
  only adds the live rendered result on the right.
- The editable Rendered and MD native views are a **block surface**, like Obsidian's live preview: the file's own
  blocks, from `mdq.outline(text)` (mdq PR 6, E8.1h), each rendered by the reader's renderer from its own source
  lines and tagged `data-mdq-block`. It is not the compiled document: imports and embeds show as what is written,
  variables as `{{...}}`, and the split's right pane shows the compiled result live. Mapping the compiled output back
  to the source would need a source map through every compile stage in mdq; the outline needs none.
- One copy of the text: the source editor (CodeMirror) stays the model while the block surface is shown. A block
  change is a CodeMirror change, so undo and redo, drafts, Cmd+S, versions, packages and the live preview all keep
  working unchanged. Offsets from mdq are code points; the page converts them to the editor's positions.
- A file whose outline fails (a container syntax error) is edited in Source; the block surface says why.
- Feature ids from the Roadmap 2 doc's R15 tab (written as R12.x) are renumbered R15.1-R15.8 in the same order.
- mdq pinned to PR 6's head 48aa9f1 until it merges.

## R15.1 Block surface
- Unlocked, Rendered and MD native show the file in the editor as blocks (`#mdqr-blocks`, `static/blocks.js`), drawn
  from `POST /api/blocks {path, text, mode}`: mdq's outline, each block's own lines rendered and sanitised by
  `render()`. Front matter is shown as text; a container is a frame (`:::name`) holding its children. Nothing is
  compiled, so `{{...}}` shows as written; the split's right pane shows the compiled result live.
- The editor stays open (hidden) under the blocks: the switch moves between blocks and editor while editing, and the
  text, undo history and unsaved marker stay. The blocks are redrawn 300 ms after each change.
- Shown as source instead (with a note): a data file (only `.md`, `.mdq`, `.markdown` have blocks), a text mdq cannot
  outline (an unclosed container), or more than 5,000 blocks. Fixing the text brings the blocks back.
- Locking a rendered view shows the document (no source). Unlocking no longer turns the split on: the split stays the
  user's setting (R14.11).
- Not editable yet: typing into blocks comes with R15.2/R15.3. Until then a new document (R13.6) opens in Source,
  beside its live preview, as before.
- Sacrifice: list items, quotes and tables come from mdq's outline as paragraphs (one per item), so a list shows as
  one block per item. Grouping waits for R15.5 (lists) and R15.6 (tables), with mdq's outline as the authority.
- Tests edited on purpose: the R13/R14 browser tests that unlocked Rendered to type in the source now pick Source and
  turn the split on first (the state unlocking Rendered used to give): test_r13_1 (5 tests), the editor helpers of
  test_r13_2, r13_3, r13_4, r13_5, and test_r13_7, r14_4, r14_6, r14_7 sessions. test_r14_11 no longer unlocks again
  after Rendered (the editor stays open). test_r14_8's `test_unlocking_a_rendered_view_opens_the_split` is skipped as
  superseded by test_r15_1.

## R15.2 Block edits and undo
- A block is selected by a click (or Up/Down on the surface; Esc clears). Delete or Backspace removes it, with one
  blank line beside it, so the blocks around it stay one blank line apart. Cmd+D duplicates it: after a blank line,
  or right under it when the next line is not blank (a list item stays in its list).
- Every block edit is one CodeMirror change (`replaceLines` in the bundle, `isolateHistory`), so it is one undo step
  in the editor's own history: Cmd+Z / Cmd+Shift+Z (or Cmd+Y) on the blocks undo and redo it, and so does Cmd+Z in
  Source. Unsaved marker, drafts, Cmd+S, versions and the live preview follow as for typing.
- A read-only file (mixed line endings, a locked package) is not changed: the status bar says so.
- Links inside blocks are not followed on a click (the click selects the block); R15.7 edits them.
- The editor bundle was rebuilt from the same lockfile (only `editor-src/editor.js` changed).

## R15.3 Text in place
- Typing in a block: Enter on the selected block, a double click, or a click on the selected block. The block shows
  its own Markdown in a text box (like Obsidian's live preview, the block being typed in shows its syntax), with a
  toolbar: bold, italic, code, link, H1-H3, bulleted, numbered and check lists, quote. Cmd+B, Cmd+I, Cmd+E (code)
  and Cmd+K (link, "url" selected) in the box. Enter continues a list item or a quote (a number one more, an empty
  checkbox); Enter on an empty item ends the list.
- Every change of the box replaces the block's lines in the source editor (`replaceLines(..., {typing: true})`):
  nearby keystrokes join into one undo step, as in Source. The blocks are not redrawn while typing (the box would be
  lost); the split's live preview, the unsaved dot and drafts follow every keystroke.
- Esc, Cmd+Enter or a click elsewhere shows the block rendered again (redrawn from the editor's text: a blank line
  typed in a paragraph makes two blocks). A block emptied of text is removed with one blank line beside it.
- Inside the box, Cmd+Z is the text box's own undo; on the blocks it is the editor's.
- Sacrifice: rich text editing (WYSIWYG, no syntax shown) is not done: the block typed in shows Markdown. A
  contenteditable mapping rendered HTML back to Markdown would reimplement the renderer in reverse; a block's own
  Markdown is exact. Arrow keys do not move from one block's box to the next (Esc, then Up/Down).
- Containers (`:::name`) are frames: their blocks are typed in, not the fence. Front matter is typed in as YAML.
- A new document (R13.6) still opens in Source beside its live preview: the cursor waits under the title there.

## R15.4 Insert
- A `+` beside each block (on hover; on a container, beside its `:::name` label) and "+ Add a block" at the end of
  the surface open the insert menu. Typing `/` alone in a text box opens the same menu, filtered by the word after
  it (`/tab` → Table); Up/Down, Enter or Tab pick, Esc closes the menu and keeps the text.
- Menu: Text, Heading 1-3, Bulleted, Numbered and Check lists, Quote, Callout (`> [!NOTE]`), Code, Maths (`$$`),
  Diagram (mermaid), Calculation (```calc), Table, Details (`:::details`), Columns (`:::columns` with two
  `::::column`), Divider. Each is the block's Markdown, with the cursor where the text goes.
- The new block is a text box after the block (or at the end). A chosen block is added to the file at once; plain
  Text only once it has text, so opening and closing an empty one changes nothing. Blocks stay one blank line apart.
  An empty file becomes the new block. A Divider at the very top is `***` (`---` there would start front matter).
- The + is the only gutter control for now; the drag handle and block menu come with R15.5.

## R15.5 Handle and lists
- A handle (⋮⋮) left of each block's +: drag it onto another block to move the block before (upper half) or after
  it; click it for the block menu: Move up, Move down, Duplicate, Delete, and Turn into text, heading 1-3, bulleted,
  numbered or check list, quote (not for containers, code or front matter). Front matter has no handle and nothing
  is moved above it.
- Alt+Shift+Up/Down move the selected block past the block before or after it in the same container.
- A move is one undo step (the file's lines are replaced as a whole). A block in a run of lines (a list item) moves
  without blank lines into another run, so a list stays tight; other blocks keep one blank line from their
  neighbours (`moveLines` in blocks.js, tested in the page).
- Tab / Shift+Tab on a selected list item (and on a list line while typing in it) nest it under the item above it
  (indented to that item's text) or take it out to its parent's indent. Elsewhere Tab moves the focus as usual.
- A nested item is drawn indented on the surface (`indent` in /api/blocks; each item is its own block, rendered alone).
- Checklist boxes are live on the surface: a click ticks or unticks that `[ ]` in the file (no text box opens).
- A press inside the block being typed in, beside its box, keeps the focus in the box (a double click no longer
  closes it).

## R15.6 Tables
- A table block (a block whose rendering is one `<table>`) has a table bar while selected, floating above it so
  selecting it does not move it: add or delete a row, add or delete a column, align the column left, centre or right
  (again: back to none), header row on or off, sort by the column A to Z or Z to A, and "Markdown" (type in the whole
  table as text).
- A click picks a cell (outlined); a double click, or Enter on a picked cell, types in it (an input with the cell's
  Markdown). Enter or a click elsewhere keeps it, Esc does not, Tab / Shift+Tab keep it and go on to the next or
  previous cell (row by row, the header first). A `|` typed in a cell is written `\|` so it stays in its cell.
- `static/tables.js` holds the table model: rows are split on unescaped `|` as GFM does (only to know where each
  cell's text is; markdown-it still renders the table). Every change writes the table back aligned (each column
  padded to its widest cell, at least 3), as one undo step. A table with a row of more cells than the header (whose
  extra cells GFM drops) is not changed cell by cell: the note says to type in it as Markdown.
- Sorting uses `Intl.Collator` with numeric order (no float arithmetic): "9" before "10".
- Header off leaves an empty header row (GFM tables always have one); header on makes the first row the header.

## R15.7 Links and images
- In a text box, `[[` opens the link menu: the project's documents and packages (from /api/tree), filtered by what
  follows `[[` (up to 50). A pick writes `[[path]]`, relative to the document's folder (`../notes/a.md`), as MDQ
  links are written. Cmd+K (and the toolbar's Link) opens the same menu with "Web address…" first, which writes
  `[text](url)` with "url" selected as before; a document picked with text selected writes `[[path|text]]`.
- Blocks are not compiled, so `[[...]]` shows as written on the surface; the split's right pane shows the link.
- An image pasted into a text box, or dropped on it, is copied into the document's folder through `POST /api/files`
  (R9.5: never over a file, a taken name becomes "name 2.png") and written `![name](path)` (a path with spaces in
  `<...>`). Dropped on a block, the image becomes a block after it (one blank line around it); dropped elsewhere on
  the surface, at the end. Only the image types /doc/ serves (PNG, JPEG, GIF, WebP, AVIF, SVG); others are refused
  with a note. Not inside a package yet (the reader's package writer replaces existing members only, R13.7).
- A click on a link in a block selects the block; Cmd+click (Ctrl+click) follows it as in the document (another
  document stays in editing). `followLink` in main.js is shared by the two.
- test_r15_3's Cmd+K test edited on purpose: Cmd+K now opens the link menu (Enter picks "Web address…").

## R15.8 Gate
- tests/test_r15_8_gate.py: /api/blocks needs the token and the right Host and writes nothing; the CSP is unchanged;
  only api.js fetches; blocks.js puts only the server's (sanitised) block HTML into the page; the writers are
  unchanged; every sample document's blocks carry no script-like tag or on* attribute; and one browser session edits
  a page block by block (type, insert with /, move, tick, a table cell, the live split, save, undo, lock) and a
  package member, saved into its package.
- Needs mdq PR 6 (E8.1h public `mdq.outline`) merged; the reader pins its head 48aa9f1 until then, then re-pins the
  merge commit and re-syncs the library vectors.
- Gate fixes: blocks.js builds its package-path regex with `new RegExp(...)` (a `/.../` literal ending in `\//i.test`
  looked like a network URL to test_r1_4), and reads whole numbers with `parseInt(text, 10)` (test_r4_6 forbids
  `Number(`).
- Full run in the container: everything passes in Chromium except test_r10_3_rich_dark's maths colour, which fails
  here on main too (known, not R15). WebKit runs on Victor's Mac only.
- mdq PR 6 merged (34bda61): the reader pins it and the library vectors are re-synced (R15 re-pin). The non-browser
  suite passes; the desktop shell tests in the container only ask for a rebuilt app (the shell changed with the
  MDQ Studio rename), which the Mac build step does.

### R15 Mac WebKit fix
- test_r15_3 `test_format_shortcuts` edited on purpose: it pressed End to leave the closing `**`, but in WebKit on macOS End does not move a textarea caret (Mac uses Cmd+Right). The test now sets the caret with setSelectionRange. Not an app bug.

## R16 plan (Layout blocks)
- Victor (2026-12-16, "Cool, R16?"): start R16 Layout blocks. The Roadmap 2 doc's R16 tab still names the features
  R13.1-R13.6; they are R16.1-R16.6 here, in the same order.
- No mdq change: `mdq.outline` (E8.1h) already lists container blocks (`:::details`, `:::columns`, `::::column`) with
  their name, attributes, lines and parent. Every layout tool is a change to the source editor's text (one undo
  step), as in R15, so drafts, Cmd+S, versions, packages and the live split follow unchanged.
- Fences: mdq needs a nested container to use more colons than its parent ("a nested container needs more than 4
  colons"). A tool that wraps blocks in a container (columns, a toggle) lengthens the fences of the containers inside
  it, which it knows from the outline (open and close lines), so the file stays valid. Every tool's tests compile or
  outline the result.
- Callouts: the outline has no callout kind; a callout is a quote whose first line is `> [!TYPE]` (TYPE one of NOTE,
  TIP, IMPORTANT, WARNING, CAUTION), and the outline gives each paragraph or list item in it as its own block.
  /api/blocks joins the blocks a callout's `>` lines cover into one block of kind `callout` (name: the type), so a
  callout is selected, moved and typed in as one. Where it starts comes from the outline (a block that starts on the
  marker line, so never inside code); where it ends is the last of the `>` lines right after it.
- A section is a heading and the blocks after it up to the next heading of the same or a higher level, among the
  blocks of the same container (the outline's parent). It is worked out from the outline, never by parsing.
- Splitting blocks into columns cuts at block boundaries, each column getting about the same number of lines.

## R16.1 Callouts
- A callout is one block on the surface (kind `callout`, name = its type), joined by /api/blocks from the outline's
  blocks that start on its `>` lines (paragraphs, list items, code; a lazy line that the outline puts in a paragraph
  counts too). Its HTML is the whole callout rendered at once, so a list in a callout looks as in the document.
  The marker must be alone on its line (`> [!NOTE]`, any case), as markdown-it and GitHub want it; a marker inside
  code is code (the outline gives a code block there).
- The callout bar (on hover, and while the callout is selected): Note, Tip, Important, Warning, Caution (the current
  one pressed), Quote, Toggle. Only the marker changes for a type; Quote removes the marker line and keeps the body
  byte for byte; Toggle writes `:::details {title="Note"}` (the type as the title) with the body taken out of the
  quote (`> ` or `>` removed from each line; leading and trailing blank lines dropped), with a fence one colon longer
  than the container it is in. A callout whose body has lines starting with `:::` is not made a toggle (those lines
  would become containers): the status bar says why.
- A callout is typed in as a whole (its Markdown, `>` marks included); "Turn into" is not offered for it (its bar
  has the conversions). `/callout` was already in the insert menu (R15.4).

## R16.2 Highlight
- The text box's toolbar has == (Highlight) after code, and Cmd+Shift+H does the same: the selection is wrapped in
  `==...==`, or its highlight is taken away when its marks are just outside it or are its first and last characters
  (so on then off gives the same text back). With nothing selected, `====` is written with the cursor inside.
- Refused, with the reason in the status bar and nothing changed: a selection that starts or ends inside a code span,
  a link (`[text](url)`, an image, `[[...]]`, `<scheme:...>`), or that spans lines. A selection holding a whole link
  is fine. The spans are found in the text box's own text (as R15.3's list markers are), not by mdq: it only decides
  where the two `==` go.
- Typing `==text==` was already MDQ's highlight; nothing to add for it.

## R16.3 Toggles
- A toggle (`:::details`) on the surface: ▾/▸ opens or closes it, its title is typed in place in the frame (an input
  where `:::details` was followed by nothing), and its bar has Callout and Remove. Open or closed is the reader's view
  state, kept in the page per document and line while it is open; it is never written to the file.
- The title is written in the fence line only: `title="..."` replaced, or added (inside `{...}` if the line has
  attributes, else as ` {title="..."}`); other attributes stay as written. Backslashes and quotes are escaped
  (`\\`, `\"`, which mdq reads back) and line breaks become spaces. Enter or leaving the field keeps it (one undo
  step); Esc puts the old title back. Keys typed in the field are the field's (Delete does not remove the toggle).
- Callout: the body quoted; a title naming a type ("Tip") becomes that type, else NOTE with the title as a bold first
  line (none for "Details" or no title). A toggle holding containers is not turned into a callout (containers cannot
  be in a quote). Remove: the fences go, the blocks stay.
- `/toggle` (and `/details`) inserts `:::details {title="Details"}` ("Toggle (details)" in the menu). Inserted in a
  container, every fence of an inserted block (a toggle, columns) gets as many more colons as that container needs,
  so the file stays valid; and no blank line is added next to a fence line.
- Fix found on the way: the second click of a double click that opens a block's text box lands where the format
  toolbar appears; it no longer presses that toolbar button (it turned a list item into a quote).

## R16.4 Columns
- The insert menu has Columns (2), (3) and (4) (`/columns` lists the three): `:::columns` with that many
  `::::column`, the cursor in the first; the others are empty (`::::column` then `::::`, which mdq accepts).
- On the surface, columns sit side by side (a gap that leaves room for each column's handle and +). The columns bar
  (on its `:::columns` label): + Column (at the end), One column (unwrap). Each column's bar: + Left, + Right, ← and
  → (swap with the neighbour), Remove. A container's bar shows while its label is hovered or it is selected, so a
  column's bar and its columns' bar do not show together while the pointer is over the blocks.
- A fifth column is refused ("At most 4 columns"); the last column is not removed ("unwrap the columns instead").
- One column: each column's blocks one after the other, one blank line between columns, no fences; anything between
  the columns but outside them stays where it was. Inner fences keep their length (longer than needed is valid).
- Drag: a block dropped over a container's own body (an empty column, or below its last block) goes into it, before
  its close fence. A container moved deeper (a toggle into a column) gets fences long enough for where it lands; its
  fences come from the outline (the moved container and every container in it), never from matching `:::` text.
- Blank lines beside fences: none is added between a block and a fence when blocks are inserted or moved, and a fence
  next to a block does not make it part of a "run" (a list), so a block moved out of a column leaves no blank line
  behind.
- Test note: the drag of a toggle by its handle uses `force=True` in Chromium (Playwright reported the handle as
  covered by itself after the earlier insert; elementFromPoint gives the handle).

## R16.5 Section and page layout
- A heading's section: the heading and the blocks after it among the blocks of its container (the outline's
  parent), up to the next heading of its level or higher. Hovering a heading outlines its section (dashed); the
  level comes from the rendered heading (`<h2>`), so setext headings count too.
- The heading's bar (on hover, and while selected): 2 columns, One column, ↑, ↓, Toggle, Link.
  - 2 columns: the heading stays; the blocks under it go into `:::columns` with two columns, cut between blocks so
    each column has about the same number of lines (a block goes to the column where it starts). Blocks with no
    blank line between them (a tight list) stay together. One blank line between blocks.
  - One column: only when the section's blocks are one columns container: its columns' blocks one after the other.
  - ↑ / ↓: past the section of the same level before or after it, never out of its parent heading's section (the
    status bar says so).
  - Toggle: the section becomes `:::details {title="<heading text>"}` holding its blocks; the heading itself goes (the
    toggle's title says it), so the heading's anchor and its TOC entry go too (Cmd+Z brings them back). mdq has no
    toggle heading; keeping both would show the title twice.
  - Link: copies `[[<path from the project's folder>#<anchor>]]` (the anchor the renderer gave the heading); the
    status bar shows it, and shows it to copy by hand if the clipboard refuses.
- The page bar (top right of the surface): 1 column, 2 columns, 3 columns for the body: the top-level blocks after
  the front matter and a first-level heading at the top (the title stays above). A body that is already one columns
  container is laid out again from its columns' blocks. 1 column on a body that is not in columns changes nothing.
- Containers that go into columns or a toggle get fences long enough for their new depth (from the outline), and
  keep them when they come back out (longer than needed is valid), so a round trip can leave `:::::` where `:::` was.
- Fix found by the R15 gate: the surface is not redrawn while a table cell or a toggle title is being typed in (a
  redraw from an earlier edit dropped the cell's field mid-typing); it is redrawn when the field is kept.

## R16.6 Gate
- tests/test_r16_6_gate.py: no new route and no new writer (every tool is an editor change, saved by the version
  store); the CSP is unchanged; layout.js only rewrites lines (no fetch, no HTML, no document or window access);
  blocks.js still puts only the server's sanitised block HTML into the page; a hostile callout (script, img onerror,
  javascript: link, iframe) is one block and sanitised; and one browser session lays out the rich sample (callout
  type, highlight, toggle title, swapped columns, a section in columns and moved, the page in two columns and back
  with undo and redo, a callout made a toggle), each save outlined and compiled by mdq.
- Security review: the layout tools add no route, no file access and no HTML path. Titles typed in a toggle are
  written escaped into the fence line (mdq reads them back exactly); the surface shows them as an input's value,
  never as HTML. The copied link is text. Clipboard: navigator.clipboard, else a hidden textarea's copy; nothing is
  read from the clipboard by these tools.
- Container run in Chromium only (WebKit runs on Victor's Mac).

## R16.7 Finding the layout tools (Victor's Mac run, 2026-12-16)
- Victor: "the shortcut doesn't seem to work, and I don't see a way to break into columns". The bars only show on
  hover, so the block menu (⋮⋮) now has them too: on a heading, Section in 2 columns / in one column, Move section
  up / down, Collapse section into a toggle, Copy link to section; on any other block (not a column), Put in 2
  columns (the block in the first column, the second empty).
- Cmd+Shift+H also matches by key position (`KeyH`), and on a selected block (not typing) it says how to highlight:
  it works on words selected in a block's text box.

## R16.8 A cut-off answer is an error

- On Victor's Mac, WebKit cut off the Versions answer when the R8.4 reload test reloaded the page: the 200 answer's
  body could not be read, `api.js` turned that into `null`, and `versions.js` read `data.history` on it.
- `api.js` now throws `ApiError` `MDQ_READER_NO_ANSWER` ("The answer was cut off: reload to try again.") when a
  successful answer (not 204) has no readable body. Every caller already handles `ApiError`, so no caller sees null.

## R16.9 Every column takes text

- Victor's Mac: after adding columns only the first one could be typed in (it starts with a block); an empty column
  had no way in, and the + beside a column's label added a block after the column, outside the columns.
- Every container but a `columns` one now ends with "+ Add here" (shown while the container is hovered, always when
  it is empty): the new block goes at the end of the container's body. A column's label + now adds at the column's
  top. Other containers' label + still adds below them.

## R16.10 Double-clicked words and new toggles

- Victor's Mac: double-clicking a word opened the block's text box with the cursor at the end, so == added "===="
  there instead of around the word. Reproduced in a real WebKit (WebKitGTK MiniBrowser driven by WebKitWebDriver in
  the container), and the same in Chromium. Now the words a double click selected are selected in the text box (the
  same occurrence: counted in the block as shown, found in its Markdown). With no selection, == highlights the word at
  the cursor, or adds "====" with the cursor in the middle when there is no word.
- "/toggle" (and columns from the menu) worked but showed `:::details` text in the box, which read as "it does not
  work". Now a toggle or columns is drawn at once and a new block is typed in inside it (the first column).
- Open: `test_r14_6_gate.py::test_a_history_session` fails about 1 run in 8 in the container on r16 without this
  change too (the "shared" line of the Versions pane not found in time).

## R16.11 Spaces stay outside the marks

- Victor's Mac: a double click selects a word with the space after it, so == wrote `==an encrypted ==package`, which is
  not a highlight (a closing mark must touch its text) and nothing was highlighted. Highlight rendering itself was
  never lost. The spaces at the ends of a selection now stay outside == and outside the **, * and ` shortcuts.

## R16.12 Cmd+Z in a block's text box

- Victor's Mac: Cmd+Z right after == did nothing until the block was left. The text box's tools (==, Cmd+B/I/E/K,
  link, headings, lists, Enter continuing a list, pasted images) changed the text with `setRangeText`, which is not in
  a text box's undo history. They now go through `rangeText()`, which types the change (`execCommand("insertText")`),
  so the text box's own Cmd+Z and Cmd+Shift+Z undo and redo it at once; `setRangeText` stays as the fallback. A
  highlight types only the part that changed.
- The WebKitGTK MiniBrowser in the container undoes nothing with Ctrl+Z, not even plain typing (no undo key binding
  there), so the check is Chromium's test plus Victor's Mac.

## R17 plan (Maths, diagrams and references)
- Victor (2026-12-16, "proceed with R17"). Scope from the Roadmap 2 doc's R17 tab (written there as R14.1-R14.7) and
  the tracker (r171-r173): R17.1 side editor, R17.2 maths, R17.3 diagrams, R17.4 footnotes, R17.5 citations, R17.6
  embeds and table of contents, R17.7 gate.
- The tracker said "Bibliography entries (check first)": mdq compiled citations but did not return the entries, and
  its parser is only in `mdq._internal`, which the reader may not use. mdq PR 7 (E8.1i) adds the public
  `mdq.bibliography(entry, fs)`; the reader pins its head 348437f until it merges (then re-pin and re-sync vectors).
- Everything stays a change to the source editor's text, as in R15/R16: drafts, Cmd+S, versions, packages and the
  live split follow unchanged.
- Previews (the side editor) use the same bundled KaTeX and Mermaid as the document (R3): no new library, nothing
  from the network, the CSP unchanged.

## R17.1 Side editor
- Code fences (any language), Mermaid fences and `$$` display maths open in the side editor (`static/side.js`) instead
  of a text box: double click, Enter on the selected block, or a second click. The panel sits at the right of the
  window: the source (a plain text area; Tab types two spaces), a live preview 150 ms after typing, and the error
  under them. The language (the fence's info string) is a field of its own; typing `mermaid` there makes it a diagram.
- Done (or Cmd+Enter) writes the block back as one source-editor change, so it is one undo step. Esc or Cancel writes
  nothing. Typing in the panel changes nothing in the file until Done (unlike text boxes, which type into the file):
  a preview is cheap to throw away, and Esc must mean "as it was".
- If the block's lines changed while the panel was open (an undo, a reload from disk), Done refuses and says so:
  nothing is written over text the panel did not see.
- A code fence is written with a fence longer than any backtick run starting a line of its body (so the body can
  never close it early). A formula refuses a blank line or `$$` inside it (both would end it): the error shows and
  Done writes nothing until it is fixed. A broken formula or diagram is still written: the error is the preview's.
- A new Code, Maths, Diagram or Calculation block from the insert menu (the `+`, or `/` in a text box) opens the side
  editor empty and is added to the file only on Done, after the block it was asked for (after its text, never after
  trailing blank lines).
- Previews use the page's own KaTeX and Mermaid (`previewMaths`, `previewDiagram` in rich.js) with the document's
  options and limits; a diagram preview is an image from a blob: URL, released when the next one is drawn. A diagram
  that does not parse keeps the last good picture, dimmed, with Mermaid's message.
- Plain code has a plain-text preview (no syntax highlighting: no highlighter is bundled). Calculations show their
  source; their results show in the document and the split, as before.

## R17.2 Maths
- `/maths` (also `/math`, `/formula`, `/latex`) and `$$` typed alone in a text box open the side editor on a new
  display formula; the text box goes (the `$$` typed is not left in the file). Done adds `$$` / TeX / `$$` after the
  block it was typed in.
- Template buttons above the source put TeX at the cursor (fraction, root, power, sum, integral, limit, matrix, cases,
  aligned): each one typesets in KaTeX without an error and compiles in mdq (tested). They are typed into the text
  area (`execCommand("insertText")`), so the area's own Cmd+Z undoes them.
- A broken formula shows KaTeX's message under the preview (the formula is drawn with the error in red, as the
  document does) and Done still writes it: the source is the user's, and the document shows the same error.
- `$x$` in a text box's toolbar wraps the selection as inline maths (or puts `$x$` with the x selected). Inline maths
  stays in the text box (no side editor): it is a few characters inside a sentence.

## R17.3 Diagrams
- The insert menu's one "Diagram" became three: "Diagram: flowchart", "Diagram: sequence", "Diagram: state" (all found
  by `/diagram`). Each opens the side editor on a small, valid Mermaid template with no click handlers, links or
  styles. The side editor's buttons (Flowchart, Sequence, State) start again from a template (they replace the
  source, as typing would: the text area's Cmd+Z brings the old one back).
- The preview is the document's Mermaid set-up (R3.6 / R4.9 / R10.3): `securityLevel: "strict"`, a diagram's
  `%%{init}%%` cannot change security, theme or styling, the picture is an `<img>` from a blob: URL. Tested with click
  callbacks, `javascript:` links, HTML labels, a `loose` init directive and remote image URLs: no dialog, no script,
  no SVG, link or frame in the page, no request off the page's server.
- A diagram that does not parse shows Mermaid's first lines of error; the last good picture stays, dimmed. Done still
  writes it as typed (the document then shows its source with the error, as before).

## R17.4 Footnotes
- "Add a footnote" (¹) in a text box's toolbar puts `[^n]` after the selection (or at the cursor) and `[^n]:` at the
  end of the document, after one blank line, in ONE source-editor change: the text box's typing so far, the number
  and the note go in together (the box's own input event is held while the number is put in), so one Cmd+Z on the
  blocks takes both away. n is one more than the largest number used as an id; ids like `[^note]` are left alone.
- `/api/blocks`: a paragraph that starts with `[^id]:` is a `footnote` block with its `notes` (id, lines, text rendered
  without the label). Consecutive notes are one paragraph in mdq's outline, so one block holds them, one row each.
- On the surface, `[^id]` in rendered text (not in code or maths) is a footnote number: a button. A click (or Enter)
  opens the note in a popover: its Markdown to edit (Enter or Save writes one change; a blank line is refused, it
  would end the note), Go to note, Close. A number with no note says so and offers Add note. The page builds the
  numbers with DOM nodes from text; no HTML is made from the text.
- A number deleted (in a text box, or with its block) while its note stays offers, in a bar above the blocks, to delete
  the note ("Delete note" / "Keep"). Nothing is deleted without that click. The note goes with one blank line beside
  it; the file keeps its final line ending.
- mdq refuses a number without a note when it compiles (the document shows the problem): the popover's Add note fixes
  it. A note without a number is allowed by mdq (G38) and stays.

## R17.5 Citations
- `POST /api/bibliography {path, text?}` lists the entries the document can cite: mdq's `bibliography()` (mdq PR 7,
  E8.1i) through the adapter, with the document's unsaved text in place of the file (a folder document; a package
  member is read from the package). Read-only. A missing or malformed bibliography answers no entries and the problem.
- `[@` typed in a text box, or `/cite` (the Citation item writes `[@]` and opens the picker), lists the entries:
  "Label year · title", filtered by every word typed after `[@` against key, label, authors, title, container and
  year (at most 50). A locator field under the list (also filled by what follows a comma: `[@knuth, p. 12`). Enter,
  Tab or a click writes `[@key]` or `[@key, locator]` in place of what was typed (and of the `]` the menu item
  brought). A locator loses `[`, `]` and line breaks, which would end the citation.
- The picker never offers a key that is not in the bibliography. A typed one is marked on the surface (wavy red,
  "@x is not in the bibliography"); mdq's compile reports it (MDQ_UNRESOLVED_REFERENCE) in the problems list, as
  before. Known citations show their entry as a tooltip. Marks are DOM nodes made from text.
- The page reads the bibliography once per document and front matter (a cache keyed by both): typing elsewhere does
  not ask again. A bibliography file changed on disk is read again when the document is opened again.
- No bibliography: the status bar says how to declare one (`bibliography: refs.bib` in the front matter).

## R17.6 Embeds and table of contents
- `/embed` (the Embed item writes `![[`) and `![[` typed in a text box open the document menu (R15.7's, named "Embed"),
  then a menu of the chosen document's headings ("Whole document" first, indented by level). The pick writes
  `![[path#Heading]]`, the path relative to the document as links are, the heading by its visible text (MDQ spec
  3.1: what mdq matches; a slug does not match).
- `POST /api/embed {path, heading?}`: the document's headings (level, visible text, portable anchor, line) and the
  section's exact source and HTML. The section is sliced from the file (`render/sections.py`, from mdq's outline:
  a heading up to the next heading of the same or a higher level; without a heading, the file without its front
  matter). Tested against mdq: the section is the one `![[...]]` compiles to. Read-only; a missing heading or file
  answers the problem.
- `/api/blocks`: a paragraph that is only `![[target]]` is an `embed` block (an embed inside a sentence stays text);
  one that is only `[[toc]]` is a `toc` block.
- An embed's card shows the embedded section rendered (maths typeset; diagrams stay source there, so the surface's
  own diagrams keep their pictures), with Open (the document, at the heading), Change heading (a menu; rewrites the
  line, one change) and Unembed (replaces the line with the section's exact text, one change). A missing document or
  heading shows on the card in red and in the problems list (mdq's own error).
- Sacrifice: Unembed copies the text as the other file has it. Its relative links and images, `{{variables}}` and
  footnote ids are the other document's: when it comes from another folder the status bar says its links are still
  relative to that folder. Rewriting them would be mdq's job (spec 3, import rebasing); not done here.
- The table of contents card lists this file's headings as the surface has them (indented by level). The compiled
  document's TOC also lists imported headings (mdq); the split shows that one.

## R17.7 Gate
- `test_r17_7_gate.py`: the CSP is unchanged; `/api/bibliography` and `/api/embed` need the token and the Host
  check and write nothing; they are the only new routes; footnote notes and embedded sections are server HTML,
  sanitised (hostile samples and every sample folder). In the browser: hostile TeX, diagrams and an embedded hostile
  document load nothing from the network and run no script; one session uses every R17 tool, saves, locks, and the
  compiled document shows the citation with no problems.
- Edited on purpose: `test_r15_8_gate.py` and `test_r16_6_gate.py` list the places that set `innerHTML`; footnote
  notes and embeds add `note.html` (both still server HTML only).
- The side panel and the footnote popover are added to the page body (the right pane covered them). The side panel
  is in the page only while it is open (left in, it moved the Versions restore button and broke R12.5's test).
- A footnote added right after `]` (as in `[@key]`) gets a space first: mdq reads `[@k][^1]` as a reference link and
  leaves both unresolved without an error. Open question for mdq: should that be an error, or both resolved?
- The insert menu item is "Contents (TOC)", not "Table of contents", so `/tab` still finds only Table.
- WebKit: the container's WebKitGTK (MiniBrowser + WebKitWebDriver) ran the R17 session by hand, 23 of 23 checks
  passed. It is not Safari on a Mac; the Mac run stays Victor's.
- Failing in the container on `main` too (not R17): `test_r10_3_rich_dark` maths colour, `test_r16_3` toggle in a
  column, `test_r16_4` insert columns and drag, `test_r15_4` container from the menu. Flaky: `test_r14_6_gate`
  history session.

## R17.8 Victor's Mac run
- Four browser tests from R15 and R16 failed on Victor's Mac in Chromium and WebKit. They also failed now and then in
  the container on `main`, so R17 did not cause them. Three of them (`test_r15_4` container from the menu, `test_r16_3`
  toggle in a column, `test_r16_4` insert columns and drag) typed before the new text box had opened. A picked block
  opens its box after one `/api/blocks` answer, and keys typed before that are lost. They now wait until the new box
  has the focus (edited on purpose).
- `test_r15_8_gate` pressed End after a double click. Since R16.10 a double click selects the word, and on a Mac End
  does not move a text box's caret, so the typing replaced the word. The test now puts the caret at the end directly
  (edited on purpose, as PR 148 did for R15).
- Open: `test_r16_12_undo_in_box::test_undo_bold_and_a_highlight_off[webkit]` on the Mac undoes Cmd+B and == in one
  Cmd+Z. In WebKitGTK they are two undo steps. Mac WebKit may group undo steps by the native event, and Playwright's
  keys are not native events. Victor will check by hand whether the app does the same.

## R17.9 Undo test on the Mac
- Victor checked by hand on 2026-12-17: in the app, Cmd+Z undoes Cmd+B and == as two steps. Only Playwright's Mac
  WebKit groups them into one step, because its keys are not native events. `test_r16_12` now undoes each tool on its
  own (edited on purpose).

## R17.10 The note on lock stays
- Victor's Mac: a new highlight seemed to vanish when he locked. Locking with unsaved edits shows the saved file and
  keeps the edits as a draft (R13.3). The note "Unsaved edits kept: unlock (E) to get them back" was then replaced by
  "Rendered <time>" when the file's render came back, so nothing said why the highlight was missing. The note is now
  written again after that render.

## R17.11 The split's right side is always Rendered
- Victor's Mac: in MD native with the split on, a new highlight showed in the blocks but not on the right. MD native
  switched the whole page, the split's right side included, to plain Markdown, which has no highlights.
- Victor chose (2026-12-17): the right side of a split is always the Rendered page, whatever the left side shows
  (MD native, Source, unlocked or the locked read-only split). MD native shown alone stays plain Markdown. The
  document pane is rendered again when it changes between the two (`docProfile()`, `shownProfile` in main.js).

## R17.12 Delete buttons
- Victor (after R17 merged): a click on a block opens it for editing, so a code, maths or diagram block, an embed or a
  table of contents was hard to delete. Now: the side editor has "Delete block" (an existing block only, not a new
  one), an embed's card and a table of contents' card have "Delete", and a footnote's note has "Delete footnote".
- Delete footnote removes every `[^id]` in the text (and the space before it) and its note: footnotes are almost
  always used once. Each delete is one change, so Cmd+Z brings it back. This is follow-up work on branch
  `r17-followup`, reviewed in one PR to main.

## R17.13 Embeds show unsaved edits
- Victor's Mac: a formula showed in the preview's embedded section but not on the embed's card. The preview compiles
  the unsaved edits of every file the page edits (R13.5); the card read the embedded file from disk. `/api/embed` now
  takes the page's unsaved `text` of the embedded file (optional, as long as a draft may be; the file must exist;
  nothing is written), and the card sends it.

## R17.14 mdq pinned to the merge of PR 7
- mdq PR 7 (E8.1i, public `mdq.bibliography()`) merged as 1b39b64. The reader pins that commit instead of the PR's
  head, and the library vectors are synced from it (only the commit id changed).

## R18.1 Front matter is edited by mdq, one key at a time
- The reader never writes YAML. mdq PR 8 (E8.1j) adds a public front-matter editor: set, remove or rename ONE key
  (nested keys by path), keeping every other line, comment and quote style byte for byte, and checking the result by
  reading it again (refused otherwise, nothing changed). The reader pins that PR's head (59c4a3c) until it merges.
- `/api/metadata` works on the unsaved text the page sends (any change needs it) and answers the new text: the page
  puts it in the source editor as one change, so drafts, Cmd+Z, Cmd+S and versions work as for any edit. Values are
  JSON without floats (a float would not come back the same); depth 8, 500 items, 10,000 characters a string.
- A source's "is it used" check compiles the document without that variable, with the snapshot and inputs: mdq
  fails fast, so "used" may also mean "something else is wrong". When mdq cannot tell, the page asks anyway.
- Inside a package, sources are listed and tested as saved (the overlay of unsaved text is for folder documents).

## R18.2 Properties tab
- Key I opens it (P, V, D, E, S, 2, B, C, R and , were taken). It shows `title`, `author`, `date`, `lang` and
  `bibliography` as fields; `lang` follows Pandoc's name. A list field writes a list when commas are typed or the key
  held one. A value that is not text (a date mdq reads as a date, a map) shows read-only: change it as YAML.
- "Edit as YAML…" opens the whole front matter in the side editor (kind `yaml`, no preview); Done asks mdq to read
  the result first and refuses YAML it cannot read. Only one side editor panel is open at a time.

## R18.3 Sources and "is it used"
- Remove first asks the server whether the document uses the variable: mdq compiles the text without it. mdq stops
  at the first sourced value that has no recorded entry, so every other sourced variable (in the text and in the
  metadata files it reads) becomes an input with a stand-in value of its type for that check only. "Used" means mdq
  reports the name as unknown; anything else is "cannot tell", and the page asks anyway (Remove anyway / Keep it).
- An unused variable is removed at once (Cmd+Z brings it back). A source declared in another metadata file is listed
  but edited there. A named source (`sources:`) is edited where it is defined; renaming a variable keeps its source.
- While the document waits for a Refresh, editing it or using the Properties tab no longer switches the right pane to
  Data on every preview.

## R18.5 Gate
- Every UTF-8 sample document: a key set then removed, and the first key renamed and named back, gives the text back
  byte for byte. Packages are left out (one page each, saved by the package writer).
- A WebKit run (WebKitGTK, the engine family of the Mac app) found a race: a field emptied and typed again at once
  sent "remove" and "set" together, each from the same text, and the remove landed last. Changes from the tab now
  run one after the other, each on the text the one before left.

## R18.6 Properties for a new document
- Victor (testing R18): a new document seemed to have no way to add metadata. It has no outline and no data, so the
  right pane stayed closed; the editor had the focus, so the I key typed "i". The pane button (D) now opens
  Properties when the document has no other tab (it opened Versions before).
- Variables without a source can be added through "Edit as YAML…" for now; a Variables editor is R19. New metadata
  or data files can only be copied in (drop on the Explorer, R9); making them is R24 Project files.

## R18.7 Hover feedback
- Victor (testing R18): no feedback on hover over files or menus. The hover colour was too close to the side pane
  (light #eaeef2 on #f6f8fa); it is now #dde3ea (dark #2d3642). Folders, the activity bar and menu items gained a
  hover background; a menu's keyboard choice keeps the selected colour so the two stay apart. The app's own menu bar
  is the system's (Tauri) and is not styled by the page.

## R18.9 Add property and Add variable
- Victor (testing R18): on a new page there was no way to add a property of his own or a variable. "Add property…"
  adds any key with a text value (other values: Edit as YAML); each other key has a remove button. A Variables
  section lists the variables without a source: their values are typed under Data (Inputs, R4), as mdq declares
  them (no `value:` key in the spec). "Add variable…" writes `name: {type, unit}`; Remove asks first when the page
  uses it. The full variables editor (rename with every use, the {{ picker) stays R19.
- The "is it used" check now also gives untyped inputs a stand-in value, so a page still waiting for its inputs can
  answer.

## R18.10 mdq pinned to the merge of PR 8
- mdq PR 8 (E8.1j, the public front-matter editor) merged as dc57cd5. The reader pins that commit instead of the
  PR's head, and the library vectors are synced from it.

## R19.1 Variables panel
- The panel lives in the Properties tab (where R18.9 put Variables), not in a tab of its own: variables are front
  matter, and one tab keeps one "Edit as YAML".
- A value typed with a fraction ("2.5") is sent as text with `number: true` and written by mdq as a YAML number
  (exact Decimal on the server, never a float). Whole numbers are sent as JSON integers; anything else is text, which
  mdq reads as a quantity or money when it is one (`0.43 kW`, `120 EUR`). A boolean stays a boolean.
- What a variable is now (its value) comes from the last render that compiled. Before one (a document still waiting
  for inputs), a text value ending in .yaml, .yml or .json is labelled a data file by its name: only the label.
- Variables from a sidecar or a folder's `.mdq.yaml` are listed apart and not edited here (edit that file).
- Open (R19.3): Rename, and saying WHERE a variable is used, need a list of uses with positions from mdq (asked).

## R19.3 Rename a variable
- Victor chose (2026-12-17) to add `mdq.variable_uses` to the library (mdq PR 9, E8.1k) rather than rename the
  declaration only: the reader may not scan `{{` or calc itself. The reader pins the PR's head (2006cca) until it
  merges; then re-pin the merge commit and run `scripts/sync_library_vectors.py`.
- The server makes the new text (`POST /api/variables/rename`): every use of the variable mdq lists, from the last
  to the first (offsets are code points, which are Python str indices), then the declaration through mdq's
  front-matter editor. The page puts it in the editor as ONE change.
- Refused: a new name that is already a declared variable, already used here (`{{new}}`, a calc name) or a calc
  result (`new = ...` in a calc block would capture the renamed uses), and `document`/`calc`.
- Only variables declared in this document's front matter are renamed, and only uses in this file. Other documents
  that import it, and sidecars, are not changed (said in the rename form's wording later if it matters).

## R19.2 Insert picker
- The picker's names and values come from the last render that compiled (`data.variables`, `data.document`,
  `data.calc`): what mdq computed, nothing parsed by the page. Lists, mappings and list items (`rooms[0]`) are not
  offered: MDQ interpolates scalars with dotted names only.
- "New variable x…" is offered for any new plain name typed after "{{"; it inserts `{{x}}` and opens Add variable
  (Properties tab) with the name filled in and the focus on Value. Until it is declared, `{{x}}` is mdq's problem.
- The picker is in the block editor's text boxes (where "[[" and "[@" pickers are). The Source view's editor has no
  picker yet.

## R19.4 Calc editor
- The results beside each line are mdq's: the page renders the document with the file's text and the block as typed
  (`POST /api/render` with drafts, the plain profile, the document's inputs and valuation) and shows the block's
  `data.calc` results by line. No new API, and the page computes nothing. mdq is fail-fast, so only the FIRST error
  is shown (on its line when it is in the block, else under the preview) and no results come with it.
- A block with an error can still be written (Done): mdq reports it in Problems, as for any typed text.
- Calc blocks are found by their fence line in the composed text; a block's lines are counted from 1 after the fence.

## R19.5 Units
- Suggestions only: where a unit is being typed is guessed from the line (letters after a number or after `to`), as
  the calc lexer reads units, but nothing is decided by it. mdq still reads the line and its results or error show
  beside it (R19.4). The list is mdq's catalogue (`GET /api/units`), the whole symbol first, then symbols and names
  that start with what was typed, at most 8.
- Currencies (three capitals) are not suggested: they are not in the catalogue, and any ISO code works with a rate.

## R19.6 Calc toolbar
- The toolbar is the calc editor's tool row (where maths and diagram templates are), not a bar on the page: a calc
  block is edited in the side editor (R19.4).
- "Uses" lists the `calc` uses mdq reports on the block's lines (metadata variables, not the block's own results),
  for the text as typed. A click opens the Properties tab and marks the variable's row.
- "Show in page" is the page's existing calc switch (R4.5): it re-renders with calc sources shown and writes nothing.

## R19.7 Gate
- The gate runs on every sample document (plain .md/.mdq, packages and age files skipped): calc results from the
  render's data are compared with `mdq.evaluate` on the same files, snapshot, rates and inputs.
- A rename that another file of the project also uses is expected to fail with mdq's undefined-variable problem
  naming the old variable (the reader renames uses in this document only); renaming back must give the file byte
  for byte.
- WebKit was not run in the container (no WebKit there); Chromium browser tests pass.

## R19.8 No JS numbers for values
- The full suite's R4.6 rule (no `Number(` in static JS) caught whole numbers being sent as JS numbers. Every
  numeric value now goes as decimal text with `number: true`; the server turns it into a Decimal and mdq writes it
  as a YAML number (`12`, `2.5`).

## R6.7 Outline tab always clickable
- Victor (2026-12-17): the Outline tab was greyed on a new page. It was enabled only with two or more headings.
- Now it is enabled for every document. With no headings it shows "No headings yet" and how to add one.
- Kept from R11.1 and R18.6: an outline of fewer than two headings never opens the pane by itself. It is shown only
  once the user clicks Outline for that document; opening another document goes back to the old choice.
- Decision (Victor, 2026-12-18): the package follow-up (R6.7-R6.9) is built after R19 merged. "Make a plain .mdq a
  package" was not chosen: a plain text `.mdq` (what New Document makes) still cannot hold other files.

## R6.8 Package files in the Explorer
- Replaces the parked `r6.6-explorer` branch (built before the R9 Explorer; not revived, rewritten in `members.js`).
- A package row gets a fold arrow; the row itself still opens the package's first page. Unfolded, it lists the
  members from `POST /api/package` (the same Package view as Data > Package; never writes). `.mdq-reader/` (the
  reader's history inside the package) is not listed.
- Unfolded packages are remembered for the tab (sessionStorage), not across launches. The package of the document
  shown unfolds by itself. A render answer refreshes the list (no second request).
- Members are listed by their full member name (`sections/team.md`), flat, not as nested folders: packages are
  meant to be one page with a few files (Victor, 2026-12-13).
- A locked package says "Locked: open the package to unlock it"; a broken one points to its problems.

## R6.9 New file in a package
- "New file…" is under the files of the Package section in the Data pane (Victor, 2026-12-18: "create file
  there") and the last row of an unfolded package in the Explorer. Both use the same control (`members.js`).
- A name without a known ending gets `.md`; `/` makes folders. A document starts like New Document (`# name`, and
  for `.mdq` a title in its front matter); a text file starts empty. Images and other binary files are not added
  here (drag and drop into packages is not planned).
- Reader-side writer (Victor's R13.7 choice, no mdq change): `package_writer.add_member` adds ONE member at the end,
  never replaces one; taken names (any letter case, or a file/folder clash), `manifest.yaml`, `.mdq-reader/` and
  unsafe names (absolute, `..`, backslash, colon, control characters, `*?"<>|`, spaces around a part, a part ending
  with a dot) are refused. mdq must open the new package and read the file back, or nothing is written.
- The package file is written like a member save (R14): no new version in the project folder, which keeps only the
  package's original. The new file has no history entry until its first save.
- An encrypted package must be unlocked; it is encrypted again to the same key. A package with unsaved edits in
  the editor must be saved first (otherwise that save would meet a changed package, 409).

## R6.10 A plain page becomes a package
- Victor (2026-12-18): "If it's an mdq, it doesn't need to offer anything, you may simply add them and the app should
  create the minimum files". A plain `.mdq` page (New Document's kind) has a Package section in the Data pane with a
  short note and "New file…". Adding a file rewrites the page, under the same name, as a package.
- Minimum files (spec/package.md): a root `manifest.yaml` declaring `format: mdq`, `version`, `entrypoint` and
  `features`, plus the Markdown entrypoint. Nothing else is required. The page becomes `document.md` (bytes
  unchanged, front matter included), as in the spec's example manifest.
- Manifest written: `format: mdq`, `version: '0.1'`, `entrypoint: document.md`, `features: [core, package]` (as the
  samples). mdq 0.1 does not check `features` against what the page uses. OPEN QUESTION: should the reader declare
  `rich`/`calc` when the page uses them? Not decided; the spec says a manifest declares the features it requires.
- Safety: mdq must open the package, read the new file back, and compile the page inside it with no error it did not
  have as a plain page. A page that reads files beside it (a bibliography, an image, an import) would lose them and
  is refused with a message; nothing is written. Unsaved edits to the page must be saved first.
- Saved as a normal new version of the file (R12, note "Made a package (added NAME)"): the plain page stays in
  Versions. From then on, member saves follow R14 (history inside the package).
- Known limit: recorded source values (R5 snapshot) are kept per document path; after the change the page's path is
  `<name>.mdq/document.md`, so a sourced page may ask to refresh its values again.

## R20 Explorer and project files (UI revamp, 2026-12-19)
- Victor moved a UI revamp ahead of every other feature (2026-12-19): epics R20-R25, designed on the UX wireframe
  canvas; the later epics were renumbered R26-R38 (Roadmap 2 doc). R20 takes in the old Project files epic.
- R20.1: the activity bar uses the icons Victor agreed on board 10: Projects (two layers) first, Files (a folder:
  the Explorer, renamed), Settings (gear) at the bottom. Search, Tags and Links get their icons with their epics
  (R29, R32), not as empty panes now.
- R20.2: the project's name heads the Files pane and opens a menu of projects (this one marked), New project… and
  Open folder…. Same desktop requests as the Projects view (R11.3), so the shell needed no change. In a plain browser
  the list shows but cannot switch.
- R20.4: one + menu in the Files pane: New page, New folder, New package, Import files…. It replaces R13.6's Files
  view. A new item is named in place in the tree (VS Code style) in the folder last clicked, or the current
  document's folder. Typed names are never numbered: a taken name is refused (409), for folders too (R9.5 drops still
  number). New package = manifest.yaml + document.md holding the same first text as a new page, opened by mdq before
  it is written. Import files copies like a drop (a taken name gets a number: the user did not type it).
- R20.4 leaves out "Add link" (a web bookmark), drawn on the canvas: what file it makes is still open with Victor.
  "Changed lately" (the old Files view's list) goes to the project dashboard (R23).
- R20.5 Rename and Duplicate (right-click a file or folder in the tree; F2 renames). Rename is in place and never
  replaces anything: a file is renamed by a hard link then removing the old name (`os.rename` would silently
  replace); a folder is renamed after a check, under a lock. A change of case only works on case-insensitive disks.
  The reader's data follows the path: versions, drafts and recorded source values are moved, and the JSON that
  names the path inside them is rewritten (each store checks it). If data of an earlier file with the new name is
  in the way, both are left as they are and the reply says so (`history_kept: false`). Approvals (R5.3) are kept
  per absolute path, so a renamed document with sources asks again.
- R20.5 Duplicate makes "name copy.ext" ("name copy 2.ext", ...), beside the original, with no versions (its first
  save keeps its original like any new file). Symbolic links inside a duplicated folder are left out. Package
  members are not renamed from the tree (a package is changed whole). A file with unsaved edits in the editor must be
  saved or undone first.
- R20.6 Move: drag a row of the Files tree onto a folder (onto a file: beside it; onto the empty part of the pane:
  the top), or "Move to…" in the tree's menu. The move itself follows R20.5's rules (never replaces; reader data
  follows). Before it, `POST /api/files/move-check` compiles every document once (at most 500) and lists the links
  that cross the edge of what moves: from documents outside into it, and from moved documents to the rest, unless
  they still lead to the same file from the new place. It covers Markdown links and images (R2.5's link reading)
  and everything mdq reads (imports, `[[links]]`, embeds, metadata files). Links written from the top (`/x.md`) are
  left out. If any would break, a panel in the Files pane lists them with Move anyway / Cancel (not a browser
  dialog). R20.6 only warns: updating the links is not done (it would rewrite other documents; a later choice for
  Victor, e.g. with R32 Backlinks).
- R20.7 Move to Trash (tree menu, or Cmd+Backspace on a row; no confirmation, as in Finder, since it can be put
  back). The server uses `send2trash` (new dependency; on macOS through `pyobjc-framework-Cocoa`'s NSFileManager,
  bundled with `--collect-submodules send2trash` and checked by the sidecar's `--self-test` "trash"). It never
  deletes for good: no Trash for the file means an error and nothing changes. The file's versions stay in
  `.mdq-reader`, so a file put back from the Trash keeps its history.
- R20.7 Reveal in Finder (desktop app only): the page asks `/_desktop/reveal?path=P`; the shell resolves P against
  the asking window's project and refuses `..`, hidden parts, absolute paths and links leading out
  (`inside_project`), then calls tauri-plugin-opener's `reveal_item_in_dir`. The same check guards R20.3's
  `/_desktop/open-file`, which also opens only kinds of file that cannot run anything (`SAFE_TO_OPEN`).
- R20.3 Pictures in the tree open in the page (the source pane, read-only, served by `/doc/<path>` like a picture
  in a document; an `<img>` never runs a script, SVG included). Other files open in their own app only in the
  desktop app and only for harmless kinds (PDF, pictures, media, text, office files without macros; `SAFE_TO_OPEN`
  in lib.rs decides, the page's `OPENS_IN_APP` mirrors it and a test keeps them equal). SVG is NOT on the list:
  its default app is often a browser, which would run scripts inside it. Everything else (scripts, apps, HTML,
  macro documents) is only listed; Reveal in Finder shows it. In a plain browser no file opens outside the page.
- R20.8 Gate (tests/test_r20_8_gate.py): every R20 write endpoint refuses `..`, absolute paths, hidden parts, `\`,
  NUL and paths through symbolic links, and changes nothing inside or outside the root when it does; nothing
  existing is overwritten (taken names: 409, new pages get a new name); a renamed then moved file keeps its
  versions; Duplicate leaves out links. Fixed on the way: `/api/files/move-check` now refuses paths the Explorer
  may not change (it only read before, but answered for any path); moved reader data is retargeted in its text,
  so numbers are never re-read as floats (R4.6). `host/manage.py` joins the allowed writers (the reader's own
  data follows a moved file). Known failures, as on main: test_r10_3 maths colour (container fonts) and the
  flaky test_r18_6 front-matter race.
