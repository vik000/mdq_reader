# mdq_reader — Test plan

All tests are Python, one file per feature: `tests/test_r<milestone>_<n>_<name>.py`.

| Feature | Test file | What it proves |
|---|---|---|
| R1.0 | `test_r1_0_scaffold.py` | The package imports; mdq is installed from the pinned source, exposes the public API R1 uses and compiles a document |
| R1.1 | `test_r1_1_adapter.py` | Good file, calc in a subfolder, MDQ error with location, missing file, folder, non-UTF-8, `..`/absolute/symlink escapes denied, raw HTML passed through, only the adapter imports mdq |
| Samples | `test_r1_samples.py` | Each sample in `samples/` compiles and shows the features it claims; 04 is unresolved without its snapshot |
| R1.2 | `test_r1_2_render.py` | 20 hostile snippets and `samples/05-problems/hostile.md` come out inert; tables, alignment, task lists, footnotes, heading ids, block anchors, relative images survive; page has a CSP and escapes title and diagnostics; `mdq-reader render` exit codes 0/1/2, `--root`, `-o`, `--open`, each problem sample shows its located diagnostic |
| R1.3 | `test_r1_3_server.py` | Render contract (launch document, another document, problems as data, sanitised HTML); paths outside the root denied; missing/wrong token 401; wrong Host 400 (DNS rebinding); cross-site Origin 403; security headers on every response incl. refusals; no OpenAPI/docs routes; a real uvicorn server on a loopback socket end to end; `serve` usage errors and port in use |
| R1.4 | `test_r1_4_frontend.py` | Page and static files served (no token, CSP, nosniff); no inline scripts or styles; nothing loaded from the network; only `api.js` calls the backend; diagnostics inserted as text only; images rewritten to `/doc/` and served sandboxed; `/doc/` serves only images under the root (documents, data, missing files, `..`, encoded `..`, absolute paths, symlinks out: 404) and still checks Host |
| R1.5 | `test_r1_5_launcher.py` | The browser opens only after the server is ready, gives up quietly; `serve --open` end to end (opened URL serves the page and, with its token, the API); no browser without `--open`; default root = outermost `.mdq.yaml` folder, bounded by the git repo and home; handbook renders without `--root`; explicit `--root` wins; "leaves the root" hint only for `..` escapes |
| R1.6 | `test_r1_6_browser.py` | In real Chromium and WebKit: GFM sample (table alignment under the CSP, disabled task boxes, strikethrough); token removed from the address bar and kept on refresh; handbook image loads and TOC link scrolls; error document shows a located problem; hostile sample: no dialogs, no requests to other hosts, no dangerous elements; Reload/`R` picks up edits and keeps the scroll position; no token: the page says so. Skipped per browser when not installed |
