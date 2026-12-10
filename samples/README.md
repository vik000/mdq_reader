# Sample documents

Four small projects that show what the mdq library can do. Each folder is a root: paths in a document are
relative to it, and nothing outside it can be read.

| Sample | Entry | Shows |
|---|---|---|
| [01-trip-budget](01-trip-budget/) | `trip.mdq` | frontmatter and `{{document.*}}`, variables, `calc` with money, percentages and unit conversions, `:::for` loops, `:::if` conditions, GFM table, task list, strikethrough |
| [02-team-handbook](02-team-handbook/) | `handbook/handbook.mdq` | metadata cascade (`.mdq.yaml` in the project and the folder, `.meta.yaml` sidecar), a YAML data file, imports of a whole file, one section and one block, `[[toc]]`, `[[...]]` references, a block anchor, image links rebased |
| [03-field-notes](03-field-notes/) | `notes.mdq` | callouts, highlight, inline and display maths, footnotes, citations from a `.bib` file, details, columns, and how each falls back to plain Markdown |
| [04-portfolio](04-portfolio/) | `portfolio.mdq` | a declared HTTP source, a value recorded in a snapshot (no network on compile), a host-supplied input, a data file, calc on a sourced value |

## Build them by hand

From the repository root, after `uv sync`:

```
uv run mdq build trip.mdq --root samples/01-trip-budget
uv run mdq build trip.mdq --root samples/01-trip-budget --input audience=finance   # the :::if section appears

uv run mdq build handbook/handbook.mdq --root samples/02-team-handbook

uv run mdq build notes.mdq --root samples/03-field-notes                  # commonmark: maths becomes code
uv run mdq build notes.mdq --root samples/03-field-notes --profile gfm    # gfm: $maths$ kept

uv run mdq sources portfolio.mdq --root samples/04-portfolio              # what it declares, offline
uv run mdq build portfolio.mdq --root samples/04-portfolio --input quarter=Q4 --snapshot samples/04-portfolio/snapshot.json
uv run mdq build portfolio.mdq --root samples/04-portfolio --input quarter=Q4   # no snapshot: MDQ_SOURCE_UNRESOLVED
```

`uv run mdq check ENTRY --root ROOT --format json` prints the diagnostics and calc results as JSON instead.

`04-portfolio/snapshot.json` is recorded by `uv run python samples/04-portfolio/record_snapshot.py`, which uses a
fake transport and never touches the network.

In the reader: R1 compiles with no inputs or snapshot, so samples 01 to 03 render and 04 shows its
MDQ_SOURCE_UNRESOLVED diagnostic. Inputs and snapshots arrive with sources and policy (R5).
