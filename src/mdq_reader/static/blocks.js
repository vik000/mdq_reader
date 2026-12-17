// R15.1 The block surface: an unlocked Rendered or MD native view shows the file being edited as blocks (like a live
// preview), built from mdq's outline of the editor's text. Each block is rendered on its own by the server (and
// sanitised there); nothing is compiled, so variables show as written. The editor (CodeMirror) stays the one text
// model: the surface is redrawn from its text after every change, and block edits (R15.2+) are changes to it.
// R15.2: a block is selected by a click (or Up/Down); Delete removes it, Cmd+D duplicates it. Each is one editor
// change, so Cmd+Z undoes it (with typing in Source, in the same history), and drafts, Cmd+S and versions follow.
// R15.3: Enter, a double click or a click on the selected block types in it: the block shows its own Markdown in a
// text box (like Obsidian's live preview), with a toolbar and Cmd+B/I/E/K; Enter continues a list or a quote. Each
// keystroke goes to the editor; Esc, Cmd+Enter or a click elsewhere shows the block rendered again.
// R15.4: insert a block with the + beside each block (or at the end), or by typing / in an empty one: a menu of
// Markdown and MDQ blocks. The new block is a text box with the block's Markdown ready to type in; nothing is
// added to the file until it has text.
// R15.5: a handle beside each block: drag it to move the block, click it for the block menu (move, duplicate,
// delete, turn into). Alt+Shift+Up/Down move the selected block; Tab and Shift+Tab nest a list item (also while
// typing in it); a checklist's boxes are ticked on the blocks.
// R15.6: a selected table has a table bar (rows, columns, alignment, header, sort); a click picks a cell, a double
// click (or Enter on a picked cell) types in it, Tab goes on to the next cell.
// R15.7: "[[" in a text box, or Cmd+K, opens the link menu (the project's documents; a web address); an image dropped
// or pasted is copied next to the document (never over a file) and linked. Cmd+click follows a link.
// R16 Layout blocks (static/layout.js has the text changes): R16.1 a callout is one block, with a bar that picks its
// type or turns it into a quote or a toggle. R16.2 Highlight (==) in the text box's toolbar and Cmd+Shift+H.
// R16.3: a toggle (`:::details`) has its title typed in place on its frame, a button that opens or closes it (view
// state only, never written) and a bar (callout, remove). Blocks inserted in a container get longer fences.
// R16.4: /columns inserts 2 to 4 columns; the columns bar adds a column or goes back to one column, each column's bar
// adds a column beside it, moves it left or right or removes it. Blocks drag between columns (into an empty one too).
// R16.5: hovering a heading shows its section (it and the blocks up to the next heading of its level or higher); the
// heading's bar splits the section into columns or back, moves it up or down, collapses it into a toggle or copies a
// link to it. The page bar (top of the surface) lays the whole body out in 1, 2 or 3 columns.
// R17.1: code, maths and diagram blocks open in the side editor (static/side.js) instead of a text box: source and a
// live preview; Done writes the block as one change, Esc writes nothing. A new one from the menu is added on Done.
// R17.2: maths templates in the side editor; "$$" typed alone in a text box makes a display formula; "$x$" in the
// toolbar wraps the selection as inline maths.
// R17.3: /diagram offers flowchart, sequence and state templates; the side editor's buttons start again from one.
// R17.4: Add a footnote (¹) in the text box's toolbar puts [^n] at the cursor and its note at the end of the document, as
// one change. A footnote number on the surface opens its note in a popover (edit it there); a number deleted while
// its note stays offers to delete the note.
// R17.5: "[@" in a text box, or /cite, opens the citation picker over the document's bibliography (searched by
// author, title, year or key) with a locator field; a citation on the surface shows its entry, or that its key is
// not in the bibliography.
// R17.6: /embed (or "![[" typed) picks a document, then a heading, and writes ![[doc#Heading]]; an embed is a
// read-only card (Open, Change heading, Unembed: the exact text copied in). /toc writes [[toc]], a card listing the
// document's headings.
import { bibliography, blocks, copyFile, embedded, tree, units as unitCatalogue, variableUses } from "./api.js";
import {
  CALLOUT_TYPES, addColumn, arrange, calloutToQuote, calloutToToggle, colonsOf, columnsText, deepen, lengthen,
  removeColumn, sectionToToggle, setCalloutType, setTitle, swapColumn, toggleHighlight, toggleToCallout, typeLabel,
  unitsOf, unwrap, unwrapColumns,
} from "./layout.js";
import { enhance, typesetMaths } from "./rich.js";
import { initSide, sideKind, sideLines } from "./side.js";
import { TABLE_OPS, cellInput, cellText, formatTable, parseTable } from "./tables.js";

/** The files the surface can show: documents (Markdown). Data files are edited in Source. */
export function hasBlocks(path) {
  return /\.(md|mdq|markdown)$/i.test(path || "");
}

// R15.3: a line that starts a list item or a quote: indent, marker (a number for an ordered item), checkbox
const CONTINUED = /^(\s*)(?:([-*+])|(\d{1,9})([.)])|(>))(\s+)(\[[ xX]\]\s+)?/;

const TOOLS = [
  { label: "B", name: "Bold (Cmd+B)", run: (t) => wrap(t, "**") },
  { label: "I", name: "Italic (Cmd+I)", run: (t) => wrap(t, "*") },
  { label: "</>", name: "Code (Cmd+E)", run: (t) => wrap(t, "`") },
  { label: "==", name: "Highlight (Cmd+Shift+H)", run: (t) => highlight(t) }, // R16.2
  { label: "$x$", name: "Inline maths ($...$)", run: (t) => inlineMaths(t) }, // R17.2
  { label: "Link", name: "Link (Cmd+K)", run: null }, // R15.7: the link menu
  { label: "¹", name: "Add a footnote", run: null, special: "footnote" }, // R17.4
  { label: "H1", name: "Heading 1", run: (t) => heading(t, 1) },
  { label: "H2", name: "Heading 2", run: (t) => heading(t, 2) },
  { label: "H3", name: "Heading 3", run: (t) => heading(t, 3) },
  { label: "•", name: "Bulleted list", run: (t) => prefix(t, "- ") },
  { label: "1.", name: "Numbered list", run: (t) => prefix(t, "1. ") },
  { label: "☐", name: "Checklist", run: (t) => prefix(t, "- [ ] ") },
  { label: "❝", name: "Quote", run: (t) => prefix(t, "> ") },
];

/** R16.12: `t.setRangeText(text, from, to, mode)` as a typed change, so the text box's own Cmd+Z undoes it (a
 *  setRangeText is not in a text box's undo history: Cmd+Z after == or Cmd+B did nothing). Falls back to setRangeText
 *  where the browser cannot type it (the text box is not focused). */
function rangeText(t, text, from = t.selectionStart, to = t.selectionEnd, mode = "preserve") {
  const before = t.value;
  const [a, b] = [t.selectionStart, t.selectionEnd];
  let typed = false;
  if (t.getRootNode().activeElement === t) {
    t.setSelectionRange(from, to);
    typed = document.execCommand(text === "" ? "delete" : "insertText", false, text)
      && t.value === before.slice(0, from) + text + before.slice(to);
    if (!typed && t.value !== before) { // a half-typed change is never left behind
      t.value = before;
    }
  }
  if (!typed) {
    t.setSelectionRange(a, b);
    t.setRangeText(text, from, to, mode);
    return;
  }
  if (mode === "select") t.setSelectionRange(from, from + text.length);
  else if (mode === "start") t.setSelectionRange(from, from);
  else if (mode === "end") t.setSelectionRange(from + text.length, from + text.length);
  else { // preserve: as setRangeText moves a selection around the changed text
    const shift = (x) => (x <= from ? x : x >= to ? x + text.length - (to - from) : from);
    t.setSelectionRange(shift(a), shift(b));
  }
}

// Cmd (Ctrl) + key in the text box
const SHORTCUTS = { b: (t) => wrap(t, "**"), i: (t) => wrap(t, "*"), e: (t) => wrap(t, "`") };

/** R17.2: the selection as inline maths (`$...$`), or `$x$` with the x selected when nothing is. */
function inlineMaths(t) {
  if (t.selectionStart !== t.selectionEnd) {
    wrap(t, "$");
    return;
  }
  const at = t.selectionStart;
  rangeText(t, "$x$", at, at, "end");
  t.setSelectionRange(at + 1, at + 2);
}

/** Put `mark` around the selection (or take it away if it is there already). */
function wrap(t, mark) {
  const v = t.value;
  let a = t.selectionStart;
  let b = t.selectionEnd;
  while (a < b && /\s/.test(v[a])) a++; // R16.11: as for ==, the marks touch the text (not the spaces around it)
  while (b > a && /\s/.test(v[b - 1])) b--;
  const n = mark.length;
  if (a >= n && v.slice(a - n, a) === mark && v.slice(b, b + n) === mark) {
    rangeText(t, v.slice(a, b), a - n, b + n, "select");
    return;
  }
  rangeText(t, `${mark}${v.slice(a, b)}${mark}`, a, b, "end");
  t.setSelectionRange(a + n, b + n);
}

const WORD = /[\p{L}\p{N}_]/u;

/** R16.10: the word around offset `at` of `text`, as [start, end] (equal when there is none). */
function wordAt(text, at) {
  let a = at;
  let b = at;
  while (a > 0 && WORD.test(text[a - 1])) a--;
  while (b < text.length && WORD.test(text[b])) b++;
  return [a, b];
}

/** R16.10: the words selected in block `el` as shown (a double click selects a word), as the words and how many times
 *  they come before the selection in the block's text, or null. */
function shownSelection(el) {
  const sel = window.getSelection();
  if (!sel || sel.rangeCount === 0 || sel.isCollapsed) return null;
  const range = sel.getRangeAt(0);
  if (!el.contains(range.startContainer) || !el.contains(range.endContainer)) return null;
  const words = sel.toString().trim();
  if (!words || words.includes("\n")) return null;
  const before = document.createRange();
  before.setStart(el, 0);
  before.setEnd(range.startContainer, range.startOffset);
  return { words, n: before.toString().split(words).length - 1 };
}

/** The `n`th (from 0) place of `words` in `text`, or -1. */
function placeOf(text, words, n) {
  let at = -1;
  for (let i = 0; i <= n; i++) {
    at = text.indexOf(words, at + 1);
    if (at < 0) return -1;
  }
  return at;
}

/** R16.2: highlight the selection, or take its highlight away. Answers the reason when it cannot be done. */
function highlight(t) {
  if (t.selectionStart === t.selectionEnd) { // R16.10: no selection: the word at the caret (or "==|==" between words)
    const [a, b] = wordAt(t.value, t.selectionStart);
    if (a === b) {
      rangeText(t, "====", a, a, "end");
      t.setSelectionRange(a + 2, a + 2);
      return null;
    }
    t.setSelectionRange(a, b);
  }
  const done = toggleHighlight(t.value, t.selectionStart, t.selectionEnd);
  if (done.error) return done.error;
  const v = t.value; // only the part that changed is typed (one small undo step)
  let p = 0;
  while (p < v.length && p < done.text.length && v[p] === done.text[p]) p++;
  let q = 0;
  while (q < v.length - p && q < done.text.length - p && v[v.length - 1 - q] === done.text[done.text.length - 1 - q]) q++;
  rangeText(t, done.text.slice(p, done.text.length - q), p, v.length - q, "end");
  t.setSelectionRange(done.a, done.b);
  return null;
}

/** `[selection](url)`, with "url" selected to be typed over. */
function link(t) {
  const a = t.selectionStart;
  const b = t.selectionEnd;
  const text = t.value.slice(a, b) || "link";
  rangeText(t, `[${text}](url)`, a, b, "end");
  const at = a + text.length + 3;
  t.setSelectionRange(at, at + 3);
}

/** The lines the selection touches: [start offset, end offset]. */
function selectedLines(t) {
  const v = t.value;
  const from = v.lastIndexOf("\n", t.selectionStart - 1) + 1;
  let to = v.indexOf("\n", t.selectionEnd);
  if (to < 0) to = v.length;
  return [from, to];
}

function heading(t, level) {
  const [from, to] = selectedLines(t);
  const mark = `${"#".repeat(level)} `;
  const lines = t.value.slice(from, to).split("\n").map((line) => {
    const bare = line.replace(/^#{1,6}\s+/, "");
    return line.startsWith(mark) ? bare : mark + bare;
  });
  rangeText(t, lines.join("\n"), from, to, "end");
}

function prefix(t, mark) {
  const [from, to] = selectedLines(t);
  const lines = t.value.slice(from, to).split("\n");
  const all = lines.every((line) => line.startsWith(mark));
  rangeText(t, lines.map((line, i) => {
    if (all) return line.slice(mark.length);
    const bare = line.replace(CONTINUED, "$1");
    return mark === "1. " ? `${i + 1}. ${bare}` : mark + bare;
  }).join("\n"), from, to, "end");
}

/** Enter in a list item or a quote: the next line starts the same way (a number one more, an empty checkbox). On
 *  an item with nothing after its marker, Enter ends the list instead. False: an ordinary Enter. */
function continueLine(t) {
  if (t.selectionStart !== t.selectionEnd) return false;
  const at = t.selectionStart;
  const v = t.value;
  const from = v.lastIndexOf("\n", at - 1) + 1;
  const line = v.slice(from, at);
  const m = CONTINUED.exec(line);
  if (!m) return false;
  if (line.length === m[0].length && v.slice(at, (v.indexOf("\n", at) + 1 || v.length + 1) - 1).trim() === "") {
    rangeText(t, m[1], from, at, "end"); // an empty item: the list ends here
    return true;
  }
  const marker = m[2] ?? (m[3] ? `${int(m[3]) + 1}${m[4]}` : m[5]);
  rangeText(t, `\n${m[1]}${marker}${m[6]}${m[7] ? "[ ] " : ""}`, at, at, "end");
  return true;
}

// R15.4: what can be inserted. `text` is the block's Markdown; "§" marks where the cursor goes (else at the end).
// R17.3: Mermaid templates (/diagram, and the side editor's buttons): small, valid, and plain (no click handlers,
// links or styling, which the reader's Mermaid set-up would refuse anyway)
export const DIAGRAMS = {
  flowchart: "flowchart LR\n  start([Start]) --> check{Ready?}\n  check -- yes --> done[Done]\n  check -- no --> fix[Fix it]\n  fix --> check",
  sequence: "sequenceDiagram\n  participant A as Alice\n  participant B as Bob\n  A->>B: Hello\n  B-->>A: Hi",
  state: "stateDiagram-v2\n  [*] --> Draft\n  Draft --> Review\n  Review --> Draft: changes\n  Review --> Done\n  Done --> [*]",
};

const INSERTS = [
  { label: "Text", keys: "text paragraph p", text: "" },
  { label: "Heading 1", keys: "h1 heading title", text: "# " },
  { label: "Heading 2", keys: "h2 heading", text: "## " },
  { label: "Heading 3", keys: "h3 heading", text: "### " },
  { label: "Bulleted list", keys: "ul list bullet", text: "- " },
  { label: "Numbered list", keys: "ol list number", text: "1. " },
  { label: "Checklist", keys: "todo task check list", text: "- [ ] " },
  { label: "Quote", keys: "quote blockquote", text: "> " },
  { label: "Callout", keys: "callout note tip warning", text: "> [!NOTE]\n> " },
  { label: "Code", keys: "code fence", text: "```\n§\n```" },
  { label: "Maths", keys: "maths math formula latex", text: "$$\n§\n$$" },
  { label: "Diagram: flowchart", keys: "diagram mermaid chart flowchart flow", text: "```mermaid\n§" + DIAGRAMS.flowchart + "\n```" }, // R17.3
  { label: "Diagram: sequence", keys: "diagram mermaid sequence", text: "```mermaid\n§" + DIAGRAMS.sequence + "\n```" },
  { label: "Diagram: state", keys: "diagram mermaid state", text: "```mermaid\n§" + DIAGRAMS.state + "\n```" },
  { label: "Calculation", keys: "calc calculation", text: "```calc\n§\n```" },
  { label: "Table", keys: "table grid", text: "| Column | Column |\n| --- | --- |\n| § |  |" },
  { label: "Toggle (details)", keys: "toggle details fold", text: ":::details {title=\"Details\"}\n§\n:::" },
  { label: "Columns (2)", keys: "columns layout two 2", text: columnsText(2) }, // R16.4
  { label: "Columns (3)", keys: "columns layout three 3", text: columnsText(3) },
  { label: "Columns (4)", keys: "columns layout four 4", text: columnsText(4) },
  { label: "Divider", keys: "divider hr rule line", text: "---" },
  { label: "Citation", keys: "cite citation reference bibliography source", text: "[@§]" }, // R17.5
  { label: "Embed", keys: "embed transclude include section", text: "![[§" }, // R17.6: then the document menu
  { label: "Contents (TOC)", keys: "toc contents index", text: "[[toc]]" }, // not "table": /tab picks Table
];

// R17.2: maths templates, put at the cursor of the side editor ("§": where the cursor goes)
export const MATHS_TEMPLATES = [
  { label: "a/b", title: "Fraction", text: "\\frac{§}{b}" },
  { label: "√", title: "Square root", text: "\\sqrt{§}" },
  { label: "xⁿ", title: "Power", text: "x^{§}" },
  { label: "Σ", title: "Sum", text: "\\sum_{i=1}^{n} §" },
  { label: "∫", title: "Integral", text: "\\int_{a}^{b} § \\,dx" },
  { label: "lim", title: "Limit", text: "\\lim_{x \\to \\infty} §" },
  { label: "( )", title: "Matrix", text: "\\begin{pmatrix} § & b \\\\ c & d \\end{pmatrix}" },
  { label: "{", title: "Cases", text: "\\begin{cases} § & x \\ge 0 \\\\ -x & x < 0 \\end{cases}" },
  { label: "≈", title: "Aligned equations", text: "\\begin{aligned} a &= § \\\\ b &= c \\end{aligned}" },
];

// --- R17.4 footnotes: ids, references and notes in a text --------------------------------------------------------

const NOTE_LINE = /^ {0,3}\[\^([^\]\s]{1,100})\]:/;
const REF = /\[\^([^\]\s]{1,100})\](?!:)/g;

/** The ids referenced as `[^id]` in `text` (not the definitions). */
export function footnoteRefs(text) {
  return new Set([...text.matchAll(REF)].map((m) => m[1]));
}

/** The ids with a note (`[^id]: ...` at the start of a line) in `text`. */
export function footnoteNotes(text) {
  return new Set(text.split("\n").map((l) => NOTE_LINE.exec(l)?.[1]).filter(Boolean));
}

/** The next free numeric footnote id: one more than the largest number used as an id (1 when there is none). */
export function nextFootnote(text) {
  let top = 0;
  for (const m of text.matchAll(/\[\^(\d{1,9})\]/g)) top = Math.max(top, parseInt(m[1], 10));
  return String(top + 1);
}

/** The lines (0-based, inclusive) of note `id` in `lines`: its `[^id]:` line and the lines that continue it (up to a
 *  blank line or the next note), or null. */
export function noteRange(lines, id) {
  const start = lines.findIndex((l) => NOTE_LINE.exec(l)?.[1] === id);
  if (start < 0) return null;
  let end = start;
  while (end + 1 < lines.length && lines[end + 1].trim() !== "" && !NOTE_LINE.test(lines[end + 1])) end += 1;
  return { start, end };
}

/** A note's lines for its Markdown `text` (continuation lines indented four spaces, as notes are written). */
export function noteLines(id, text) {
  const parts = text.replace(/\r\n?/g, "\n").replace(/\n+$/, "").split("\n");
  if (parts.some((l) => l.trim() === "")) return { error: "A blank line would end the note: remove it" };
  return { lines: [`[^${id}]: ${parts[0]}`.trimEnd(), ...parts.slice(1).map((l) => `    ${l}`)] };
}

// --- R17.5 citations --------------------------------------------------------------------------------------------

const CITE = /\[@([^\]\s,;]{1,200})(?:\s*,\s*([^\]\n]{0,200}))?\]/g;

/** The entries matching `query` (every word in the key, label, authors, title or year), at most 50. */
export function citeMatches(entries, query) {
  const words = query.toLowerCase().split(/\s+/).filter(Boolean);
  const hay = (e) => [e.key, e.label, e.year || "", e.title || "", e.container || "",
    ...e.authors.map(([f, g]) => `${f} ${g}`)].join(" ").toLowerCase();
  return entries.filter((e) => words.every((w) => hay(e).includes(w))).slice(0, 50);
}

/** `[@key]`, or `[@key, locator]` (a locator loses brackets and line breaks, which would end the citation). */
export function citation(key, locator = "") {
  const loc = locator.replace(/[\[\]\r\n]/g, " ").replace(/\s+/g, " ").trim();
  return loc ? `[@${key}, ${loc}]` : `[@${key}]`;
}

/** How an entry is listed: "Knuth 1984 · Literate Programming". */
export function citeLabel(e) {
  return `${e.label || e.key} ${e.year || "n.d."}${e.title ? ` · ${e.title}` : ""}`;
}

// --- R17.6 embeds ------------------------------------------------------------------------------------------------

/** The root-relative path of `target` (as written in document `from`: relative to its folder), or null when it
 *  leaves the project. */
export function resolvePath(from, target) {
  const parts = folderOf(from) ? folderOf(from).split("/") : [];
  for (const part of target.split("/")) {
    if (part === "" || part === ".") continue;
    if (part === "..") {
      if (!parts.length) return null;
      parts.pop();
    } else {
      parts.push(part);
    }
  }
  return parts.join("/") || null;
}

/** `doc.md#Heading` as written in an embed: {file, heading (null: the whole document)}. */
export function embedTarget(target) {
  const at = target.indexOf("#");
  const file = (at < 0 ? target : target.slice(0, at)).split("|")[0].trim();
  const heading = at < 0 ? null : target.slice(at + 1).split("|")[0].trim() || null;
  return { file, heading };
}

function matching(query) {
  const q = query.trim().toLowerCase();
  return INSERTS.filter((item) => !q || item.label.toLowerCase().includes(q) || item.keys.split(" ").some((k) => k.startsWith(q)));
}

/** R15.5: the column a list item's text starts at (where an item nested under it starts), or null. */
function contentColumn(line) {
  const m = CONTINUED.exec(line);
  if (!m || m[5]) return null; // not a list item (a quote)
  return m[1].length + (m[2] ? 1 : m[3].length + 1) + m[6].length;
}

function indentOf(line) {
  return /^ */.exec(line)[0].length;
}

/** R15.5: the indent a list item `line` gets when nested (dir 1) or taken out (dir -1), from the lines above it
 *  (nearest first). null: it cannot move that way. */
function nestedIndent(line, above, dir) {
  if (contentColumn(line) === null) return null;
  const now = indentOf(line);
  if (dir > 0) {
    const under = above.find((l) => !blank(l));
    const col = under === undefined ? null : contentColumn(under);
    return col !== null && col > now ? col : null;
  }
  if (now === 0) return null;
  for (const l of above) {
    if (blank(l) || contentColumn(l) === null) break;
    if (indentOf(l) < now) return indentOf(l);
  }
  return 0;
}

/** R15.5: `lines` with block `s`..`e` (1-based, inclusive) moved before line `at` (of the old numbering; lines + 1:
 *  the end). A block in a run of lines (a list item) moves without blank lines around it into another run; other
 *  blocks keep one blank line from their neighbours. Returns {lines, start} or null when nothing moves. */
export function moveLines(lines, s, e, at) {
  if (at >= s && at <= e + 1) return null;
  const block = lines.slice(s - 1, e);
  // R16.4: a fence beside the block is not a neighbour (a block first or last in a column is not in a run)
  const solid = (line) => !blank(line) && !fence(line);
  const tight = (s > 1 && solid(lines[s - 2])) || (e < lines.length && solid(lines[e]));
  let rs = s;
  let re = e;
  if (!tight && re < lines.length && blank(lines[re])) re += 1;
  else if (!tight && rs > 1 && blank(lines[rs - 2])) rs -= 1;
  const rest = [...lines.slice(0, rs - 1), ...lines.slice(re)];
  const pos = at > re ? at - (re - rs + 1) : Math.min(at, rs);
  const before = rest.slice(0, pos - 1);
  const after = rest.slice(pos - 1);
  const prev = before.length ? before[before.length - 1] : null;
  const next = after.length ? after[0] : null;
  const joins = tight && ((prev !== null && solid(prev)) || (next !== null && solid(next)));
  // R16.4: no blank line is needed beside a container's fence
  const lead = !joins && prev !== null && !blank(prev) && !fence(prev) ? [""] : [];
  const tail = !joins && next !== null && !blank(next) && !fence(next) ? [""] : [];
  return { lines: [...before, ...lead, ...block, ...tail, ...after], start: before.length + lead.length + 1 };
}

// R15.5 "Turn into": the block's text as another kind (through a detached text box, as the toolbar does)
const TURN_INTO = [
  { label: "Text", run: (t) => rangeText(t, t.value.split("\n").map((l) => l.replace(/^#{1,6}\s+/, "")
    .replace(CONTINUED, "$1")).join("\n"), 0, t.value.length, "end") },
  { label: "Heading 1", run: (t) => heading(t, 1) },
  { label: "Heading 2", run: (t) => heading(t, 2) },
  { label: "Heading 3", run: (t) => heading(t, 3) },
  { label: "Bulleted list", run: (t) => prefix(t, "- ") },
  { label: "Numbered list", run: (t) => prefix(t, "1. ") },
  { label: "Checklist", run: (t) => prefix(t, "- [ ] ") },
  { label: "Quote", run: (t) => prefix(t, "> ") },
];

// R15.7 paths, as written in links: relative to the document's folder
function folderOf(path) {
  return path.includes("/") ? path.slice(0, path.lastIndexOf("/")) : "";
}

/** `to` (root-relative) as written in a link from document `from` ("../notes/a.md"). */
export function relativePath(from, to) {
  const base = folderOf(from).split("/").filter(Boolean);
  const target = to.split("/");
  let same = 0;
  while (same < base.length && same < target.length - 1 && base[same] === target[same]) same++;
  return [...base.slice(same).map(() => ".."), ...target.slice(same)].join("/");
}

/** A link destination: in <...> when it has spaces or brackets (Markdown would end it there). */
function destination(path) {
  return /[\s()<>]/.test(path) ? `<${path.replace(/[<>]/g, "")}>` : path;
}

const IMAGE_TYPES = { "image/png": ".png", "image/jpeg": ".jpg", "image/gif": ".gif", "image/webp": ".webp",
  "image/avif": ".avif", "image/svg+xml": ".svg" };

/** The image files among dropped or pasted files, each with a name the reader serves (/doc/ by extension). */
function imageFiles(list) {
  return [...(list || [])].filter((f) => f.type in IMAGE_TYPES).map((f) => {
    const ext = IMAGE_TYPES[f.type];
    const name = /\.[a-z0-9]{2,5}$/i.test(f.name || "") ? f.name : `${f.name || "Pasted image"}${ext}`;
    return { file: f, name: name.replace(/[/\\]/g, "-") };
  });
}

/** A whole number from its digits (line numbers, list numbers): never a float (test_r4_6). */
function int(text) {
  return parseInt(text, 10);
}

/** R16.3: is `text` a container's fence line (three or more colons at column zero)? */
function fence(text) {
  return /^:{3,}/.test(text);
}

/** R15.2: is `text` a blank line? */
function blank(text) {
  return text.trim() === "";
}

/**
 * The surface in `host` (an element; its children are replaced). `show(path, text, mode)` resolves to null when the
 * blocks are shown, or to the reason they are not (the page then shows the editor instead).
 * R15.2: `editor` is the source editor (static/editor.js) the edits go to; `onChanged()` runs after each block edit,
 * `onNote(text)` says why an edit was not made.
 */
/** R19.2: what the {{ picker offers for `query` (what follows "{{"): the document's variables, its properties
 *  (`document.x`) and calc results (`calc.x`), each with its value as mdq computed it (`data`: the last render's
 *  data, or null), filtered by `query`; then "New variable" when `query` is a new plain name. Lists and mappings
 *  are left out: they cannot be put in text. */
export function variableItems(data, query) {
  const q = query.trim().toLowerCase();
  const scalar = (r) => !["list", "map"].includes(r.kind) && !r.name.includes("["); // {{rooms[0]}} is not MDQ
  const out = [];
  for (const r of data?.variables || []) if (scalar(r)) out.push({ name: r.name, value: r.text });
  for (const r of data?.document || []) if (scalar(r)) out.push({ name: `document.${r.name}`, value: r.text });
  for (const b of data?.calc || []) {
    for (const r of b.results || []) out.push({ name: `calc.${r.name}`, value: r.display });
  }
  const seen = new Set();
  const items = out.filter((i) => !seen.has(i.name) && seen.add(i.name) && i.name.toLowerCase().includes(q))
    .slice(0, 50).map((i) => ({ label: `${i.name} · ${i.value === "" ? "(empty)" : i.value}`, name: i.name }));
  const plain = query.trim();
  if (/^[A-Za-z_][A-Za-z0-9_]*$/.test(plain) && !seen.has(plain) && plain !== "document" && plain !== "calc") {
    items.push({ label: `New variable ${plain}…`, name: plain, create: true });
  }
  return items;
}

export function initBlocks(host, { editor = null, onChanged = () => {}, onNote = () => {}, onFollow = () => {},
  draftOf = () => null, // R17.13: draftOf(path): the page's unsaved text of that file, or null
  values = () => null, // R19.2: the last render's data (variables, properties, calc results) for the {{ picker
  onNewVariable = () => {}, // R19.2: open "Add variable" for this name
  calcPreview = null, // R19.4: calcPreview(path, text) renders the document with this file's text
  calcShown = () => false, onToggleCalc = null, // R19.6: the page's "show calc" switch (writes nothing)
  onShowVariable = () => {} } = {}) { // R19.6: show a variable in the Variables panel
  let request = 0;
  let selectedLine = null; // the first line of the selected block (kept across redraws)
  let active = null; // R15.3: the block being typed in: {el, input, start, end}
  let typeInside = null; // R16.10: the first line of a toggle or columns just inserted: typed in once it is drawn
  host.tabIndex = 0;
  const side = initSide(document.body, { onNote }); // R17.1: above the panes (closed when the surface is cleared)

  function fit(input) {
    input.style.height = "auto"; // CSSOM, which the CSP allows
    input.style.height = `${input.scrollHeight + 2}px`;
  }

  /** R15.3: type in block `el`: its Markdown in a text box. Containers are frames: their blocks are typed in. */
  function openText(el) {
    if (el.classList.contains("kind-container")) return;
    if (!writable()) return;
    const shown = shownSelection(el); // R16.10: the words a double click selected stay selected in the text box
    closeText({ redraw: false });
    select(el, { scroll: false });
    const start = int(el.dataset.start);
    const end = int(el.dataset.end);
    const lines = [];
    for (let n = start; n <= end; n++) lines.push(editor.line(n));
    const shape = sideKind(lines); // R17.1: code, maths and diagrams are edited in the side editor
    if (shape) {
      openSide(el, shape, { start, end, before: lines });
      return;
    }
    openBox(el, { value: lines.join("\n"), start, end });
    const at = shown ? placeOf(active.input.value, shown.words, shown.n) : -1;
    if (at >= 0) active.input.setSelectionRange(at, at + shown.words.length);
  }

  /** R17.1: edit a code-like block in the side editor. `el`, `start`..`end`, `before` (its lines when opened): an
   *  existing block; or `after` (a line): a new block, added after that line when the editor is done. */
  function openSide(el, shape, { start = null, end = null, before = null, after = null, templates } = {}) {
    if (!writable()) return;
    if (el) select(el, { scroll: false });
    for (const old of host.querySelectorAll(".side-editing")) old.classList.remove("side-editing");
    el?.classList.add("side-editing");
    side.open(shape, {
      templates: templates ?? templatesFor(shape),
      evaluate: shape.kind === "calc" && calcPreview ? (body) => evaluateCalc(shape, body, { start, end, after })
        : null,
      units: async () => (await unitCatalogue()).units, // R19.5
      onVariable: (name) => onShowVariable(name), // R19.6
      onDone(lines) {
        if (!writable()) return "This file is read-only: it cannot be changed here";
        if (start === null) {
          let place = Math.min(after ?? lastLine(), editor.lineCount());
          while (place > 0 && blank(editor.line(place))) place -= 1; // after the text, not after blank lines
          const at = insertAfter(place, lines, { typing: false });
          if (at === null) return "This file is read-only: it cannot be changed here";
          selectedLine = at;
          onChanged();
          return null;
        }
        const now = [];
        for (let n = start; n <= end; n++) now.push(editor.line(n));
        if (now.join("\n") !== before.join("\n")) {
          return "The block changed in the meantime: nothing was written. Copy your text, then open the block again";
        }
        edit(start, end, lines, start);
        return null;
      },
      onDelete: start === null ? null : () => { // R17.12: the block goes (one change, Cmd+Z brings it back)
        if (!writable()) return "This file is read-only: it cannot be changed here";
        const now = [];
        for (let n = start; n <= end; n++) now.push(editor.line(n));
        if (now.join("\n") !== before.join("\n")) return "The block changed in the meantime: nothing was deleted";
        remove(el);
        return null;
      },
      onClose() {
        for (const old of host.querySelectorAll(".side-editing")) old.classList.remove("side-editing");
      },
    });
  }

  /** R19.4: mdq's results for a calc block whose body is `body`: the file's text with the block written in (in
   *  place of lines `start`..`end`, or after line `after` for a new one), rendered as the document; the block's
   *  results and the first problem on one of its lines, lines counted in the body. */
  async function evaluateCalc(shape, body, { start, end, after }) {
    const made = sideLines(shape, body);
    if (made.error) return { results: [], error: null, problem: made.error };
    const lines = allLines();
    let fence;
    if (start !== null) {
      fence = start;
      lines.splice(start - 1, end - start + 1, ...made.lines);
    } else {
      let place = Math.min(after ?? lastLine(), lines.length);
      while (place > 0 && blank(lines[place - 1])) place -= 1;
      fence = place + 1;
      lines.splice(place, 0, ...made.lines);
    }
    const path = host.dataset.shown || "";
    const text = lines.join("\n");
    const count = made.lines.length - 2; // the body's lines, between the fences
    const [result, found] = await Promise.all([calcPreview(path, text),
      variableUses(path, text).catch(() => null)]); // R19.6: what the block reads, listed by mdq
    const uses = [...new Set((found?.uses || []).filter((u) => u.kind === "calc" && u.line > fence
      && u.line <= fence + count).map((u) => u.name))];
    const block = (result.data?.calc || []).find((b) => b.path === path && b.line === fence);
    const results = (block?.results || []).map((r) => ({ line: r.line - fence, name: r.name, display: r.display }));
    const d = (result.diagnostics || [])[0] || null;
    let error = null;
    let problem = null;
    if (d && d.path === path && d.line > fence && d.line <= fence + count) {
      error = { line: d.line - fence, message: d.message };
    } else if (d) {
      problem = `${d.message}${d.hint ? ` (${d.hint})` : ""}`;
    }
    return { results, error, problem, uses };
  }

  /** Buttons above the side editor's source: maths (R17.2) and diagram (R17.3) templates. */
  function templatesFor(shape) {
    if (shape.kind === "maths") return MATHS_TEMPLATES;
    if (shape.kind === "calc") { // R19.6 the calc toolbar
      const tools = [{ label: "Add line", title: "Add a line at the end", text: "", atEnd: true }];
      if (onToggleCalc) {
        tools.push({ label: "Show in page", title: "Show calc blocks' source and results in the page (writes nothing)",
          action: onToggleCalc, pressed: calcShown });
      }
      return tools;
    }
    if (shape.kind === "diagram") { // R17.3: a template replaces the source
      return Object.entries(DIAGRAMS).map(([name, text]) => ({ label: name[0].toUpperCase() + name.slice(1),
        title: `Start again from a ${name} diagram`, text, replace: true }));
    }
    return [];
  }

  function writable() {
    if (editor && editor.editable()) return true;
    onNote("This file is read-only: it cannot be changed here");
    return false;
  }

  /** R15.4: a new block after line `after` (0: at the top), typed in from `text` (an INSERTS text). `before`: the
   *  element it is shown after (null: at the end of the surface). */
  function openNew(after, before, text, { into = null } = {}) {
    if (!writable()) return;
    const shape = sideKind(text.replace("§", "").split("\n")); // R17.1: added when the side editor is done
    if (shape) {
      closeText();
      openSide(null, shape, { after });
      return;
    }
    closeText({ redraw: false });
    select(null);
    const el = document.createElement("div");
    el.className = "mdqr-block new selected";
    const end = host.querySelector(":scope > .blocks-end");
    if (into) into.before(el); // R16.9: inside a container, before its "+ Add here" (or before its first block)
    else if (before) before.after(el);
    else if (end) end.before(el);
    else host.append(el);
    openBox(el, { value: deepen(text, colonsInside(el)), start: null, end: null, after }); // R16.3
    framed(text);
  }

  /** R16.10: a toggle or columns just inserted is shown as one at once: its text box closes and a new block is typed
   *  in inside it (in the first column) once it is drawn. The empty line the cursor was on is not kept. */
  function framed(text) {
    if (!active || !/^:{3,}/.test(text) || active.start === null) return;
    const { input } = active;
    const lines = input.value.split("\n");
    const at = input.value.slice(0, input.selectionStart).split("\n").length - 1;
    if (at > 0 && at < lines.length - 1 && blank(lines[at])) {
      lines.splice(at, 1);
      input.value = lines.join("\n");
      typed();
    }
    typeInside = active.start;
    closeText();
  }

  /** R16.10: after a redraw, type in the toggle or columns just inserted (see framed). */
  function typeInFramed() {
    const line = typeInside;
    typeInside = null;
    if (line === null) return;
    const box = host.querySelector(`.kind-container[data-start="${line}"]`);
    if (!box) return;
    const target = box.dataset.name === "columns"
      ? box.querySelector(":scope > .container-body > .kind-container") : box;
    const end = target?.querySelector(":scope > .container-body > .container-end");
    if (end) openNew(int(target.dataset.start), null, "", { into: end });
  }

  /** The text box in block `el`: `start`..`end` are its lines, or null for a new block (added after line `after`
   *  once it has text). "§" in `value` marks the cursor. */
  function openBox(el, { value, start, end, after = null }) {
    const caret = value.indexOf("§");
    const input = document.createElement("textarea");
    input.className = "block-input";
    input.value = value.replace("§", "");
    input.setAttribute("aria-label", "Markdown of this block");
    const bar = document.createElement("div");
    bar.className = "block-toolbar";
    bar.setAttribute("role", "toolbar");
    bar.setAttribute("aria-label", "Format");
    for (const tool of TOOLS) {
      const button = document.createElement("button");
      button.type = "button";
      button.textContent = tool.label;
      button.title = tool.name;
      button.setAttribute("aria-label", tool.name);
      button.addEventListener("mousedown", (e) => e.preventDefault()); // the text box keeps the focus
      button.addEventListener("click", (e) => {
        // R16.2: the second click of a double click that opened this box lands where the toolbar now is: not a press
        if (e.detail > 1) return;
        input.focus();
        if (tool.special === "footnote") {
          addFootnote(input);
          return;
        }
        if (!tool.run) {
          linkMenu({ web: true });
          return;
        }
        const refused = tool.run(input);
        if (typeof refused === "string") {
          onNote(refused); // R16.2: nothing changed
          return;
        }
        typed();
      });
      bar.append(button);
    }
    el.classList.add("typing");
    el.replaceChildren(bar, input);
    active = { el, input, start, end, after, notes: editor ? footnoteRefs(allLines().join("\n")) : null };
    fit(input);
    input.focus();
    const at = caret < 0 ? input.value.length : caret;
    input.setSelectionRange(at, at);
    if (start === null && input.value) typed(); // a block from the menu: in the file at once
    input.addEventListener("input", typed);
    input.addEventListener("keydown", textKey);
    input.addEventListener("paste", (e) => { // R15.7: an image pasted is copied next to the document and linked
      const images = imageFiles(e.clipboardData?.files);
      if (!images.length) return;
      e.preventDefault();
      addImages(images).then((text) => {
        if (!text || active?.input !== input) return;
        rangeText(input, text, input.selectionStart, input.selectionEnd, "end");
        typed();
      });
    });
    input.addEventListener("drop", (e) => {
      const images = imageFiles(e.dataTransfer?.files);
      if (!images.length) return;
      e.preventDefault();
      e.stopPropagation();
      addImages(images).then((text) => {
        if (!text || active?.input !== input) return;
        rangeText(input, text, input.selectionStart, input.selectionEnd, "end");
        typed();
      });
    });
    input.addEventListener("blur", () => {
      setTimeout(() => {
        if (active?.input === input && !el.contains(document.activeElement)
          && !(menu && menu.el.contains(document.activeElement))) closeText();
      }, 0);
    });
  }

  let pendingPath = null; // R17.6: the document whose blocks are being drawn
  let quiet = false; // R17.4: a change made with others in one step (addFootnote)

  /** Each change of the text box goes to the editor (its lines replace the block's lines). */
  function typed() {
    if (!active || quiet) return;
    const lines = active.input.value.split("\n");
    if (active.start === null) { // R15.4: a new block, added to the file with its first text
      if (active.input.value === "") return;
      const start = insertAfter(active.after, lines);
      if (start !== null) {
        active.start = start;
        active.end = start + lines.length - 1;
      }
    } else if (editor.replaceLines(active.start, active.end, lines, { typing: true })) {
      active.end = active.start + lines.length - 1;
    }
    fit(active.input);
    liveMenus();
  }

  /** Put `lines` in the file after line `after`, one blank line from the blocks around them. Returns their first
   *  line, or null (read-only). An empty file (blank lines only) becomes them. */
  function insertAfter(after, lines, { typing = true } = {}) {
    const count = editor.lineCount();
    let empty = true;
    for (let n = 1; n <= count && empty; n++) empty = blank(editor.line(n));
    if (empty) return editor.replaceLines(1, count, [...lines, ""], { typing }) ? 1 : null;
    // R16.3: no blank line is needed beside a container's fence
    const lead = after >= 1 && !blank(editor.line(after)) && !fence(editor.line(after)) ? [""] : [];
    const tail = after < count && !blank(editor.line(after + 1)) && !fence(editor.line(after + 1)) ? [""] : [];
    const ok = editor.replaceLines(after + 1, after, [...lead, ...lines, ...tail], { typing });
    return ok ? after + 1 + lead.length : null;
  }

  /** The last line that is not blank (blocks added at the end go after it; 0 if there is none). */
  function lastLine() {
    for (let n = editor.lineCount(); n >= 1; n--) if (!blank(editor.line(n))) return n;
    return 0;
  }

  // --- R17.4 footnotes --------------------------------------------------------------------------------------

  /** Footnote (¹) in a text box: `[^n]` after the selection, and `[^n]: ` at the end of the document, in ONE change
   *  (with the block's text as typed so far: a new block is put in the file in the same change). */
  function addFootnote(t) {
    if (!active || active.input !== t || !writable()) return;
    const id = nextFootnote(`${allLines().join("\n")}\n${t.value}`);
    const at = t.selectionEnd;
    // right after a "]" (a citation, a link), "[x][^n]" would read as a reference link to mdq: a space keeps them apart
    const pad = at > 0 && t.value[at - 1] === "]" ? " " : "";
    quiet = true; // the text box's input event must not write the number on its own: it goes with the note
    try {
      rangeText(t, `${pad}[^${id}]`, at, at, "end");
    } finally {
      quiet = false;
    }
    const box = t.value.split("\n");
    const lines = allLines();
    let start = active.start;
    if (start === null) { // a new block: where insertAfter would put it
      const after = Math.min(active.after ?? lastLine(), lines.length);
      const lead = after >= 1 && !blank(lines[after - 1]) && !fence(lines[after - 1]) ? [""] : [];
      const tail = after < lines.length && !blank(lines[after]) && !fence(lines[after]) ? [""] : [];
      lines.splice(after, 0, ...lead, ...box, ...tail);
      start = after + 1 + lead.length;
    } else {
      lines.splice(start - 1, active.end - start + 1, ...box);
    }
    while (lines.length && blank(lines[lines.length - 1])) lines.pop();
    lines.push("", `[^${id}]:`, "");
    if (!editor.replaceLines(1, editor.lineCount(), lines)) return;
    active.start = start;
    active.end = start + box.length - 1;
    active.notes = footnoteRefs(lines.join("\n")); // R17.4: what the number offer compares with
    fit(t);
    onNote(`Footnote ${id} added; its note is at the end of the document (click the number to write it)`);
  }

  /** The `[^id]` references in a block's rendered text become footnote numbers (buttons that open the note). Text in
   *  code and maths stays as it is. */
  function markRefs(el) {
    const walker = document.createTreeWalker(el, NodeFilter.SHOW_TEXT, {
      acceptNode: (node) => (node.parentElement?.closest("code, pre, .mdq-math, .katex, .fn-ref")
        ? NodeFilter.FILTER_REJECT : NodeFilter.FILTER_ACCEPT),
    });
    const found = [];
    for (let node = walker.nextNode(); node; node = walker.nextNode()) if (node.data.includes("[^")) found.push(node);
    for (const node of found) {
      const parts = [];
      let last = 0;
      for (const m of node.data.matchAll(REF)) {
        parts.push(document.createTextNode(node.data.slice(last, m.index)));
        const sup = document.createElement("sup");
        sup.className = "fn-ref";
        sup.dataset.fn = m[1];
        sup.textContent = m[1];
        sup.tabIndex = 0;
        sup.setAttribute("role", "button");
        sup.setAttribute("aria-label", `Footnote ${m[1]}`);
        sup.title = "Show the note";
        parts.push(sup);
        last = m.index + m[0].length;
      }
      if (!parts.length) continue;
      parts.push(document.createTextNode(node.data.slice(last)));
      node.replaceWith(...parts);
    }
  }

  let popover = null;

  function closePopover() {
    popover?.remove();
    popover = null;
  }

  /** The note of footnote `id` in a popover under its number `ref`: its text to edit (Save writes it, one change),
   *  Go to note, or Add note when the document has none. */
  function showNote(id, ref) {
    closePopover();
    const lines = allLines();
    const range = noteRange(lines, id);
    const pop = document.createElement("div");
    pop.className = "fn-popover";
    pop.setAttribute("role", "dialog");
    pop.setAttribute("aria-label", `Footnote ${id}`);
    const head = document.createElement("strong");
    head.textContent = `Footnote ${id}`;
    pop.append(head);
    const buttons = document.createElement("div");
    buttons.className = "fn-buttons";
    const button = (label, act) => {
      const b = document.createElement("button");
      b.type = "button";
      b.textContent = label;
      b.addEventListener("click", (e) => {
        e.stopPropagation();
        act();
      });
      buttons.append(b);
      return b;
    };
    if (range) {
      const text = lines.slice(range.start, range.end + 1)
        .map((l, i) => (i === 0 ? l.replace(NOTE_LINE, "").replace(/^[ \t]/, "") : l.replace(/^ {1,4}|^\t/, "")))
        .join("\n");
      const input = document.createElement("textarea");
      input.className = "fn-input";
      input.value = text;
      input.rows = Math.min(6, Math.max(2, text.split("\n").length));
      input.setAttribute("aria-label", `Note of footnote ${id}`);
      const keep = () => {
        const shape = noteLines(id, input.value);
        if (shape.error) {
          onNote(shape.error);
          return;
        }
        const now = noteRange(allLines(), id);
        if (!now) return;
        closePopover();
        if (shape.lines.join("\n") !== lines.slice(now.start, now.end + 1).join("\n")) {
          edit(now.start + 1, now.end + 1, shape.lines, selectedLine ?? now.start + 1);
        }
        host.focus();
      };
      input.addEventListener("keydown", (e) => {
        if (e.key === "Enter" && !e.shiftKey) {
          e.preventDefault();
          keep();
        } else if (e.key === "Escape") {
          e.preventDefault();
          e.stopPropagation();
          closePopover();
          host.focus();
        }
      });
      pop.append(input);
      button("Save", keep);
      button("Go to note", () => {
        closePopover();
        const note = host.querySelector(`.fn-note[data-start="${range.start + 1}"]`);
        if (note) {
          select(note.closest("[data-mdq-block]"));
          note.scrollIntoView({ block: "nearest" });
        }
      });
      button("Delete footnote", () => { // R17.12: its number(s) and its note, in one change
        closePopover();
        if (writable()) deleteFootnote(id);
      });
      if (!writable()) input.readOnly = true;
      setTimeout(() => input.focus(), 0);
    } else {
      const none = document.createElement("p");
      none.textContent = `This document has no note [^${id}].`;
      pop.append(none);
      button("Add note", () => {
        closePopover();
        if (!writable()) return;
        const all = allLines();
        while (all.length && blank(all[all.length - 1])) all.pop();
        all.push("", `[^${id}]:`, "");
        edit(1, editor.lineCount(), all, selectedLine ?? 1);
      });
    }
    button("Close", () => {
      closePopover();
      host.focus();
    });
    pop.append(buttons);
    pop.addEventListener("click", (e) => e.stopPropagation());
    document.body.append(pop); // above the panes, like the side editor
    const box = ref.getBoundingClientRect();
    pop.style.top = `${Math.round(box.bottom + 6)}px`; // CSSOM, which the CSP allows
    pop.style.left = `${Math.round(Math.max(8, Math.min(box.left - 20, window.innerWidth - 340)))}px`;
    popover = pop;
  }

  /** R17.12: footnote `id` goes: every [^id] in the text and its note (one change; Cmd+Z brings it back). */
  function deleteFootnote(id) {
    const ref = `[^${id}]`;
    let lines = allLines();
    const range = noteRange(lines, id);
    if (range) {
      let { start, end } = range;
      if (end + 1 < lines.length - 1 && blank(lines[end + 1])) end += 1; // not the file's last (empty) line
      else if (start > 0 && blank(lines[start - 1])) start -= 1;
      lines = [...lines.slice(0, start), ...lines.slice(end + 1)];
    }
    lines = lines.map((l) => (NOTE_LINE.test(l) ? l : l.split(` ${ref}`).join("").split(ref).join("")));
    edit(1, editor.lineCount(), lines, selectedLine ?? 1);
  }

  let offer = null;

  function closeOffer() {
    offer?.remove();
    offer = null;
  }

  /** After a change that may have deleted footnote numbers: for a number that was in `before`, is gone now, and
   *  whose note is still in the document, offer to delete the note too (nothing is deleted without asking). */
  function offerOrphans(before) {
    if (!before || !editor) return;
    const now = allLines().join("\n");
    const refs = footnoteRefs(now);
    const notes = footnoteNotes(now);
    const gone = [...before].filter((id) => !refs.has(id) && notes.has(id));
    if (!gone.length) return;
    closeOffer();
    const bar = document.createElement("div");
    bar.className = "fn-offer";
    bar.setAttribute("role", "alert");
    const text = document.createElement("span");
    text.textContent = gone.length === 1
      ? `Footnote ${gone[0]} is no longer used. Delete its note too?`
      : `Footnotes ${gone.join(", ")} are no longer used. Delete their notes too?`;
    const yes = document.createElement("button");
    yes.type = "button";
    yes.textContent = gone.length === 1 ? "Delete note" : "Delete notes";
    yes.addEventListener("click", () => {
      closeOffer();
      if (!writable()) return;
      let lines = allLines();
      for (const id of gone) {
        const range = noteRange(lines, id);
        if (!range) continue;
        let { start, end } = range;
        if (end + 1 < lines.length - 1 && blank(lines[end + 1])) end += 1; // not the file's last (empty) line
        else if (start > 0 && blank(lines[start - 1])) start -= 1;
        lines = [...lines.slice(0, start), ...lines.slice(end + 1)];
      }
      edit(1, editor.lineCount(), lines, selectedLine ?? 1);
    });
    const no = document.createElement("button");
    no.type = "button";
    no.textContent = "Keep";
    no.addEventListener("click", closeOffer);
    bar.append(text, yes, no);
    host.before(bar);
    offer = bar;
  }

  // --- R15.5 move, nest, turn into, tick ---------------------------------------------------------------------

  function allLines() {
    const lines = [];
    for (let n = 1; n <= editor.lineCount(); n++) lines.push(editor.line(n));
    return lines;
  }

  /** Move block `el` before line `at` (one undo step: the file's lines are replaced as a whole). R16.4: `colons`,
   *  the colons a container needs where it goes: a container moved deeper gets longer fences. */
  function moveTo(el, at, colons = null) {
    if (!writable()) return;
    let lines = allLines();
    const start = int(el.dataset.start);
    const fences = [el, ...el.querySelectorAll(".kind-container")].filter((c) => c.classList.contains("kind-container"))
      .flatMap((c) => [int(c.dataset.start) - 1, int(c.dataset.end) - 1]);
    if (colons !== null && fences.length) lines = lengthen(lines, fences, colons - colonsOf(editor.line(start)));
    const moved = moveLines(lines, start, int(el.dataset.end), at);
    if (moved) edit(1, editor.lineCount(), moved.lines, moved.start);
  }

  function sibling(el, dir) {
    let other = dir < 0 ? el.previousElementSibling : el.nextElementSibling;
    while (other && !other.matches("[data-mdq-block]")) other = dir < 0 ? other.previousElementSibling : other.nextElementSibling;
    return other && !other.classList.contains("kind-front_matter") ? other : null;
  }

  /** Alt+Shift+Up/Down, the block menu: past the block before or after it (in the same container). */
  function moveBy(el, dir) {
    const other = sibling(el, dir);
    if (other) moveTo(el, dir < 0 ? int(other.dataset.start) : int(other.dataset.end) + 1);
  }

  /** Tab / Shift+Tab on a list item block: nested under the item above it, or taken out one level. */
  function nest(el, dir) {
    if (!writable()) return;
    const s0 = int(el.dataset.start);
    const e0 = int(el.dataset.end);
    const above = [];
    for (let n = s0 - 1; n >= 1 && above.length < 200; n--) above.push(editor.line(n));
    const first = editor.line(s0);
    const indent = nestedIndent(first, above, dir);
    if (indent === null) return;
    const delta = indent - indentOf(first);
    const lines = [];
    for (let n = s0; n <= e0; n++) {
      const line = editor.line(n);
      lines.push(delta > 0 ? " ".repeat(delta) + line : line.slice(Math.min(-delta, indentOf(line))));
    }
    edit(s0, e0, lines, s0);
  }

  /** The block's lines turned into another kind of text block. */
  function turnInto(el, item) {
    if (!writable()) return;
    const s0 = int(el.dataset.start);
    const e0 = int(el.dataset.end);
    const lines = [];
    for (let n = s0; n <= e0; n++) lines.push(editor.line(n));
    const t = document.createElement("textarea");
    t.value = lines.join("\n");
    t.setSelectionRange(0, t.value.length);
    item.run(t);
    if (t.value !== lines.join("\n")) edit(s0, e0, t.value.split("\n"), s0);
  }

  /** A checkbox of block `el` clicked: its `index`-th task line is ticked or unticked. */
  function tick(el, index) {
    if (!writable()) return;
    let seen = 0;
    for (let n = int(el.dataset.start); n <= int(el.dataset.end); n++) {
      const line = editor.line(n);
      const m = CONTINUED.exec(line);
      if (!m || !m[7]) continue;
      if (seen++ !== index) continue;
      const at = m[0].length - m[7].length;
      const box = /^\[([ xX])\]/.exec(line.slice(at));
      const next = `${line.slice(0, at)}[${box[1] === " " ? "x" : " "}]${line.slice(at + 3)}`;
      edit(n, n, [next], int(el.dataset.start));
      return;
    }
  }

  function blockMenu(el, anchor) {
    const items = [
      { label: "Move up", act: () => moveBy(el, -1) },
      { label: "Move down", act: () => moveBy(el, 1) },
      { label: "Duplicate", act: () => duplicate(el) },
      { label: "Delete", act: () => remove(el) },
    ];
    if (!el.classList.contains("kind-container") && !el.classList.contains("kind-front_matter")
      && !el.classList.contains("kind-code_fence") && !el.classList.contains("kind-callout")
      && !el.classList.contains("kind-footnote") && !el.classList.contains("kind-embed") && !el.classList.contains("kind-toc")) { // R16.1: its own bar
      for (const item of TURN_INTO) items.push({ label: `Turn into ${item.label.toLowerCase()}`, act: () => turnInto(el, item) });
    }
    // R16.7: the layout tools in the menu too (the bars only show on hover)
    if (levelOf(el)) {
      items.push(
        { label: "Section in 2 columns", act: () => layOut(sectionOf(el).slice(1), 2, colonsInside(el)) },
        { label: "Section in one column", act: () => layOut(sectionOf(el).slice(1), 1, colonsInside(el), { onlyColumns: true }) },
        { label: "Move section up", act: () => moveSection(el, -1) },
        { label: "Move section down", act: () => moveSection(el, 1) },
        { label: "Collapse section into a toggle", act: () => sectionToggle(el) },
        { label: "Copy link to section", act: () => copyLink(el) },
      );
    } else if (!el.classList.contains("kind-front_matter") && el.dataset.name !== "column") {
      items.push({ label: "Put in 2 columns", act: () => layOut([el], 2, colonsInside(el)) });
    }
    if (!writable()) return;
    select(el, { scroll: false });
    showMenu(anchor, items, (item) => item.act(), { label: "Block menu" });
  }

  // --- R16 layout tools ---------------------------------------------------------------------------------------

  function linesOf(el) {
    const lines = [];
    for (let n = int(el.dataset.start); n <= int(el.dataset.end); n++) lines.push(editor.line(n));
    return lines;
  }

  /** The colons a container needs inside `el`'s container (more than its parent's fence; 3 at the top). */
  function colonsInside(el) {
    const parent = el.parentElement?.closest(".kind-container");
    if (!parent || !host.contains(parent)) return 3;
    return /^:*/.exec(editor.line(int(parent.dataset.start)))[0].length + 1;
  }

  /** Replace block `el`'s lines with `result` (a layout.js answer): one undo step, or the reason in the status bar. */
  function layoutEdit(el, result, { from = int(el.dataset.start), to = int(el.dataset.end), line = from } = {}) {
    if (!writable()) return;
    if (!Array.isArray(result)) {
      onNote(result?.error || "Nothing to change");
      return;
    }
    edit(from, to, result, line);
  }

  /** A bar of buttons floating above a block (shown on hover and while selected). */
  function layoutBar(className, label, tools) {
    const bar = document.createElement("div");
    bar.className = `layout-bar ${className}`;
    bar.setAttribute("role", "toolbar");
    bar.setAttribute("aria-label", label);
    for (const tool of tools) {
      const button = document.createElement("button");
      button.type = "button";
      button.textContent = tool.label;
      button.title = tool.name;
      button.setAttribute("aria-label", tool.name);
      if (tool.pressed !== undefined) button.setAttribute("aria-pressed", String(tool.pressed));
      button.addEventListener("click", (e) => {
        e.stopPropagation();
        const el = bar.closest("[data-mdq-block]");
        select(el, { scroll: false });
        tool.run(el);
      });
      bar.append(button);
    }
    return bar;
  }

  /** R16.1: the callout bar: its type, or a quote or a toggle instead. */
  function calloutBar(type) {
    return layoutBar("callout-bar", "Callout", [
      ...CALLOUT_TYPES.map((t) => ({ label: typeLabel(t), name: `${typeLabel(t)} callout`, pressed: t === type,
        run: (el) => { if (t !== type) layoutEdit(el, setCalloutType(linesOf(el), t)); } })),
      { label: "Quote", name: "Turn into a quote", run: (el) => layoutEdit(el, calloutToQuote(linesOf(el))) },
      { label: "Toggle", name: "Turn into a toggle", run: (el) => layoutEdit(el, calloutToToggle(linesOf(el), colonsInside(el))) },
    ]);
  }

  /** R16.3: a toggle's open or closed state, per document and line: the reader's view only, never written. */
  const closed = new Set();
  const closedKey = (el) => `${host.dataset.shown || ""}:${el.dataset.start}`;

  /** R16.3: a toggle's frame: open/close, its title typed in place, and its bar (callout, remove). */
  function toggleFrame(el, block) {
    const label = el.querySelector(":scope > .container-label");
    const title = new Map(block.attrs || []).get("title") ?? "";
    const opener = document.createElement("button");
    opener.type = "button";
    opener.className = "toggle-open";
    const shut = closed.has(closedKey(el));
    el.classList.toggle("closed", shut);
    opener.textContent = shut ? "▸" : "▾";
    opener.setAttribute("aria-expanded", String(!shut));
    opener.setAttribute("aria-label", shut ? "Open the toggle" : "Close the toggle");
    opener.addEventListener("click", (e) => {
      e.stopPropagation();
      const now = !el.classList.contains("closed");
      el.classList.toggle("closed", now);
      if (now) closed.add(closedKey(el));
      else closed.delete(closedKey(el));
      opener.textContent = now ? "▸" : "▾";
      opener.setAttribute("aria-expanded", String(!now));
      opener.setAttribute("aria-label", now ? "Open the toggle" : "Close the toggle");
    });
    const input = document.createElement("input");
    input.type = "text";
    input.className = "toggle-title";
    input.value = title;
    input.placeholder = "Details";
    input.setAttribute("aria-label", "Toggle title");
    let kept = title;
    const keep = () => {
      if (input.value === kept) return;
      if (!writable()) {
        input.value = kept;
        return;
      }
      kept = input.value;
      const start = int(el.dataset.start);
      edit(start, start, [setTitle(editor.line(start), input.value)], start);
    };
    input.addEventListener("keydown", (e) => {
      e.stopPropagation(); // not the surface's keys (Delete would remove the toggle)
      if (e.key === "Enter") {
        e.preventDefault();
        host.focus(); // first, so the surface is redrawn with the new title
        keep();
      } else if (e.key === "Escape") {
        e.preventDefault();
        input.value = kept;
        host.focus();
      }
    });
    input.addEventListener("change", keep);
    input.addEventListener("click", (e) => e.stopPropagation());
    label.querySelector(".container-name").after(input);
    label.prepend(opener);
    label.append(layoutBar("toggle-bar", "Toggle", [
      { label: "Callout", name: "Turn into a callout", run: (t) => layoutEdit(t, toggleToCallout(linesOf(t), kept,
        Boolean(t.querySelector(":scope > .container-body .kind-container")))) },
      { label: "Remove", name: "Remove the toggle, keep its blocks", run: (t) => layoutEdit(t, unwrap(linesOf(t))) },
    ]));
  }

  /** R16.4: a columns container's columns: [first, last] line indexes in its own lines. */
  function columnsOf(columns) {
    const base = int(columns.dataset.start);
    return [...columns.querySelectorAll(":scope > .container-body > .kind-container")]
      .map((c) => [int(c.dataset.start) - base, int(c.dataset.end) - base]);
  }

  /** R16.4: change the columns container around column `el` (its parent) with `op(lines, cols, index)`. */
  function columnsEdit(el, op) {
    const columns = el.dataset.name === "columns" ? el : el.parentElement?.closest(".kind-container");
    if (!columns || !host.contains(columns)) return;
    const index = [...columns.querySelectorAll(":scope > .container-body > .kind-container")].indexOf(el);
    layoutEdit(columns, op(linesOf(columns), columnsOf(columns), index));
  }

  function columnsBar() {
    return layoutBar("columns-bar", "Columns", [
      { label: "+ Column", name: "Add a column at the end", run: (el) => columnsEdit(el, (l, c) => addColumn(l, c, c.length - 1, 1)) },
      { label: "One column", name: "Back to one column", run: (el) => columnsEdit(el, unwrapColumns) },
    ]);
  }

  function columnBar() {
    return layoutBar("column-bar", "Column", [
      { label: "+ Left", name: "Add a column to the left", run: (el) => columnsEdit(el, (l, c, i) => addColumn(l, c, i, -1)) },
      { label: "+ Right", name: "Add a column to the right", run: (el) => columnsEdit(el, (l, c, i) => addColumn(l, c, i, 1)) },
      { label: "←", name: "Move the column left", run: (el) => columnsEdit(el, (l, c, i) => swapColumn(l, c, i, -1)) },
      { label: "→", name: "Move the column right", run: (el) => columnsEdit(el, (l, c, i) => swapColumn(l, c, i, 1)) },
      { label: "Remove", name: "Remove the column", run: (el) => columnsEdit(el, removeColumn) },
    ]);
  }

  // --- R16.5 sections and the page -----------------------------------------------------------------------------

  /** The blocks beside `el` (in the same container, or at the top), in order. */
  function siblings(el) {
    const parent = el.parentElement;
    return parent ? [...parent.querySelectorAll(":scope > [data-mdq-block]")] : [];
  }

  /** A heading block's level (1-6), or 0 for any other block. */
  function levelOf(el) {
    if (!el?.classList.contains("kind-heading")) return 0;
    const h = el.querySelector("h1, h2, h3, h4, h5, h6");
    return h ? int(h.tagName.slice(1)) : 0;
  }

  /** A heading's section: the heading and the blocks after it, up to the next heading of its level or higher, among
   *  the blocks of its container. */
  function sectionOf(heading) {
    const all = siblings(heading);
    const level = levelOf(heading);
    const i = all.indexOf(heading);
    let j = i + 1;
    while (j < all.length && !(levelOf(all[j]) && levelOf(all[j]) <= level)) j++;
    return all.slice(i, j);
  }

  function showSection(heading, on) {
    for (const old of host.querySelectorAll(".in-section")) old.classList.remove("in-section", "section-first", "section-last");
    if (!on) return;
    const blocks = sectionOf(heading);
    blocks.forEach((b) => b.classList.add("in-section"));
    blocks[0].classList.add("section-first");
    blocks[blocks.length - 1].classList.add("section-last");
  }

  /** The file's lines with every container among `blocks` (and in them) made deep enough to sit at `need` colons:
   *  the same number of lines, so the blocks' line numbers stay. */
  function deepened(blocks, need) {
    let lines = allLines();
    for (const b of blocks) {
      if (!b.classList.contains("kind-container")) continue;
      const fences = [b, ...b.querySelectorAll(".kind-container")].flatMap((c) => [int(c.dataset.start) - 1, int(c.dataset.end) - 1]);
      lines = lengthen(lines, fences, need - colonsOf(lines[int(b.dataset.start) - 1]));
    }
    return lines;
  }

  /** The units (blocks that go together) of `blocks`, from `lines`. */
  function unitsFrom(lines, blocks) {
    return unitsOf(lines, blocks.map((b) => [int(b.dataset.start) - 1, int(b.dataset.end) - 1]));
  }

  /** The blocks a layout spreads: `blocks`, or, when they are one columns container, the blocks in its columns. */
  function spread(blocks) {
    if (blocks.length === 1 && blocks[0].dataset.name === "columns") {
      return [...blocks[0].querySelectorAll(":scope > .container-body > .kind-container")]
        .flatMap((c) => [...c.querySelectorAll(":scope > .container-body > [data-mdq-block]")]);
    }
    return blocks;
  }

  /** Lay `blocks` (beside one another, in container `inside`'s colons) out in `count` columns, replacing their lines. */
  function layOut(blocks, count, colons, { onlyColumns = false } = {}) {
    if (!writable()) return;
    if (!blocks.length) {
      onNote("There are no blocks to lay out here");
      return;
    }
    if (onlyColumns && !(blocks.length === 1 && blocks[0].dataset.name === "columns")) {
      onNote("This is one column already");
      return;
    }
    const units = spread(blocks);
    const lines = deepened(units, count > 1 ? colons + 2 : colons);
    const from = int(blocks[0].dataset.start);
    const to = int(blocks[blocks.length - 1].dataset.end);
    edit(from, to, arrange(unitsFrom(lines, units), count, colons), from);
  }

  /** Move the section of `heading` past the section before (dir -1) or after (dir 1) it, of the same level. */
  function moveSection(heading, dir) {
    if (!writable()) return;
    const level = levelOf(heading);
    const section = sectionOf(heading);
    const all = siblings(heading);
    const s = int(heading.dataset.start);
    const e = int(section[section.length - 1].dataset.end);
    let at = null;
    if (dir < 0) {
      for (let i = all.indexOf(heading) - 1; i >= 0 && at === null; i--) {
        const l = levelOf(all[i]);
        if (l && l < level) break;
        if (l === level) at = int(all[i].dataset.start);
      }
    } else {
      const next = all[all.indexOf(section[section.length - 1]) + 1];
      if (next && levelOf(next) === level) {
        const after = sectionOf(next);
        at = int(after[after.length - 1].dataset.end) + 1;
      }
    }
    if (at === null) {
      onNote(dir < 0 ? "There is no section of this level above it" : "There is no section of this level below it");
      return;
    }
    const moved = moveLines(allLines(), s, e, at);
    if (moved) edit(1, editor.lineCount(), moved.lines, moved.start);
  }

  /** The section of `heading` as a toggle titled with the heading's text. */
  function sectionToggle(heading) {
    if (!writable()) return;
    const section = sectionOf(heading);
    const body = section.slice(1);
    const colons = colonsInside(heading);
    const title = heading.querySelector("h1, h2, h3, h4, h5, h6")?.textContent.trim() || "Details";
    const lines = deepened(body, colons + 1);
    const from = int(heading.dataset.start);
    edit(from, int(section[section.length - 1].dataset.end), sectionToToggle(title, unitsFrom(lines, body), colons), from);
  }

  /** Copy a link to the heading (`[[path#id]]`, the path from the project's folder) to the clipboard. */
  async function copyLink(heading) {
    const id = heading.querySelector("[id]")?.id;
    if (!id) {
      onNote("This heading has no anchor to link to");
      return;
    }
    const text = `[[${host.dataset.shown || ""}#${id}]]`;
    let copied = false;
    try {
      await navigator.clipboard.writeText(text);
      copied = true;
    } catch {
      const area = document.createElement("textarea");
      area.value = text;
      area.setAttribute("aria-hidden", "true");
      area.className = "copy-area";
      document.body.append(area);
      area.select();
      try {
        copied = document.execCommand("copy");
      } catch {
        copied = false;
      }
      area.remove();
      host.focus();
    }
    onNote(copied ? `Link copied: ${text}` : `Copy this link: ${text}`);
  }

  function sectionBar() {
    return layoutBar("section-bar", "Section", [
      { label: "2 columns", name: "Split the section into two columns",
        run: (el) => layOut(sectionOf(el).slice(1), 2, colonsInside(el)) },
      { label: "One column", name: "Section back to one column",
        run: (el) => layOut(sectionOf(el).slice(1), 1, colonsInside(el), { onlyColumns: true }) },
      { label: "↑", name: "Move the section up", run: (el) => moveSection(el, -1) },
      { label: "↓", name: "Move the section down", run: (el) => moveSection(el, 1) },
      { label: "Toggle", name: "Collapse the section into a toggle", run: (el) => sectionToggle(el) },
      { label: "Link", name: "Copy a link to the section", run: (el) => copyLink(el) },
    ]);
  }

  /** The page's body: its top-level blocks after the front matter and a first-level heading at the top. */
  function bodyBlocks() {
    const top = [...host.querySelectorAll(":scope > [data-mdq-block]")];
    let i = 0;
    if (top[i]?.classList.contains("kind-front_matter")) i++;
    if (levelOf(top[i]) === 1) i++;
    return top.slice(i);
  }

  /** The page bar: the whole body in 1, 2 or 3 columns. */
  function pageBar() {
    const bar = document.createElement("div");
    bar.className = "page-bar";
    bar.setAttribute("role", "toolbar");
    bar.setAttribute("aria-label", "Page layout");
    const label = document.createElement("span");
    label.textContent = "Page:";
    bar.append(label);
    for (const count of [1, 2, 3]) {
      const button = document.createElement("button");
      button.type = "button";
      button.textContent = count === 1 ? "1 column" : `${count} columns`;
      button.setAttribute("aria-label", `The page in ${button.textContent}`);
      button.addEventListener("click", (e) => {
        e.stopPropagation();
        const body = bodyBlocks();
        layOut(body, count, 3, { onlyColumns: count === 1 });
      });
      bar.append(button);
    }
    return bar;
  }

  // --- R15.6 tables ----------------------------------------------------------------------------------------

  let cellAt = null; // the picked cell: {line (the table block's first line), row (-1: header), col, typing}

  const TABLE_TOOLS = [
    { label: "+ Row", name: "Add a row below", op: "addRow" },
    { label: "− Row", name: "Delete the row", op: "removeRow" },
    { label: "+ Column", name: "Add a column to the right", op: "addColumn" },
    { label: "− Column", name: "Delete the column", op: "removeColumn" },
    { label: "Left", name: "Align the column left", op: "align", arg: "left" },
    { label: "Centre", name: "Centre the column", op: "align", arg: "center" },
    { label: "Right", name: "Align the column right", op: "align", arg: "right" },
    { label: "Header", name: "Header row on or off", op: "header" },
    { label: "A→Z", name: "Sort by the column, A to Z", op: "sort", arg: 1 },
    { label: "Z→A", name: "Sort by the column, Z to A", op: "sort", arg: -1 },
    { label: "Markdown", name: "Type in the table as Markdown", op: null },
  ];

  function tableOf(el) {
    const lines = [];
    for (let n = int(el.dataset.start); n <= int(el.dataset.end); n++) lines.push(editor.line(n));
    return parseTable(lines);
  }

  /** Apply a table operation to table block `el` at the picked cell (one undo step; the table is realigned). */
  function tableOp(el, op, arg, text) {
    if (!writable()) return;
    const table = tableOf(el);
    if (!table) {
      onNote("This table cannot be changed cell by cell: press Enter to type in it as text");
      return;
    }
    const start = int(el.dataset.start);
    const at = cellAt && cellAt.line === start ? cellAt : { row: -1, col: 0 };
    const done = TABLE_OPS[op](table, at, op === "setCell" ? text : arg);
    if (!done) return;
    const [next, cell] = done;
    cellAt = { line: start, row: cell.row, col: cell.col, typing: Boolean(cellAt?.typing && op === "setCell") };
    edit(start, int(el.dataset.end), formatTable(next), start);
  }

  function tableBar() {
    const bar = document.createElement("div");
    bar.className = "table-bar";
    bar.setAttribute("role", "toolbar");
    bar.setAttribute("aria-label", "Table");
    for (const tool of TABLE_TOOLS) {
      const button = document.createElement("button");
      button.type = "button";
      button.textContent = tool.label;
      button.title = tool.name;
      button.setAttribute("aria-label", tool.name);
      button.addEventListener("click", (e) => {
        e.stopPropagation();
        const el = button.closest("[data-mdq-block]");
        if (tool.op) tableOp(el, tool.op, tool.arg);
        else openText(el);
      });
      bar.append(button);
    }
    return bar;
  }

  function cellElement(el, row, col) {
    const table = el.querySelector("table");
    const tr = row < 0 ? table?.tHead?.rows[0] : table?.tBodies[0]?.rows[row];
    return tr?.cells[col] || null;
  }

  function pickCell(el, cell) {
    for (const old of host.querySelectorAll(".cell-current")) old.classList.remove("cell-current");
    const tr = cell.parentElement;
    const row = tr.parentElement.tagName === "THEAD" ? -1 : [...tr.parentElement.rows].indexOf(tr);
    cellAt = { line: int(el.dataset.start), row, col: cell.cellIndex, typing: false };
    cell.classList.add("cell-current");
  }

  /** Type in the picked cell: an input with the cell's Markdown. Enter or a click elsewhere keeps it, Esc does
   *  not, Tab (Shift+Tab) keeps it and goes on to the next (previous) cell. */
  function typeInCell(el) {
    if (!writable() || !cellAt) return;
    const table = tableOf(el);
    const cell = cellElement(el, cellAt.row, cellAt.col);
    if (!table || !cell) {
      onNote("This table cannot be changed cell by cell: press Enter to type in it as text");
      return;
    }
    const text = cellAt.row < 0 ? table.header[cellAt.col] : table.rows[cellAt.row][cellAt.col];
    const input = document.createElement("input");
    input.type = "text";
    input.className = "cell-input";
    input.value = cellInput(text);
    input.setAttribute("aria-label", "Cell");
    cell.replaceChildren(input);
    input.focus();
    input.select();
    let done = false;
    const finish = (keep, move = 0) => {
      if (done) return;
      done = true;
      input.classList.remove("cell-input"); // R16.5: no longer typed in: the surface may be redrawn
      const at = { ...cellAt };
      if (move) { // the next cell, row by row (the header first)
        const cols = table.header.length;
        let index = (at.row + 1) * cols + at.col + move;
        index = Math.max(0, Math.min(index, (table.rows.length + 1) * cols - 1));
        cellAt = { ...at, row: Math.floor(index / cols) - 1, col: index % cols, typing: true };
      } else {
        cellAt = { ...at, typing: false };
      }
      const typed = cellText(input.value);
      if (keep && typed !== text) {
        const target = { ...cellAt };
        cellAt = at;
        tableOp(el, "setCell", null, typed);
        cellAt = { ...target, line: at.line };
      } else {
        onChanged(); // redrawn as it was (and the next cell typed in, after Tab)
      }
      host.focus();
    };
    input.addEventListener("keydown", (e) => {
      e.stopPropagation(); // not the surface's keys (Delete would remove the table)
      if (e.key === "Enter") {
        e.preventDefault();
        finish(true);
      } else if (e.key === "Escape") {
        e.preventDefault();
        finish(false);
      } else if (e.key === "Tab") {
        e.preventDefault();
        finish(true, e.shiftKey ? -1 : 1);
      }
    });
    input.addEventListener("blur", () => finish(true));
  }

  /** After a redraw: the picked cell shown again (and typed in, after Tab). */
  function showCell() {
    if (!cellAt) return;
    const el = selected();
    if (!el || int(el.dataset.start) !== cellAt.line || !el.classList.contains("kind-table")) {
      cellAt = null;
      return;
    }
    const cell = cellElement(el, cellAt.row, cellAt.col);
    if (!cell) return;
    cell.classList.add("cell-current");
    if (cellAt.typing) typeInCell(el);
  }

  // --- R15.7 images: copied next to the document (never over a file: "name 2.png"), then linked ----------------

  /** Copy `images` into the document's folder; resolves to their Markdown ("![name](path)", one per line), or "" */
  async function addImages(images) {
    const doc = host.dataset.shown || "";
    if (!writable()) return "";
    const inPackage = new RegExp("\\.mdq(\\.age)?/", "i"); // a member's path: "<package>/<member>"
    if (inPackage.test(doc)) {
      onNote("Images cannot be added inside a package yet: add them to the package's folder first");
      return "";
    }
    const lines = [];
    for (const { file, name } of images) {
      try {
        const copied = await copyFile(folderOf(doc), name, file);
        const alt = name.replace(/\.[^.]+$/, "").replace(/[[\]]/g, "");
        lines.push(`![${alt}](${destination(relativePath(doc, copied.path))})`);
        onNote(copied.renamed ? `Image added as ${copied.path} (the name was taken)` : `Image added: ${copied.path}`);
      } catch (err) {
        onNote(`Image not added: ${err.message}`);
      }
    }
    return lines.join("\n");
  }

  let dragged = null; // the block element being dragged

  /** The handle: click for the block menu, drag to move the block. */
  function handle() {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "block-handle";
    button.textContent = "⋮⋮";
    button.title = "Drag to move; click for the block menu";
    button.setAttribute("aria-label", "Block menu");
    button.draggable = true;
    button.addEventListener("click", (e) => {
      e.stopPropagation();
      const el = button.closest("[data-mdq-block]");
      if (el) blockMenu(el, el.classList.contains("kind-container") ? el.querySelector(".container-label") : el);
    });
    button.addEventListener("dragstart", (e) => {
      dragged = button.closest("[data-mdq-block]");
      e.dataTransfer.effectAllowed = "move";
      e.dataTransfer.setData("text/plain", dragged.textContent.slice(0, 80));
    });
    button.addEventListener("dragend", () => {
      dragged = null;
      for (const el of host.querySelectorAll(".drop-before, .drop-after, .drop-inside")) {
        el.classList.remove("drop-before", "drop-after", "drop-inside");
      }
    });
    return button;
  }

  /** Where a block dragged over `target` goes: before it (upper half) or after it; R16.4: into a container when it
   *  is over the container's own body (an empty column, or below its last block). */
  function dropSide(target, e) {
    const box = target.getBoundingClientRect();
    if (target.classList.contains("kind-front_matter")) return "after";
    if (target.classList.contains("kind-container") && e.target instanceof Element
      && e.target.closest(".container-body") && e.target.closest("[data-mdq-block]") === target) return "inside";
    return e.clientY < box.top + box.height / 2 ? "before" : "after";
  }

  function dropTarget(e) {
    const target = e.target instanceof Element ? e.target.closest("[data-mdq-block]") : null;
    if (!dragged || !target || target === dragged || dragged.contains(target)) return null;
    return target;
  }

  host.addEventListener("dragover", (e) => {
    if (!dragged && e.dataTransfer?.types.includes("Files")) { // R15.7: an image from outside
      e.preventDefault();
      e.dataTransfer.dropEffect = "copy";
      return;
    }
    const target = dropTarget(e);
    for (const el of host.querySelectorAll(".drop-before, .drop-after, .drop-inside")) {
      el.classList.remove("drop-before", "drop-after", "drop-inside");
    }
    if (!target) return;
    e.preventDefault();
    e.dataTransfer.dropEffect = "move";
    target.classList.add(`drop-${dropSide(target, e)}`);
  });

  host.addEventListener("drop", (e) => {
    if (!dragged && e.dataTransfer?.files?.length) { // R15.7: images dropped on a block go after it (else at the end)
      e.preventDefault();
      const images = imageFiles(e.dataTransfer.files);
      if (!images.length) {
        onNote("Only images can be dropped here (PNG, JPEG, GIF, WebP, AVIF, SVG)");
        return;
      }
      const block = e.target instanceof Element ? e.target.closest("[data-mdq-block]") : null;
      const after = block && !block.closest(".typing") ? int(block.dataset.end) : lastLine();
      addImages(images).then((text) => {
        if (!text) return;
        const start = insertAfter(after, text.split("\n"));
        if (start !== null) {
          selectedLine = start;
          onChanged();
        }
      });
      return;
    }
    const target = dropTarget(e);
    if (!target) return;
    e.preventDefault();
    const el = dragged;
    const side = dropSide(target, e);
    // R16.4: into a container, before its close fence; its blocks need one colon more than its fence
    const at = side === "before" ? int(target.dataset.start) : side === "inside" ? int(target.dataset.end)
      : int(target.dataset.end) + 1;
    const colons = side === "inside" ? colonsOf(editor.line(int(target.dataset.start))) + 1 : colonsInside(target);
    dragged = null;
    for (const old of host.querySelectorAll(".drop-inside")) old.classList.remove("drop-inside");
    moveTo(el, at, colons);
  });

  // --- R15.4 the insert menu: from a + (a new block) or from "/" typed in an empty block (it becomes the choice) --

  let menu = null; // {el, items, index, pick(item), slash}

  function closeMenu() {
    menu?.el.remove();
    menu = null;
  }

  function showMenu(anchor, items, pick, { slash = false, label = "Insert a block" } = {}) {
    closeMenu();
    if (!items.length) return;
    const el = document.createElement("div");
    el.className = "insert-menu";
    el.setAttribute("role", "listbox");
    el.setAttribute("aria-label", label);
    menu = { el, items, index: 0, pick, slash };
    items.forEach((item, i) => {
      const option = document.createElement("button");
      option.type = "button";
      option.setAttribute("role", "option");
      option.textContent = item.label;
      option.addEventListener("mousedown", (e) => e.preventDefault()); // a text box keeps the focus
      option.addEventListener("click", (e) => {
        e.stopPropagation();
        const chosen = menu;
        closeMenu();
        chosen.pick(item);
      });
      option.addEventListener("keydown", (e) => menuKey(e));
      el.append(option);
      if (i === 0) option.setAttribute("aria-selected", "true");
    });
    anchor.after(el);
    if (!slash) el.firstElementChild.focus();
    el.scrollIntoView({ block: "nearest" });
  }

  function moveMenu(step) {
    const options = [...menu.el.querySelectorAll('[role="option"]')]; // R17.5: the citation picker has a footer
    options[menu.index].removeAttribute("aria-selected");
    menu.index = (menu.index + step + options.length) % options.length;
    options[menu.index].setAttribute("aria-selected", "true");
    if (!menu.slash) options[menu.index].focus();
    options[menu.index].scrollIntoView({ block: "nearest" });
  }

  /** Keys in the menu (or in the text box, while a "/" menu is open). True when the key was the menu's. */
  function menuKey(e) {
    if (!menu) return false;
    if (e.key === "ArrowDown" || e.key === "ArrowUp") moveMenu(e.key === "ArrowDown" ? 1 : -1);
    else if (e.key === "Enter" || (e.key === "Tab" && menu.slash)) {
      const chosen = menu;
      closeMenu();
      chosen.pick(chosen.items[chosen.index]);
    } else if (e.key === "Escape") {
      const back = menu.slash ? null : host;
      closeMenu();
      back?.focus();
    } else {
      return false;
    }
    e.preventDefault();
    e.stopPropagation();
    return true;
  }

  /** The menus that follow typing: "/" alone (insert), "[[" before the cursor (link). */
  function liveMenus() {
    if (!active) return;
    const t = active.input;
    const before = t.value.slice(0, t.selectionStart);
    const link = t.selectionStart === t.selectionEnd && /\[\[([^\]\n|#]{0,80})$/.exec(before);
    const cite = t.selectionStart === t.selectionEnd && /\[@([^\]\n\[]{0,80})$/.exec(before); // R17.5
    const brace = t.selectionStart === t.selectionEnd && /(?<!\\)\{\{[ \t]*([A-Za-z0-9_.]{0,80})$/.exec(before); // R19.2
    if (link) linkMenu({ query: link[1], from: t.selectionStart - link[0].length });
    else if (cite) citeMenu({ query: cite[1], from: t.selectionStart - cite[0].length });
    else if (brace) variableMenu({ query: brace[1], from: t.selectionStart - brace[0].length });
    else if (!dollars()) slash();
  }

  /** R15.7 the link menu: the project's documents (filtered by `query`), and with Cmd+K a web address. A pick
   *  replaces `from`..cursor (the "[[" typed) or the selection with the link. */
  let linkRequest = 0;
  async function linkMenu({ query = "", from = null, web = false } = {}) {
    if (!active) return;
    const box = active;
    const mine = ++linkRequest;
    let entries = [];
    try {
      entries = (await tree()).entries;
    } catch {
      entries = [];
    }
    if (mine !== linkRequest || active !== box) return;
    const doc = host.dataset.shown || "";
    const q = query.toLowerCase();
    const items = entries.filter((e) => (e.kind === "doc" || e.kind === "package") && e.path !== doc
      && e.path.toLowerCase().includes(q)).slice(0, 50).map((e) => ({ label: e.path, path: e.path }));
    if (web) items.unshift({ label: "Web address…", web: true });
    if (!items.length) {
      if (menu?.slash) closeMenu();
      return;
    }
    const t = box.input;
    const start = from ?? t.selectionStart;
    const end = t.selectionEnd;
    const label = from === null ? t.value.slice(start, end) : "";
    const embed = from !== null && from > 0 && t.value[from - 1] === "!"; // R17.6: "![[": a document, then a heading
    showMenu(t, items, (item) => {
      if (active !== box) return;
      t.focus();
      t.setSelectionRange(start, end);
      if (item.web) {
        link(t);
      } else if (embed) {
        headingMenu(box, item.path, relativePath(doc, item.path), start, t.selectionEnd);
        return;
      } else {
        const rel = relativePath(doc, item.path);
        rangeText(t, `[[${rel}${label ? `|${label}` : ""}]]`, start, end, "end");
      }
      typed();
    }, { slash: true, label: embed ? "Embed" : "Link to" });
  }

  /** R17.2: "$$" typed alone in a text box: the box goes and a display formula is made in the side editor. */
  function dollars() {
    if (!active || active.input.value.trim() !== "$$") return false;
    active.input.value = "";
    typed();
    const after = closeText();
    openSide(null, { kind: "maths", info: "", body: "" }, { after });
    return true;
  }

  /** R17.6: the headings of document `path` (and "Whole document"); a pick writes `[[rel#Heading]]` over
   *  `from`..`to` (after the "!" typed). */
  async function headingMenu(box, path, rel, from, to) {
    let answer;
    try {
      answer = await embedded(path, null, draftOf(path));
    } catch (err) {
      onNote(`Cannot read ${path}: ${err.message}`);
      return;
    }
    if (active !== box) return;
    const items = [{ label: "Whole document", heading: null },
      ...answer.headings.map((h) => ({ label: `${"  ".repeat(h.level - 1)}${h.title}`, heading: h.title }))];
    const t = box.input;
    showMenu(t, items, (item) => {
      if (active !== box) return;
      t.focus();
      let end = Math.max(to, t.selectionEnd);
      if (t.value.slice(end, end + 2) === "]]") end += 2;
      rangeText(t, `[[${rel}${item.heading ? `#${item.heading}` : ""}]]`, from, end, "end");
      typed();
    }, { slash: true, label: "Embed which part" });
  }

  /** R17.6: an embed's card: what it shows (read-only, from the embedded document), Open, Change heading and
   *  Unembed. Filled when the embedded text arrives. */
  function embedCard(el, target) {
    const { file, heading } = embedTarget(target);
    const doc = host.dataset.shown || pendingPath || "";
    const path = resolvePath(doc, file);
    const card = document.createElement("div");
    card.className = "embed-card";
    const head = document.createElement("div");
    head.className = "embed-head";
    const what = document.createElement("span");
    what.className = "embed-title";
    what.textContent = `Embedded: ${file}${heading ? ` › ${heading}` : ""}`;
    head.append(what);
    const body = document.createElement("div");
    body.className = "embed-body";
    body.textContent = "Loading…";
    card.append(head, body);
    el.append(card);
    let answer = null;
    const button = (label, name, act) => {
      const b = document.createElement("button");
      b.type = "button";
      b.textContent = label;
      b.title = name;
      b.setAttribute("aria-label", name);
      b.addEventListener("click", (e) => {
        e.stopPropagation();
        act(b);
      });
      b.addEventListener("dblclick", (e) => e.stopPropagation());
      head.append(b);
      return b;
    };
    button("Open", "Open the embedded document", () => {
      if (!path) return;
      const anchor = document.createElement("a");
      const slug = answer?.headings.find((h) => h.title === heading)?.anchor;
      anchor.setAttribute("href", `/view/${encodeURIComponent(path)}${slug ? `#${slug}` : ""}`);
      onFollow(anchor);
    });
    button("Change heading", "Embed another heading of this document", (b) => {
      if (!answer || !writable()) return;
      const items = [{ label: "Whole document", heading: null },
        ...answer.headings.map((h) => ({ label: `${"  ".repeat(h.level - 1)}${h.title}`, heading: h.title }))];
      select(el, { scroll: false });
      showMenu(b, items, (item) => {
        edit(int(el.dataset.start), int(el.dataset.end), [`![[${file}${item.heading ? `#${item.heading}` : ""}]]`],
          int(el.dataset.start));
      }, { label: "Embed which part" });
    });
    button("Delete", "Delete this embed", () => { // R17.12
      if (writable()) remove(el);
    });
    button("Unembed", "Put the embedded text here instead (a copy)", () => {
      if (!answer || answer.text === null || !writable()) return;
      edit(int(el.dataset.start), int(el.dataset.end), answer.text.split("\n"), int(el.dataset.start));
      onNote(folderOf(path || "") === folderOf(doc) ? `Copied in from ${path}`
        : `Copied in from ${path}: its links and images are still written relative to ${folderOf(path || "") || "the project's folder"}`);
    });
    if (!path) {
      body.textContent = `${file} is outside the project`;
      card.classList.add("missing");
      return;
    }
    embedded(path, heading, draftOf(path)).then((got) => { // R17.13: unsaved edits of it, as the preview has them
      answer = got;
      if (got.problem || got.html === null) {
        body.textContent = got.problem ? got.problem.message : "Nothing to show";
        card.classList.add("missing");
        return;
      }
      body.innerHTML = got.html; // rendered and sanitised by the server, as every block
      typesetMaths(body);
    }).catch((err) => {
      body.textContent = `Cannot show it: ${err.message}`;
      card.classList.add("missing");
    });
  }

  /** R17.6: a [[toc]] block lists the headings of this file (the document adds imported ones when it is compiled). */
  function fillTocs() {
    const tocs = host.querySelectorAll(".kind-toc .toc-list");
    if (!tocs.length) return;
    const heads = [...host.querySelectorAll(".kind-heading")].map((el) => el.querySelector("h1, h2, h3, h4, h5, h6"))
      .filter(Boolean);
    for (const list of tocs) {
      list.replaceChildren();
      for (const h of heads) {
        const li = document.createElement("li");
        li.textContent = h.textContent.trim();
        li.dataset.level = h.tagName.slice(1);
        li.style.marginLeft = `${(parseInt(h.tagName.slice(1), 10) - 1) * 1.1}em`; // CSSOM, which the CSP allows
        list.append(li);
      }
      if (!heads.length) {
        const li = document.createElement("li");
        li.textContent = "No headings yet";
        list.append(li);
      }
    }
  }

  /** R19.2 the {{ picker: a pick replaces `from`..cursor (and a "}}" right after it) with `{{name}}`. "New
   *  variable" inserts it too and opens "Add variable" with the name filled in. */
  function variableMenu({ query = "", from }) {
    if (!active) return;
    const box = active;
    const items = variableItems(values(), query);
    if (!items.length) {
      if (menu?.slash) closeMenu();
      onNote(`No variable matches "${query}"`);
      return;
    }
    const t = box.input;
    showMenu(t, items, (item) => {
      if (active !== box) return;
      t.focus();
      let end = t.selectionEnd;
      if (t.value.slice(end, end + 2) === "}}") end += 2;
      rangeText(t, `{{${item.name}}}`, from, end, "end");
      typed();
      if (item.create) onNewVariable(item.name);
    }, { slash: true, label: "Insert a variable" });
  }

  /** R17.5 the citation picker: the document's bibliography filtered by what follows "[@" (`query`; after a comma,
   *  the locator), and a locator field. A pick replaces `from`..cursor (and a "]" right after it) with the citation. */
  let citeRequest = 0;
  let citeCache = null; // {key: the text it was read for, answer}
  async function citeEntries() {
    const path = host.dataset.shown || "";
    const text = allLines().join("\n");
    const end = text.startsWith("---") ? text.indexOf("\n---", 3) : -1;
    const key = `${path}\n${end > 0 ? text.slice(0, end) : ""}`; // only the front matter can change it here
    if (citeCache?.key === key) return citeCache.answer;
    const answer = await bibliography(path, text);
    citeCache = { key, answer };
    return answer;
  }

  async function citeMenu({ query = "", from = null } = {}) {
    if (!active) return;
    const box = active;
    const mine = ++citeRequest;
    let answer;
    try {
      answer = await citeEntries();
    } catch (err) {
      answer = { entries: [], problem: { message: err.message } };
    }
    if (mine !== citeRequest || active !== box) return;
    const [search, ...rest] = query.split(",");
    const locator = rest.join(",").trim();
    const entries = citeMatches(answer.entries, search);
    if (!entries.length) {
      if (menu?.slash) closeMenu();
      if (answer.problem) onNote(`Cannot read the bibliography: ${answer.problem.message}`);
      else if (!answer.entries.length) onNote("This document has no bibliography: add bibliography: refs.bib (or a CSL JSON file) to its front matter");
      else onNote(`No entry in the bibliography matches "${search.trim()}"`);
      return;
    }
    const t = box.input;
    const start = from ?? t.selectionStart;
    const pick = (entry, loc) => {
      if (active !== box) return;
      t.focus();
      let end = t.selectionEnd;
      if (t.value[end] === "]") end += 1; // the "]" the menu's "[@§]" came with
      rangeText(t, citation(entry.key, loc), start, end, "end");
      typed();
    };
    const keep = menu?.el?.classList.contains("cite-menu") ? menu.el.querySelector(".cite-locator") : null;
    const typedLocator = keep && keep === document.activeElement ? keep.value : null;
    showMenu(t, entries.map((e) => ({ label: citeLabel(e), entry: e })),
      (item) => pick(item.entry, field.value), { slash: true, label: "Cite" });
    menu.el.classList.add("cite-menu");
    const foot = document.createElement("label");
    foot.className = "cite-foot";
    foot.textContent = "Locator ";
    const field = document.createElement("input");
    field.type = "text";
    field.className = "cite-locator";
    field.maxLength = 200;
    field.placeholder = "p. 12";
    field.value = typedLocator ?? locator;
    field.setAttribute("aria-label", "Locator (page, chapter…)");
    field.addEventListener("keydown", (e) => {
      if (e.key === "Enter") {
        e.preventDefault();
        e.stopPropagation();
        const chosen = menu;
        closeMenu();
        chosen?.pick(chosen.items[chosen.index]);
      } else if (e.key === "Escape") {
        e.preventDefault();
        e.stopPropagation();
        closeMenu();
        t.focus();
      } else if (e.key === "ArrowDown" || e.key === "ArrowUp") {
        e.preventDefault();
        moveMenu(e.key === "ArrowDown" ? 1 : -1);
      }
    });
    field.addEventListener("blur", () => {
      setTimeout(() => {
        if (active === box && !box.el.contains(document.activeElement)
          && !(menu && menu.el.contains(document.activeElement))) closeText();
      }, 0);
    });
    foot.append(field);
    menu.el.append(foot);
  }

  /** R17.5: citations on the surface: `[@key...]` in rendered text becomes a mark that names its entry, or says that
   *  the key is not in the bibliography (compiling the document then fails with mdq's own problem). */
  async function markCitations(path, text) {
    if (!text.includes("[@")) return;
    let answer;
    try {
      answer = await citeEntries();
    } catch {
      return;
    }
    if (host.dataset.shown !== path) return;
    const known = new Map(answer.entries.map((e) => [e.key, e]));
    const walker = document.createTreeWalker(host, NodeFilter.SHOW_TEXT, {
      acceptNode: (node) => (node.parentElement?.closest("code, pre, .mdq-math, .katex, .cite, textarea, .typing")
        ? NodeFilter.FILTER_REJECT : NodeFilter.FILTER_ACCEPT),
    });
    const found = [];
    for (let node = walker.nextNode(); node; node = walker.nextNode()) if (node.data.includes("[@")) found.push(node);
    for (const node of found) {
      const parts = [];
      let last = 0;
      for (const m of node.data.matchAll(CITE)) {
        parts.push(document.createTextNode(node.data.slice(last, m.index)));
        const mark = document.createElement("span");
        const entry = known.get(m[1]);
        mark.className = entry ? "cite" : "cite unknown";
        mark.textContent = m[0];
        mark.title = entry ? citeLabel(entry) : answer.problem
          ? `Bibliography problem: ${answer.problem.message}` : `@${m[1]} is not in the bibliography`;
        parts.push(mark);
        last = m.index + m[0].length;
      }
      if (!parts.length) continue;
      parts.push(document.createTextNode(node.data.slice(last)));
      node.replaceWith(...parts);
    }
  }

  /** "/" typed alone in a text box (maybe with a word after it): the menu, filtered by the word. */
  function slash() {
    const m = active && /^\/([\w ]{0,20})$/.exec(active.input.value);
    if (!m) {
      if (menu?.slash) closeMenu();
      return;
    }
    const box = active;
    showMenu(box.input, matching(m[1]), (item) => {
      if (active !== box) return;
      const shape = sideKind(item.text.replace("§", "").split("\n"));
      if (shape) { // R17.1: the "/..." typed goes, the block is made in the side editor
        box.input.value = "";
        typed();
        const after = closeText();
        openSide(null, shape, { after });
        return;
      }
      const text = deepen(item.text, colonsInside(box.el)); // R16.3: inside a container, longer fences
      const caret = text.indexOf("§");
      box.input.value = text.replace("§", "");
      const at = caret < 0 ? box.input.value.length : caret;
      box.input.setSelectionRange(at, at);
      typed();
      box.input.focus();
      framed(item.text); // R16.10
    }, { slash: true });
  }

  /** The + of a block (or of the end of the surface): the menu, then a new block after it. */
  function addButton(after) {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "block-add";
    button.textContent = "+";
    button.title = "Insert a block below";
    button.setAttribute("aria-label", "Insert a block below");
    button.addEventListener("click", (e) => {
      e.stopPropagation();
      const block = button.closest("[data-mdq-block]");
      const line = after ?? (block ? int(block.dataset.end) : lastLine());
      if (!writable()) return;
      showMenu(block || button, INSERTS, (item) => openNew(after === null ? lastLine() : line,
        block || null, item.text === "---" && line === 0 ? "***" : item.text)); // "---" first would start front matter
    });
    return button;
  }

  /** R16.9: a button that adds a block INSIDE container `el`: at its end (`top` false: shown as "+ Add here" at the
   *  bottom of its body), or at its top (the + beside a column's label). Empty columns are typed in this way. */
  function insideButton(el, top) {
    const button = document.createElement("button");
    button.type = "button";
    button.className = top ? "block-add" : "block-add inside-add";
    button.textContent = top ? "+" : "+ Add here";
    const where = el.dataset.name === "column" ? "this column" : "this box";
    button.title = top ? `Add a block at the top of ${where}` : `Add a block in ${where}`;
    button.setAttribute("aria-label", button.title);
    button.addEventListener("click", (e) => {
      e.stopPropagation();
      if (!writable()) return;
      const body = el.querySelector(":scope > .container-body");
      const first = body?.querySelector(":scope > [data-mdq-block]");
      const after = top ? int(el.dataset.start) : int(el.dataset.end) - 1;
      const into = top ? first || body?.querySelector(":scope > .container-end") : button.parentElement;
      showMenu(button, INSERTS, (item) => openNew(after, null, item.text, { into }));
    });
    return button;
  }

  function textKey(e) {
    const t = e.currentTarget;
    const mod = e.metaKey || e.ctrlKey;
    const key = e.key.toLowerCase();
    if (menu?.slash && menuKey(e)) return; // R15.4: the "/" menu's keys
    if (e.key === "Escape" || (mod && e.key === "Enter")) {
      e.preventDefault();
      e.stopPropagation();
      closeText();
      host.focus();
      return;
    }
    if (mod && !e.altKey && !e.shiftKey && key === "k") {
      e.preventDefault(); // R15.7: the link menu (a document of the project, or a web address)
      linkMenu({ web: true });
      return;
    }
    if (mod && !e.altKey && e.shiftKey && (key === "h" || e.code === "KeyH")) { // R16.2 (R16.7: by key position too)
      e.preventDefault();
      const refused = highlight(t);
      if (refused) onNote(refused);
      else typed();
      return;
    }
    const shortcut = mod && !e.altKey && !e.shiftKey ? SHORTCUTS[key] : undefined;
    let done = false;
    if (shortcut) {
      shortcut(t);
      done = true;
    } else if (!mod && !e.altKey && !e.shiftKey && e.key === "Enter") {
      done = continueLine(t);
    } else if (!mod && !e.altKey && e.key === "Tab") {
      done = nestInBox(t, e.shiftKey ? -1 : 1); // R15.5; elsewhere Tab moves the focus as usual
    }
    if (done) {
      e.preventDefault();
      typed();
    }
  }

  /** R15.5: Tab in the text box on a list line: that line nested (or taken out), from the lines above it. */
  function nestInBox(t, dir) {
    const v = t.value;
    const from = v.lastIndexOf("\n", t.selectionStart - 1) + 1;
    let to = v.indexOf("\n", from);
    if (to < 0) to = v.length;
    const line = v.slice(from, to);
    const above = v.slice(0, Math.max(0, from - 1)).split("\n").reverse().filter(() => from > 0);
    for (let n = (active?.start ?? 1) - 1; n >= 1 && above.length < 200; n--) above.push(editor.line(n));
    const indent = nestedIndent(line, above, dir);
    if (indent === null) return contentColumn(line) !== null; // a list line keeps Tab even when it cannot move
    const caret = t.selectionStart - from;
    const now = indentOf(line);
    rangeText(t, " ".repeat(indent) + line.slice(now), from, to, "end");
    const at = from + Math.max(indent, caret + indent - now);
    t.setSelectionRange(at, at);
    return true;
  }

  /** Show the block typed in rendered again (the blocks are redrawn from the editor's text). An emptied block is
   *  removed. Returns the line a block put in its place would go after (R17.1), or null. */
  function closeText({ redraw = true } = {}) {
    if (!active) return null;
    const { el, input, start, end, after, notes: active0notes } = active;
    active = null;
    if (menu?.slash) closeMenu();
    if (start === null) { // a new block never typed in: nothing was added
      el.remove();
      if (redraw) onChanged();
      return after;
    }
    let place = end;
    if (input.value.trim() === "" && editor.lineCount() >= end) {
      let from = start;
      let to = end;
      if (to < editor.lineCount() && blank(editor.line(to + 1))) to += 1;
      else if (from > 1 && blank(editor.line(from - 1))) from -= 1;
      editor.replaceLines(from, to, []);
      place = from - 1;
    }
    selectedLine = start;
    offerOrphans(active0notes); // R17.4
    if (redraw) onChanged();
    return place;
  }

  function all() {
    return [...host.querySelectorAll("[data-mdq-block]")];
  }

  function selected() {
    return host.querySelector("[data-mdq-block].selected");
  }

  function select(el, { scroll = true } = {}) {
    for (const old of host.querySelectorAll("[data-mdq-block].selected")) {
      old.classList.remove("selected");
      old.removeAttribute("aria-selected");
    }
    selectedLine = el ? int(el.dataset.start) : null;
    if (!el) return;
    el.classList.add("selected");
    el.setAttribute("aria-selected", "true");
    if (scroll) el.scrollIntoView({ block: "nearest" });
  }

  /** After a redraw: the block at the selected line, or the next one (the one that moved up), or the last. */
  function reselect() {
    if (selectedLine === null) return;
    const blocks = all();
    const at = blocks.find((b) => int(b.dataset.start) >= selectedLine) || blocks[blocks.length - 1] || null;
    select(at, { scroll: false });
  }

  function edit(from, to, lines, line) {
    if (!editor || !editor.replaceLines(from, to, lines)) {
      onNote("This file is read-only: it cannot be changed here");
      return;
    }
    selectedLine = line;
    onChanged();
  }

  /** Remove the block, with one blank line beside it (so the blocks around it stay one blank line apart). */
  function remove(el) {
    const before = footnoteRefs(allLines().join("\n")); // R17.4
    let from = int(el.dataset.start);
    let to = int(el.dataset.end);
    if (to < editor.lineCount() && blank(editor.line(to + 1))) to += 1;
    else if (from > 1 && blank(editor.line(from - 1))) from -= 1;
    edit(from, to, [], from);
    offerOrphans(before);
  }

  /** A copy of the block right after it (after a blank line, unless it is in a run of lines like a list). */
  function duplicate(el) {
    const from = int(el.dataset.start);
    const to = int(el.dataset.end);
    const lines = [];
    for (let n = from; n <= to; n++) lines.push(editor.line(n));
    const tight = to < editor.lineCount() && !blank(editor.line(to + 1));
    edit(to + 1, to, tight ? lines : ["", ...lines], tight ? to + 1 : to + 2);
  }

  host.addEventListener("click", (e) => {
    const target = e.target instanceof Element ? e.target : null;
    if (menu && !menu.slash && !(target && menu.el.contains(target))) closeMenu(); // R15.4: a click elsewhere
    if (active && target && active.el.contains(target)) return; // in the text box or its toolbar
    if (target?.matches("input.task-list-item-checkbox")) return; // R15.5: ticked (its change event)
    if (target?.matches("input.cell-input")) return; // R15.6: typing in a cell
    const ref = target?.closest(".fn-ref"); // R17.4: a footnote number shows its note
    if (ref && host.contains(ref) && !(active && active.el.contains(ref))) {
      showNote(ref.dataset.fn, ref);
      return;
    }
    if (popover) closePopover();
    const cell = target?.closest(".kind-table td, .kind-table th");
    if (cell && host.contains(cell)) { // R15.6: a click picks the cell
      const table = cell.closest("[data-mdq-block]");
      if (!table.classList.contains("selected")) select(table, { scroll: false });
      pickCell(table, cell);
      return;
    }
    const anchor = target?.closest("a[href]");
    if (anchor) {
      e.preventDefault(); // a click selects the block; Cmd+click follows the link (R15.7)
      if (e.metaKey || e.ctrlKey) {
        onFollow(anchor);
        return;
      }
    }
    const el = target?.closest("[data-mdq-block]");
    if (!el || !host.contains(el)) return;
    if (el.classList.contains("selected") && !target.closest("a[href]")) openText(el); // R15.3: a second click
    else select(el, { scroll: false });
  });

  // A press in the block being typed in, beside its text box (its padding, the toolbar's gaps): the box keeps the
  // focus, so the block does not close under the second click of a double click.
  host.addEventListener("mousedown", (e) => {
    const target = e.target instanceof Element ? e.target : null;
    if (active && target && active.el.contains(target) && target !== active.input && !target.closest("button")) {
      e.preventDefault();
      active.input.focus();
    }
  });

  host.addEventListener("dblclick", (e) => {
    const cell = e.target instanceof Element ? e.target.closest(".kind-table td, .kind-table th") : null;
    if (cell && host.contains(cell) && !e.target.matches("input")) { // R15.6: type in the cell
      typeInCell(cell.closest("[data-mdq-block]"));
      return;
    }
    const el = e.target instanceof Element ? e.target.closest("[data-mdq-block]") : null;
    if (el && host.contains(el) && !(active && active.el.contains(el))) openText(el);
  });

  host.addEventListener("keydown", (e) => {
    if (active && e.target instanceof Node && active.el.contains(e.target)) return; // typed in the text box
    const ref = e.target instanceof Element ? e.target.closest(".fn-ref") : null;
    if (ref && (e.key === "Enter" || e.key === " ")) { // R17.4: a footnote number, from the keyboard
      e.preventDefault();
      showNote(ref.dataset.fn, ref);
      return;
    }
    const mod = e.metaKey || e.ctrlKey;
    const el = selected();
    const blocks = all();
    if (!mod && !e.altKey && (e.key === "ArrowDown" || e.key === "ArrowUp")) {
      e.preventDefault();
      const i = blocks.indexOf(el);
      const next = e.key === "ArrowDown" ? blocks[Math.min(blocks.length - 1, i + 1)] : blocks[Math.max(0, i - 1)];
      select(next || null);
    } else if (!mod && e.altKey && e.shiftKey && (e.key === "ArrowUp" || e.key === "ArrowDown") && el && editor) {
      e.preventDefault(); // R15.5
      moveBy(el, e.key === "ArrowUp" ? -1 : 1);
    } else if (!mod && !e.altKey && e.key === "Tab" && el && editor && contentColumn(editor.line(int(el.dataset.start))) !== null) {
      e.preventDefault(); // R15.5: nest a list item (Tab elsewhere moves the focus)
      nest(el, e.shiftKey ? -1 : 1);
    } else if (!mod && !e.altKey && (e.key === "Delete" || e.key === "Backspace") && el && editor) {
      e.preventDefault();
      remove(el);
    } else if (mod && !e.altKey && e.shiftKey && (e.key.toLowerCase() === "h" || e.code === "KeyH") && el) {
      e.preventDefault(); // R16.7: highlight needs words: say how
      onNote("To highlight, double-click the block, select words, then press Cmd+Shift+H (or the == button)");
    } else if (mod && !e.altKey && !e.shiftKey && e.key.toLowerCase() === "d" && el && editor) {
      e.preventDefault(); // not the browser's bookmark shortcut
      duplicate(el);
    } else if (!mod && !e.altKey && e.key === "Enter" && el) {
      e.preventDefault();
      if (el.classList.contains("kind-table") && cellAt && cellAt.line === int(el.dataset.start)) typeInCell(el);
      else openText(el); // R15.3
    } else if (e.key === "Escape" && el) {
      e.stopPropagation();
      select(null);
    }
  });

  function blockElement(block) {
    const el = document.createElement("div");
    el.className = `mdqr-block kind-${block.kind.replace(/[^a-z_]/g, "")}`;
    el.dataset.mdqBlock = String(block.id);
    el.dataset.start = String(block.start_line);
    el.dataset.end = String(block.end_line);
    if (block.indent > 0 && block.kind !== "front_matter") { // R15.5: a nested list item, drawn under its parent
      el.dataset.indent = String(block.indent);
      el.style.marginLeft = `${Math.min(block.indent, 24) * 0.6}em`; // CSSOM, which the CSP allows
    }
    if (block.kind === "front_matter") {
      const pre = document.createElement("pre");
      pre.className = "front-matter";
      pre.textContent = block.source; // text, never HTML
      el.title = "Front matter (the document's metadata)";
      el.append(pre);
    } else if (block.kind === "container") {
      const label = document.createElement("div");
      label.className = "container-label";
      const name = document.createElement("span");
      name.className = "container-name";
      name.textContent = `:::${block.name || ""}`;
      label.append(name);
      const body = document.createElement("div");
      body.className = "container-body";
      el.append(label, body);
    } else if (block.kind === "embed") { // R17.6
      embedCard(el, block.name || "");
    } else if (block.kind === "toc") {
      const card = document.createElement("div");
      card.className = "toc-card";
      const head = document.createElement("div");
      head.className = "embed-head"; // R17.12: a title and a Delete button, as an embed's card
      const title = document.createElement("strong");
      title.textContent = "Table of contents";
      const drop = document.createElement("button");
      drop.type = "button";
      drop.textContent = "Delete";
      drop.title = "Delete this table of contents";
      drop.setAttribute("aria-label", "Delete this table of contents");
      drop.addEventListener("click", (e) => {
        e.stopPropagation();
        if (writable()) remove(el);
      });
      drop.addEventListener("dblclick", (e) => e.stopPropagation());
      head.append(title, drop);
      const list = document.createElement("ul");
      list.className = "toc-list";
      card.append(head, list);
      el.append(card);
    } else if (block.kind === "footnote") { // R17.4: footnote notes, each with its id
      for (const note of block.notes || []) {
        const row = document.createElement("div");
        row.className = "fn-note";
        row.dataset.fn = note.id;
        row.dataset.start = String(note.start_line);
        row.dataset.end = String(note.end_line);
        const label = document.createElement("span");
        label.className = "fn-label";
        label.textContent = note.id;
        const text = document.createElement("div");
        text.className = "fn-text";
        text.innerHTML = note.html; // sanitised by the server, as every block's HTML
        markRefs(text);
        row.append(label, text);
        el.append(row);
      }
      el.title = "Footnote notes";
    } else {
      el.innerHTML = block.html; // sanitised by the server (nh3); the page's CSP forbids inline scripts besides
      markRefs(el); // R17.4
      if (block.kind === "paragraph" && el.firstElementChild?.tagName === "TABLE" && el.children.length === 1) {
        el.classList.add("kind-table"); // R15.6
        el.prepend(tableBar());
      }
      if (block.kind === "heading") { // R16.5: the section bar, and its section shown while hovered
        el.prepend(sectionBar());
        el.addEventListener("mouseenter", () => showSection(el, true));
        el.addEventListener("mouseleave", () => showSection(el, false));
      }
      if (block.kind === "callout") { // R16.1
        el.dataset.type = block.name || "NOTE";
        el.prepend(calloutBar(el.dataset.type));
      }
    }
    if (block.kind === "container") { // R16.9: a column's + adds at its top; other containers' + adds below them
      el.dataset.name = block.name || "";
      el.querySelector(".container-label").append(handle(), block.name === "column" ? insideButton(el, true) : addButton());
    }
    if (block.kind === "container" && block.name === "details") toggleFrame(el, block); // R16.3
    if (block.kind === "container") el.dataset.name = block.name || "";
    if (block.kind === "container" && block.name === "columns") el.querySelector(".container-label").append(columnsBar());
    if (block.kind === "container" && block.name === "column") el.querySelector(".container-label").append(columnBar());
    else if (block.kind === "front_matter") el.append(addButton());
    else el.append(handle(), addButton());
    el.querySelectorAll("input.task-list-item-checkbox").forEach((box, i) => { // R15.5: ticked here
      box.disabled = false;
      box.setAttribute("aria-label", box.checked ? "Done: untick" : "To do: tick");
      box.addEventListener("change", () => tick(el, i));
    });
    return el;
  }

  async function show(path, text, mode) {
    const mine = ++request;
    if (!hasBlocks(path)) return "only documents are shown as blocks: this file is edited as source";
    if (active) return null; // R15.3: typing in a block; it is redrawn when the text box closes
    // R16.5: typing in a table cell or a toggle's title: redrawn when it is kept (a redraw would drop the field)
    if (host.querySelector("input.cell-input, input.toggle-title:focus")) return null;
    let answer;
    try {
      answer = await blocks(path, text, mode === "plain" ? "plain" : "rich");
    } catch (err) {
      if (mine !== request) return undefined;
      return `cannot show it as blocks: ${err.message}`;
    }
    if (mine !== request) return undefined; // a newer text is on its way
    if (active) return null; // typing started while it was on its way
    if (host.querySelector("input.cell-input, input.toggle-title:focus")) return null; // R16.5: as above
    if (answer.problem) return `cannot show it as blocks (${answer.problem.message}): it is edited as source`;
    const made = new Map();
    pendingPath = path; // R17.6: embeds resolve their targets from the document being drawn
    const fragment = document.createDocumentFragment();
    for (const block of answer.blocks) {
      const el = blockElement(block);
      made.set(block.id, el);
      const parent = block.parent === null ? null : made.get(block.parent);
      (parent ? parent.querySelector(":scope > .container-body") || parent : fragment).append(el);
    }
    for (const el of made.values()) { // R16.9: every container but a columns one can be added to from inside
      if (!el.classList.contains("kind-container") || el.dataset.name === "columns") continue;
      const body = el.querySelector(":scope > .container-body");
      if (!body) continue;
      const end = document.createElement("div");
      end.className = "container-end";
      end.append(insideButton(el, false));
      body.append(end);
      if (!body.querySelector(":scope > [data-mdq-block]")) el.classList.add("container-empty");
    }
    if (!answer.blocks.length) {
      const empty = document.createElement("p");
      empty.className = "blocks-empty";
      empty.textContent = "Empty document";
      fragment.append(empty);
    }
    if (answer.blocks.length) fragment.prepend(pageBar()); // R16.5
    const end = document.createElement("div"); // R15.4: a block at the end of the document
    end.className = "blocks-end";
    const add = addButton(null);
    add.textContent = "+ Add a block";
    add.title = "Add a block at the end";
    add.setAttribute("aria-label", "Add a block at the end");
    end.append(add);
    fragment.append(end);
    const scroll = host.scrollTop;
    closeMenu();
    host.replaceChildren(fragment);
    host.scrollTop = scroll;
    reselect();
    showCell(); // R15.6
    typeInFramed(); // R16.10
    fillTocs(); // R17.6
    delete host.dataset.rich;
    if (mode !== "plain") enhance(host); // maths and diagrams, as in the document view
    host.dataset.shown = path;
    markCitations(path, text); // R17.5
    return null;
  }

  return {
    show,
    /** R15.2: the selected block's element, or null. */
    selected,
    /** Forget the shown blocks (an answer still on its way is dropped). */
    /** R15.3: is a block being typed in? */
    typing: () => active !== null,
    clear() {
      request++;
      side.close(); // R17.1
      closePopover(); // R17.4
      closeOffer();
      selectedLine = null;
      active = null;
      menu = null;
      cellAt = null;
      host.replaceChildren();
      delete host.dataset.shown;
    },
  };
}
