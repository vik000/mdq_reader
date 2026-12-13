# Package problems

Packages that are broken on purpose. Open this folder with **Open Folder…** and click each one: the reader must
show a clear problem every time, never crash, never show a blank window and never run anything.

| Package | What is wrong | What you should see |
|---|---|---|
| [not-a-zip.mdq](not-a-zip.mdq) | starts like a ZIP, then plain text | a problem: not a valid package |
| [truncated.mdq](truncated.mdq) | half a download | a problem: not a valid package |
| [no-manifest.mdq](no-manifest.mdq) | no `manifest.yaml` | a metadata problem |
| [missing-entrypoint.mdq](missing-entrypoint.mdq) | the manifest names `document.md`, which is not there | a missing-file problem |
| [path-traversal.mdq](path-traversal.mdq) | a member named `../escaped.md` | refused for security; nothing written to disk |
| [bad-variable.mdq](bad-variable.mdq) | a typo, `{{nmae}}` | an undefined-variable problem with its line |
| [hostile-html.mdq](hostile-html.mdq) | a script, an `onerror`, a `javascript:` link, an iframe | the text renders, nothing runs, no alert appears |
| [garbled.mdq.age](garbled.mdq.age) | looks encrypted, but the bytes are garbage | a problem: invalid age file (no key prompt) |

Also try a **wrong passphrase** on `../11-package-shelf/diary.mdq.age`: the reader should say so and let you
try again.

These files are made by `uv run python scripts/build_sample_packages.py` (no sources: see `broken_packages()`).
