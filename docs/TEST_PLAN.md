# mdq_reader — Test plan

All tests are Python, one file per feature: `tests/test_r<milestone>_<n>_<name>.py`.

| Feature | Test file | What it proves |
|---|---|---|
| R1.0 | `test_r1_0_scaffold.py` | The package imports; mdq is installed from the pinned source, exposes the public API R1 uses and compiles a document |
| R1.1 | `test_r1_1_adapter.py` | Good file, calc in a subfolder, MDQ error with location, missing file, folder, non-UTF-8, `..`/absolute/symlink escapes denied, raw HTML passed through, only the adapter imports mdq |
| Samples | `test_r1_samples.py` | Each sample in `samples/` compiles and shows the features it claims; 04 is unresolved without its snapshot |
| R1.2 | `test_r1_2_render.py` | 20 hostile snippets and `samples/05-problems/hostile.md` come out inert; tables, alignment, task lists, footnotes, heading ids, block anchors, relative images survive; page has a CSP and escapes title and diagnostics; `mdq-reader render` exit codes 0/1/2, `--root`, `-o`, `--open`, each problem sample shows its located diagnostic |
| R1.3 | `test_r1_3_server.py` | No token 401, wrong Host 400, escape gives a diagnostic, CSP present |
| R1.6 | `test_r1_6_browser.py` | Playwright smoke test in Chromium and WebKit |
