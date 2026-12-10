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
