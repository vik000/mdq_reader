# mdq_reader — Roadmap

Milestones are usable MVPs (full roadmap: the "mdq_reader — Roadmap" doc). Estimates in sessions (one feature cycle).

**Last update:** 2026-12-19. R20 Explorer and project files built on branch `r20` (R20.1-R20.8 done; epic PR to main awaits Victor's Mac run) (UI revamp R20-R25, moved ahead of every other feature by Victor on 2026-12-19; later epics renumbered R26-R38, see the Roadmap 2 doc). Before that: package follow-up R6.7-R6.10 merged (PRs 201-204), R19 done (PRs 199, 200).

## Milestones

| Milestone | Status | Needs from mdq |
|---|---|---|
| R1 Render one file | done | F02, F03, F23, F24, F25: all done in mdq 0b20746 |
| R2 Navigate a project | done | F03-F07: done in mdq 0b20746 |
| R3 Rich content | done | F09, F10: done in mdq 0b20746; export profile `rich` (mdq E5.5): mdq 9ae8575 |
| R4 Variables and calculations | done | F08, F11-F15: done in mdq 0b20746; calc provenance and `unit_catalogue()` (mdq E8.1e, PR 3): mdq 4e93132 |
| R5 Sources and policy | done | F16-F19: done in mdq 0b20746; `source_policy()` (mdq E8.1f, PR 4, merged): mdq master c1d908f |
| R6 Packages | done | F20, F21: done in mdq 0b20746 (E7.1-E7.3, PackageFS E8.1c); no change needed |
| R7 Tauri app | done | none (thin shell around the Python server; see DECISIONS.md R7 plan) |
| R8 Desktop polish (Roadmap 2) | done | none |
| R9 Activity bar and explorers | done | none |
| R10 Dark mode | done | none |
| R11 Workspace layout | done | none |
| R12 Versions | done | none |
| R13 Source editing | done (PR 120) | package writer: reader-side, checked by mdq (R13.7; Victor's choice) |
| R14 History inside packages | done (PR 135) | public `mdq.encrypt` / `mdq.decrypt` / `mdq.recipient_of` (mdq PR 5, E8.1g); mdq already opens packages with extra members |
| R15 Block editor | done (PR 146) | public `mdq.outline()` (mdq PR 6, E8.1h): mdq 34bda61 |
| R16 Layout blocks | done (PR 156) | none: the outline already lists containers with their nesting |
| R17 Maths, diagrams and references | done (PRs 171, 178, 179) | public `mdq.bibliography()` (mdq PR 7, E8.1i) for the citation picker |
| R18 Properties and sources | done (PR 185) | public front-matter editor `mdq.read_metadata` / `set_metadata` / `remove_metadata` / `rename_metadata` (mdq PR 8, E8.1j) |
| R19 Variables and calc | done (PRs 199, 200) | public `mdq.variable_uses()` (mdq PR 9, E8.1k): mdq 87581fc |
| R20 Explorer and project files (UI revamp) | review (branch `r20`, epic PR) | none: the reader's own file writer |

## R1 features

| Feature | Status | Commit | Sessions left |
|---|---|---|---|
| R1.0 Scaffold: uv project, mdq pinned as git dependency, docs | done | | 0 |
| R1.1 mdq adapter: `compile_file(root, path) -> Outcome(markdown, diagnostics)` | done | | 0 |
| Samples: 4 documents showcasing the library (`samples/`) | done | | 0 |
| R1.2 Render adapter: markdown-it-py (gfm-like + tasklists) + nh3; `mdq-reader render` command; problem samples | done | | 0 |
| R1.3 Locked-down FastAPI server: 127.0.0.1, token, Host and Origin checks, CSP; `mdq-reader serve` | done | | 0 |
| R1.4 Frontend: index.html, api.js, main.js, problems list, reload; document images via `/doc/` | done | | 0 |
| R1.5 Dev launcher: `mdq-reader serve FILE --open` starts the server and opens the page (dev-only, replaced by Tauri in R7) | done | | 0 |
| R1.6 Gate: Playwright tests in Chromium and WebKit (GFM, multi-file + image + TOC, problems, hostile HTML, reload, token) | done | | 0 |
| R2.7 Dev tool: a path that does not exist is a usage error; `serve FOLDER` tested from the repository root | done | | 0 |
| **Total** | | | **0** |

## R2 features

| Feature | Status | Commit | Sessions left |
|---|---|---|---|
| R2.1 Open a folder: `GET /api/tree`, files list in the page, index document opens first; `samples/06-wiki` | done | | 0 |
| R2.2 Links between documents open in the reader; external links in a new tab; images stay under the root | done | | 0 |
| R2.3 Anchors: heading ids use mdq's portable slugs; in-page links and an outline (TOC) panel | done | | 0 |
| R2.4 Source view; clicking a problem opens the file at its line | done | | 0 |
| R2.5 Broken-link check: missing documents, anchors and images become warnings; `mdq-reader check` | done | | 0 |
| R2.6 Gate: no broken links in the multi-file samples; cycles and missing targets show diagnostics; browser tests | done | | 0 |
| R2.7 Dev tool: a path that does not exist is a usage error; `serve FOLDER` tested from the repository root | done | | 0 |
| **Total** | | | **0** |

## R3 features

| Feature | Status | Commit | Sessions left |
|---|---|---|---|
| R3.1 Two renderers: rich and plain (mdq fallbacks); `mode` in the API, Plain button (P), `render --plain`; shared fixtures | done | | 0 |
| R3.2 Callouts and highlights | done | | 0 |
| R3.3 Details, columns, extension containers | done | | 0 |
| R3.4 Footnotes, citations, conditions and loops | done | | 0 |
| R3.5 Maths: KaTeX bundled, typeset in the browser, untrusted | done | | 0 |
| R3.6 Mermaid: bundled, diagrams shown as inert images | done | | 0 |
| R3.7 Gate: shared fixtures pass in both renderers; browser tests; `samples/07-rich` | done | | 0 |
| R3.8 Dev tool: Ctrl+C stops `serve` cleanly (fix after review) | done | | 0 |
| **Total** | | | **0** |

## R4 features

| Feature | Status | Commit | Sessions left |
|---|---|---|---|
| R4.1 Document data in the API: variables, inputs, calc results, exchange rates; numbers as text | done | | 0 |
| R4.2 Variables panel with inputs | done | | 0 |
| R4.3 Calc results with units and the catalogue version | done | | 0 |
| R4.4 Valuation-time picker | done | | 0 |
| R4.5 Calc source toggle | done | | 0 |
| R4.6 Gate: library vectors, no binary float, units with catalogue version; browser tests | done | | 0 |
| R4.7 mdq pinned to master `4e93132` (mdq PR 3 merged); vectors re-synced | done | | 0 |
| R4.8 A document waiting for inputs asks for them instead of showing an error (fix after review) | done | | 0 |
| R4.9 Mermaid diagrams draw without CSP refusals in WebKit, CSP unchanged (fix after review) | done | | 0 |
| R4.10 Ctrl+C pressed many times always exits `serve` cleanly (fix after review) | done | | 0 |
| **Total** | | | **0** |

## R5 features

| Feature | Status | Commit | Sessions left |
|---|---|---|---|
| R5.1 Policy settings: network off by default, trusted hosts, limits; Settings view | done | | 0 |
| R5.2 Snapshots in `.mdq-reader/snapshots/`; offline replay on open; Sources section | done | | 0 |
| R5.3 Per-document permission prompt: approve or revoke a document's hosts | done | | 0 |
| R5.4 Explicit refresh: pinned HTTPS transport, mdq resolver, snapshot written | done | | 0 |
| R5.5 Audit log of settings, approvals and fetches | done | | 0 |
| R5.6 Gate: default deny, no network call on open, offline replay reproduces a refreshed view; `samples/09-sources` | done | | 0 |
| **Total** | | | **0** |

## R6 features

| Feature | Status | Commit | Sessions left |
|---|---|---|---|
| R6.1 Packages in the host layer: which files are packages, `report.mdq/member.md` paths, open with mdq, compile entrypoint and members; hostile archives are diagnostics | done | | 0 |
| R6.2 Packages in the API and page: files list, links and images inside a package, source view, sources and refresh; `samples/10-packages` | done | | 0 |
| R6.3 Manifest view: the Package section (manifest, requests, members to open or show) | done | | 0 |
| R6.4 Encrypted packages: unlock prompt (passphrase or age identity), kept in memory only; wrong or missing key is a clean error | done | | 0 |
| R6.5 Gate: round-trip fixture, hostile archives, keys; no network; browser tests | done | | 0 |
| R6.6 Sample age identity: `samples/10-packages/keyed.mdq.age` + `sample-identity.txt` (after review) | done | | 0 |
| R6.7 Outline tab always clickable: a page with no headings says how to add some; a short outline opens only when picked (Victor, 2026-12-17) | done | | 0 |
| R6.8 Package files in the Explorer: a package expands to its files; a click opens a document member (editable, R13.7) or shows a text member | done | | 0 |
| R6.9 New file in a package: add a document or text member; the reader-side writer adds it, mdq checks the package before it is saved | done | | 0 |
| R6.10 A plain `.mdq` page becomes a package when a file is added (Data pane, Package section): manifest + the page as `document.md` + the new file; refused if the page reads files beside it | done | | 0 |
| **Total** | | | **0** |

## R7 features

| Feature | Status | Commit | Sessions left |
|---|---|---|---|
| R7.1 Sidecar: `python -m mdq_reader.sidecar PATH`, one-line handshake, stops when the app goes, `--self-test` | done | | 0 |
| R7.2 Python bundle: the sidecar as a self-contained folder (PyInstaller), self-tested | done | | 0 |
| R7.3 Tauri shell: start window, Open dialogs, one sidecar per window, stopped with the window or the app | done | | 0 |
| R7.4 Desktop behaviour: links (own server only; web and mail to the system), menus, window title, `.mdq` Open With | done | | 0 |
| R7.5 Gate: earlier browser gates re-run on the frozen backend; R5/R6 essentials through it; security review | done | | 0 |
| R7.6 Samples for testing the app by hand: `samples/11-package-shelf`, `12-package-problems`, `13-loose-documents` | done | | 0 |
| **Total** | | | **0** |

## R8 features (Roadmap 2)

| Feature | Status | Commit | Sessions left |
|---|---|---|---|
| R8.1 Settings location: the OS's app settings folder (`dev.mdq.reader`), `MDQ_READER_HOME` still wins, one-time copy from `~/.mdq-reader` | done | | 0 |
| R8.2 Recent files: `recent.json` (10, paths only), File > Open Recent with Clear Menu, list in the start window with Remove for missing paths | done | | 0 |
| R8.3 One app at a time: a second launch (Linux, Windows) opens its path in a new window of the running app and exits 0 | done | | 0 |
| R8.4 Reload: View > Reload (Cmd+R) reloads the front document window; the page keeps its token and its document (`/?doc=`) and re-reads the files | done | | 0 |
| R8.5 Reopen windows: `session.json` kept up to date; windows come back with size, position and document; missing paths skipped with a notice; encrypted packages locked; File > Reopen Windows at Launch | done | | 0 |
| R8.6 Gate: R8 on the frozen backend with no MDQ_READER_HOME (migration once, one process, windows and Recent survive a restart); security review | done | | 0 |
| **Total** | | | **0** |

## R9 features (Roadmap 2, added 2026-12-14)

| Feature | Status | Commit | Sessions left |
|---|---|---|---|
| R9.1 Activity bar: icon buttons (Explorer, Projects, Settings) switch the side pane; `b` hides it | done | | 0 |
| R9.2 Explorer: every file and folder at any depth (`/api/tree?all=true`), icons, folded folders remembered, current document revealed, Collapse folders | done | | 0 |
| R9.3 Projects view: project folders (from recent.json), the shown one first; in the app, click to show one (focus or new window) or Open folder…, through `/_desktop/` requests the shell takes | done | | 0 |
| R9.4 Drop on the start window: dropped files and folders open, one window each (at most 10); a highlight while dragging | done | | 0 |
| R9.5 Drop files or folders on the explorer to copy them into the project | done | | 0 |
| R9.6 Gate: full suite, security review, docs | done | | 0 |
| R9.7 Fixes from the Mac run: settings folder ignores XDG on macOS, desktop tests use the newest build | done | | 0 |
| R9.8 WebKit drop fix: dropped files read with getAsFile(), entries only for folders | done | | 0 |
| R9.9-R9.11 Mac fixes: tests use their own app folder; not-reopened message after the windows exist, and said once | done | | 0 |
| R9.13 Start window: a long Recent path no longer pushes the content off to the right | done | | 0 |
| **Total** | | | **0** |

## R10 features (Roadmap 2: Dark mode)

| Feature | Status | Commit | Sessions left |
|---|---|---|---|
| R10.1 Colour tokens: every page colour is a variable in `theme.css`, light set unchanged, dark set by `data-theme` | done | | 0 |
| R10.2 Appearance setting: Light, Dark or System in Settings (`appearance.json`); applied before the first paint; other windows follow on focus | done | | 0 |
| R10.3 Rich content in both themes: every sample text passes WCAG AA in light and dark; KaTeX takes the text colour; Mermaid redrawn in its dark theme on a switch; images untouched | done | | 0 |
| R10.4 Desktop follows: title bars, menus, dialogs and the start window use the Appearance (`appearance.json`, read by the shell) | done | | 0 |
| R10.5 Gate: full suite (1,214 passed on Linux, Chromium), contrast checks, security review, docs | done | | 0 |
| **Total** | | | **0** |

## R11 features (Roadmap 2: Workspace layout, added by Victor 2026-12-15)

| Feature | Status | Commit | Sessions left |
|---|---|---|---|
| R11.1 Right pane: Outline and Data tabs, shown or hidden as one (D) | done | | 0 |
| R11.2 Top bar: one view switcher (Rendered, Plain, Source), Calc switch, Reload and pane icons, no Settings button | done | | 0 |
| R11.3 Projects first: open, recent, new project; a click switches this window, Cmd+click or right-click opens a new one | done | | 0 |
| R11.4 Gate: full suite (1,228 passed on Linux, Chromium), docs, roadmap doc and tracker renumbered | done | | 0 |
| **Total** | | | **0** |

## R12 features (Roadmap 2: Versions)

| Feature | Status | Commit | Sessions left |
|---|---|---|---|
| R12.1 Version store: original copied once, every save a numbered version, temp + fsync + rename, packages whole | done | | 0 |
| R12.2 Save API: `PUT /api/file` with the loaded hash; 409 if the file changed on disk | done | | 0 |
| R12.3 Versions tab in the right pane: list, view a version read-only with a banner | done | | 0 |
| R12.4 Compare two versions: line diff of their text | done | | 0 |
| R12.5 Restore any version (the Original too) as a new version, after a confirmation | done | | 0 |
| R12.6 Gate: full suite (1,318 passed on Linux, Chromium), security review, docs | done | | 0 |
| R12.7 New app icon: Victor's L3 concept (Q and inkwell) for the desktop app | done | | 0 |
| R12.8 Versions as diffs: only the original, the latest and every 20th version kept whole | done | | 0 |
| R12.9 Cmd+N opens the start window (New Window); start window gains New project… | done | | 0 |
| R12.10 Distinct activity bar icons: Projects = stacked layers, Explorer = hierarchy | done | | 0 |
| R12.11 WebKit test fix: screenshots no longer trip the CSP (test only) | done | | 0 |
| R12.12 WebKit test fix, second try: refusals logged by the test's own screenshots are ignored (test only) | done | | 0 |
| **Total** | | | **0** |

## R13 features (Roadmap 2: Source editing)

| Feature | Status | Commit | Sessions left |
|---|---|---|---|
| R13.1 Edit mode: a source editor (CodeMirror 6, vendored) beside the preview; a 4th view in the switcher (E) | done | | 0 |
| R13.2 Live preview and problems: the unsaved text is compiled from memory as you type; problems underlined | done | | 0 |
| R13.3 Save (Cmd+S) as a new version with a note; unsaved marker; drafts kept and offered back | done | | 0 |
| R13.4 Watch files: live reload when a file changes on disk; with unsaved edits, keep mine or reload theirs | done | | 0 |
| R13.5 Other files: edit the document's imports and data files in the same editor | done | | 0 |
| R13.6 Files pane (page + icon): New file (Cmd+Option+N) and New project (Cmd+Shift+N) | done | | 0 |
| R13.7 Packages: edit a package member and save the package | done (plain packages; encrypted stay read-only) | | 0 |
| R13.8 Gate: full suite, security review, docs | done | | 0 |
| **Total** | | | **0** |

## R14 features (Roadmap 2: History inside packages)

| Feature | Status | Commit | Sessions left |
|---|---|---|---|
| R14.0 Plan, history format; mdq pinned to E8.1g (public encrypt) | done | | 0 |
| R14.1 History inside the package: every member save is recorded in `.mdq-reader/history/<member>.json` in the ZIP | done | | 0 |
| R14.2 Versions tab, compare and restore from the package's own history | done | | 0 |
| R14.3 Share without history: a clean copy beside the package | done | | 0 |
| R14.4 Save encrypted packages: encrypted again with the key you unlocked them with | done | | 0 |
| R14.5 Encrypt the history of a plain package (its own passphrase) | done | | 0 |
| R14.6 Gate: full suite, security review, docs | done | | 0 |
| R14.7 Fixes from the Mac run: a slow (encrypted) save is not "changed on disk"; stale app builds fail clearly | done | | 0 |
| R14.8 View modes: a centred segmented switch (Rendered, MD native, Source), an edit lock and a split view | done | | 0 |
| R14.9 Inserted files: the Data tab lists the files a document reads, to show or edit each | done | | 0 |
| R14.10 Split from Source: the switch names the main (left) pane; split adds the rendered page beside it | done | | 0 |
| R14.11 The split stays on across views; only its button turns it off | done | | 0 |
| R14.12 mdq re-pinned to master 88993f4 (PR 5 merged) | done | | 0 |
| R14.13 Rename the app to MDQ Studio (visible names only; ids and data folders kept) | done (PR 137) | | 0 |
| **Total** | | | **0** |

## R15 features (Roadmap 2: Block editor)

| Feature | Status | Commit | Sessions left |
|---|---|---|---|
| R15.0 Plan; mdq pinned to E8.1h (public `mdq.outline`) | done | | 0 |
| R15.1 Block surface: Rendered and MD native, unlocked, show the file block by block, each tagged with its block | done | | 0 |
| R15.2 Block edits and undo: every change goes through the source editor (Cmd+Z, drafts, Cmd+S, versions) | done | | 0 |
| R15.3 Text in place: paragraphs, headings, list items and quotes; toolbar, Cmd+B/I/K, Markdown shortcuts | done | | 0 |
| R15.4 Insert: `+` in the gutter and `/` on an empty line | done | | 0 |
| R15.5 Handle and lists: drag, block menu, Alt+Shift+Up/Down, Tab nesting, checkboxes | done | | 0 |
| R15.6 Tables: rows, columns, align, header, sort | done | | 0 |
| R15.7 Links and images: `[[` and Cmd+K link menu; drop or paste images | done | | 0 |
| R15.8 Gate | done | | 0 |
| **Total** | | | **0** |

## R16 features (Roadmap 2: Layout blocks)

| Feature | Status | Commit | Sessions left |
|---|---|---|---|
| R16.0 Plan | done | | 0 |
| R16.1 Callouts: a whole callout is one block; its bar picks the type, or turns it into a quote or a toggle | done | | 0 |
| R16.2 Highlight: `==` in the text box's toolbar and Cmd+Shift+H, on and off; refused across a link or code span | done | | 0 |
| R16.3 Toggles: `/toggle`; the title is typed in place on the frame; open or closed is never written | done | | 0 |
| R16.4 Columns: `/columns` with 2 to 4; the columns bar adds, removes, swaps and unwraps; blocks drag between columns | done | | 0 |
| R16.5 Section and page layout: a heading's section bar (columns, move, toggle, copy link); the page bar's 1, 2 or 3 columns | done | | 0 |
| R16.6 Gate | done | | 0 |
| R16.7 Finding the layout tools: the block menu has the section and column tools; Cmd+Shift+H explained on a block | done | | 0 |
| R16.8 A cut-off answer (WebKit reload) is an error, never null | done | | 0 |
| R16.9 Every column takes text: "+ Add here" inside each column and box; a column's + adds at its top | done | | 4 |
| R16.10 A double-clicked word is selected for ==; a new toggle or columns is drawn at once, cursor inside | done | | 4 |
| R16.11 Spaces at the ends of a selection stay outside ==, **, * and ` | done | | 2 |
| R16.12 Cmd+Z in a block's text box undoes ==, bold and the other tools at once | done | | 2 |

## R17 features (Roadmap 2: Maths, diagrams and references)

| Feature | Status | Commit | Sessions left |
|---|---|---|---|
| R17.0 Plan; mdq pinned to E8.1i (public `mdq.bibliography`) | done | | 0 |
| R17.1 Side editor: code, maths and diagram blocks are edited in a panel with a live preview; Done writes one change, Esc none | done | | 0 |
| R17.2 Maths: `/maths` and `$$` open the side editor (templates, KaTeX preview, the error kept as text); `$` in the toolbar for inline maths | done | | 0 |
| R17.3 Diagrams: `/diagram` from a template (flowchart, sequence, state); preview drawn as an image, errors shown | done | | 0 |
| R17.4 Footnotes: the toolbar inserts `[^n]` and its note in one change; a click on the number shows the note; a number deleted offers to delete its note | done | | 0 |
| R17.5 Citations: `[@` or `/cite` opens a picker over the bibliography (author, title, year) with a locator; unknown keys are marked | done | | 0 |
| R17.6 Embeds and table of contents: `/embed` picks a document and heading; the embed is a card (Open, Change heading, Unembed); `/toc` | done | | 0 |
| R17.7 Gate: previews never load from the network or run scripts; full suite, WebKit | done | | 0 |
| R17.8 Victor's Mac run: four browser tests wait for the new text box; R15.8's caret set directly | done | | 0 |
| R17.9 R16.12's undo test undoes each tool on its own (Mac WebKit under Playwright groups them) | done | | 0 |
| R17.10 Locking with unsaved edits: the "Unsaved edits kept" note stays after the file's render | done | | 0 |
| R17.11 The split's right side is always the Rendered page (MD native or Source on the left) | done | | 0 |
| R17.12 Delete buttons: side editor (Delete block), embed and table of contents cards, footnote note (Delete footnote) | done | | 0 |
| R17.13 An embed's card shows the embedded file's unsaved edits, as the preview does | done | | 0 |

## R18 features (Roadmap 2: Properties and sources)

| Feature | Status | Commit | Sessions left |
|---|---|---|---|
| R18.1 Metadata API: `/api/metadata` reads, sets, removes and renames one front-matter key through mdq (unsaved text in, new text out); `/api/sources/use` and `/api/sources/test` | done | | 0 |
| R18.2 Properties tab (I): title, author, date, language, bibliography as fields, other keys read-only, "Edit as YAML…" in the side editor; each change is one undo step | done | | 0 |
| R18.3 Sources: list, add, edit and remove sourced variables (Remove asks when the document uses the variable) | done | | 0 |
| R18.4 Test a source: fetch it now to see the value; needs the host allowed, never recorded, audited | done | | 0 |
| R18.5 Gate: set-then-remove and rename-and-back leave every sample byte for byte; quick changes never race; full suite, WebKit | done | | 0 |
| R18.6 Victor's test: a new document's metadata is reachable (the pane button opens Properties when the document has no other tab) | done | | 0 |
| R18.7 Victor's test: hover feedback on files, folders, the activity bar and menu items (stronger hover colour, both themes) | done | | 0 |
| R18.8 Victor's Mac run: the gate's offline test uses a copy of the sources sample without recorded values | done | | 0 |
| R18.9 Victor's test: Add property (any key), remove other keys, a Variables section with Add variable and Remove | done | | 0 |
| R18.10 mdq pinned to the merge of PR 8 (dc57cd5); library vectors synced | done | | 0 |

## R19 features (Roadmap 2: Variables and calc)

| Feature | Status | Commit | Sessions left |
|---|---|---|---|
| R19.1 Variables panel: every variable of the front matter with what mdq makes of it; values, types and units changed in place (one undo step each); decimals written as YAML numbers; variables of other metadata files listed read-only; unit fields offer mdq's catalogue (`GET /api/units`) | done | | 0 |
| R19.3 Rename: the uses mdq lists (mdq PR 9, E8.1k `variable_uses`; reader pinned to its head 2006cca) are shown first; Rename everywhere is one undo step, or the declaration only; taken names refused; Remove says on which lines a variable is used | done | | 0 |
| R19.2 Insert picker: "{{" in a block's text box lists variables, properties and calc results with their values; a pick writes `{{name}}`; "New variable x…" opens Add variable | done | | 0 |
| R19.4 Calc editor: a calc block opens in the side editor as a Calculation; each line shows mdq's result (or its error) while typing; Done writes one change | done | | 0 |
| R19.5 Units: in the calc editor, a unit being typed (after a number or `to`) brings suggestions from mdq's catalogue; Tab or Enter takes one; the Variables panel's unit fields offer the same list | done | | 0 |
| R19.6 Calc toolbar: Add line, Show in page (the calc switch, writes nothing), and Uses: the document variables a block reads (from mdq), each shown in Properties with a click | done | | 0 |
| R19.7 Gate: on every sample, the calc results shown equal `mdq.evaluate`; the uses listed are mdq's; renaming each declared variable everywhere compiles the same and renaming back is byte exact; the API writes nothing | done | | 0 |
| R19.8 Variable values typed as whole numbers go to the server as decimal text too (no JS number holds a value; R4.6 rule) | done | | 0 |
| R19.9 mdq pinned to the merge of PR 9 (87581fc); library vectors synced | done | | 0 |

## R20 features (Roadmap 2: Explorer and project files, UI revamp, 2026-12-19)

Design: the UX wireframe canvas (boards 1, 9, 10, 12). Takes in the old Project files epic (word search moves to R29).

| Feature | Status | Commit | Sessions left |
|---|---|---|---|
| R20.1 Activity bar with the board-10 icons: Projects (layers), Files (the Explorer, a folder), Settings (gear); the old Files view is "New" until R20.4 replaces it | done | | 0 |
| R20.2 Project switcher: the project's name heads the Files pane; its menu lists recent projects, New project and Open folder; Cmd+click opens a new window | done | | 0 |
| R20.3 One tree: every file in the project; images and data files open in the page; other files open in their own app | done | | 0 |
| R20.4 One + menu (New page, New folder, New package, Import files) and drop anywhere; replaces the New view | done | | 0 |
| R20.5 Rename and Duplicate in the tree (versions follow a renamed file) | done | | 0 |
| R20.6 Move by dragging into folders, with a warning listing the documents whose links would break | done | | 0 |
| R20.7 Delete to the system Trash; Reveal in Finder | done | | 0 |
| R20.8 Gate: nothing written or deleted outside the root, nothing overwritten, every write versioned | done | | 0 |
