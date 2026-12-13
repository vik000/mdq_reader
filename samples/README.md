# Sample documents

Twelve small projects that show what the mdq library can do, plus a folder of problem documents. Each folder is a root: paths in a document are
relative to it, and nothing outside it can be read.

| Sample | Entry | Shows |
|---|---|---|
| [01-trip-budget](01-trip-budget/) | `trip.mdq` | frontmatter and `{{document.*}}`, variables, `calc` with money, percentages and unit conversions, `:::for` loops, `:::if` conditions, GFM table, task list, strikethrough |
| [02-team-handbook](02-team-handbook/) | `handbook/handbook.mdq` | metadata cascade (`.mdq.yaml` in the project and the folder, `.meta.yaml` sidecar), a YAML data file, imports of a whole file, one section and one block, `[[toc]]`, `[[...]]` references, a block anchor, image links rebased |
| [03-field-notes](03-field-notes/) | `notes.mdq` | callouts, highlight, inline and display maths, footnotes, citations from a `.bib` file, details, columns, and how each falls back to plain Markdown |
| [04-portfolio](04-portfolio/) | `portfolio.mdq` | a declared HTTP source, a value recorded in a snapshot (no network on compile; the reader replays `.mdq-reader/snapshots/portfolio.mdq.json`), a host-supplied input, a data file, calc on a sourced value |
| [05-problems](05-problems/) | several | hostile HTML that must not run, hostile maths and diagrams (`hostile-rich.md`), one file per kind of error (import cycle, missing import, heading or link target...), and broken links |
| [06-wiki](06-wiki/) | `index.mdq` (open the folder) | a multi-file project: folders, wiki links, links with `..`, a section import, source-relative images, duplicate and accented headings, a block anchor |
| [08-calc](08-calc/) | `solar.mdq` | R4: a variable file, two host-supplied inputs (`client`, `discount`), `calc` with units (kW, kWh, m2, degC, GiB, miles), money with percentages, currency conversion with exchange rates from `.mdq-reader/rates.json` |
| [09-sources](09-sources/) | `index.mdq` (open the folder) | R5: values from the network (crates.io). Opening never fetches: the page says what it asks for; turn the network on in Settings, approve the document, press Refresh; reopen it offline and the same table comes back from `.mdq-reader/snapshots/` (git-ignored in this sample) |
| [10-packages](10-packages/) | `index.md` (open the folder) | R6: `report.mdq`, a ZIP package (manifest, three documents, a data file, an SVG) opened in place; links, the image, calc and the source view work inside it. `secret.mdq.age` is encrypted (passphrase `harbour cafe`) and `keyed.mdq.age` to the published sample identity in `sample-identity.txt`: the reader asks for the key. Built from `.src/` by `scripts/build_sample_packages.py` |
| [07-rich](07-rich/) | `index.mdq` (open the folder) | every rich construct in the reader: all five callouts, highlights, details, columns, an extension container, inline and display maths, two Mermaid diagrams, `:::if`/`:::for`, footnotes and citations |
| [11-package-shelf](11-package-shelf/) | `index.md` (open the folder) | five more one-page packages: a recipe with a required input and an import inside the package, a rich field guide (maths, Mermaid, columns), a quote with inputs and currency conversion, `diary.mdq.age` (passphrase `lighthouse keeper`) and `ledger.mdq.age` (paste `sample-identity.txt`) |
| [12-package-problems](12-package-problems/) | `index.md` (open the folder) | packages broken on purpose (not a ZIP, truncated, no manifest, missing entrypoint, `../` member, undefined variable, hostile HTML, garbled `.age`): each must show a clear problem |
| [13-loose-documents](13-loose-documents/) | any file (Open File) | single files: plain-Markdown kitchen sink, meeting notes with a boolean input, maths and five Mermaid diagram kinds, a long page, every kind of link, an accented file name, an empty file |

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

## See them as HTML in your browser

`mdq-reader render` (a development tool, not part of the reader app) compiles a document, renders it to sanitised HTML and (with `--open`) opens it:

```
uv run mdq-reader render samples/01-trip-budget/trip.mdq --open
uv run mdq-reader render samples/02-team-handbook/handbook/handbook.mdq --open
uv run mdq-reader render samples/03-field-notes/notes.mdq --open
uv run mdq-reader render samples/05-problems/hostile.md --open        # nothing in it may run
uv run mdq-reader render samples/05-problems/bad-calc.mdq --open      # a Problems box with the location
uv run mdq-reader render samples/01-trip-budget/trip.mdq -o ~/Desktop/trip.html
```

`--root` is the folder the document may read from. By default it is the document's project folder: the
outermost folder above it with a `.mdq.yaml` (not above the git repository or your home folder), otherwise the
file's own folder. That is why the handbook, which reads `../data/team.yaml`, needs no `--root`.

## In the reader page

```
uv run mdq-reader serve samples/02-team-handbook/handbook/handbook.mdq
```

Check every document reachable from a project's index for problems and broken links:

```
uv run mdq-reader check samples/06-wiki                       # 0 problems
uv run mdq-reader check samples/05-problems/broken-links.md   # one warning per broken link
```

Open a whole project folder to get its files list; its index document opens first:

```
uv run mdq-reader serve samples/06-wiki --open
```

Rich content (R3): callouts, details, columns, maths and diagrams. Press **Plain** (or `P`) to switch to mdq's
plain-Markdown fallbacks and back:

```
uv run mdq-reader serve samples/07-rich --open
uv run mdq-reader serve samples/05-problems/hostile-rich.md --open   # nothing in it may run
uv run mdq-reader render samples/07-rich/index.mdq --open           # standalone page: no scripts, so maths and diagrams stay as source
```

Variables and calculations (R4): the **Data** panel (`D`) shows inputs, variables, calc results with their units
and the exchange rate a conversion used; **Calc** (`C`) shows the calc blocks in the document with their results:

```
uv run mdq-reader serve samples/08-calc/solar.mdq --open   # type a client and a discount, Apply; then change Valuation
uv run mdq-reader serve samples/01-trip-budget/trip.mdq --open
```

Exchange rates come from `samples/08-calc/.mdq-reader/rates.json` (add an observation and Reload to see the
default valuation move); nothing is fetched.

It prints an `open:` address with a one-time token: open it in your browser, or add `--open` and it opens
by itself. Edit the document and press
**Reload** (or `R`) to see the change. It also prints a ready-made `curl` command for the API. Add `-d '{"path": "handbook/glossary.md"}'`
to render another document under the root.

The reader has no snapshots until sources and policy arrive (R5), so 04-portfolio shows MDQ_SOURCE_UNRESOLVED for
its sourced `price` (its `quarter` input can be typed in the Data panel).
