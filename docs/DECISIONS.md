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
