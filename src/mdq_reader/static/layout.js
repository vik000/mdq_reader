// R16 Layout blocks: the text changes behind the layout tools of the block surface. Each function takes a block's
// (or the file's) lines and gives the new lines, or {error} when the change cannot be made; blocks.js makes the
// result one change of the source editor (one undo step). Nothing here parses Markdown: where blocks, containers and
// sections are comes from mdq's outline (the blocks the server sent), and these only rewrite the lines.

// --- R16.1 callouts ---------------------------------------------------------------------------------------------

export const CALLOUT_TYPES = ["NOTE", "TIP", "IMPORTANT", "WARNING", "CAUTION"];

// The marker line of a callout (alone on its line, as GitHub's alerts and markdown-it want it)
const MARKER = /^( {0,3}> ?)\[!([A-Za-z]+)\]([ \t]*)$/;
// The quote mark of a line inside a quote ("> ", or ">" alone)
const QUOTE = /^ {0,3}> ?/;
// A container fence line (spec 6: three or more colons at column zero)
const FENCE = /^(:{3,})/;

/** "NOTE" -> "Note" */
export function typeLabel(type) {
  return type.charAt(0) + type.slice(1).toLowerCase();
}

/** The callout's type ("NOTE"...), or null when `lines` is not a callout. */
export function calloutTypeOf(lines) {
  const m = MARKER.exec(lines[0] ?? "");
  return m && CALLOUT_TYPES.includes(m[2].toUpperCase()) ? m[2].toUpperCase() : null;
}

/** The callout with another type: only the marker changes. */
export function setCalloutType(lines, type) {
  const m = MARKER.exec(lines[0] ?? "");
  if (!m || !CALLOUT_TYPES.includes(type)) return { error: "This is not a callout" };
  return [`${m[1]}[!${type}]${m[3]}`, ...lines.slice(1)];
}

/** The callout as a plain quote: the marker line goes, the body stays byte for byte. */
export function calloutToQuote(lines) {
  if (!calloutTypeOf(lines)) return { error: "This is not a callout" };
  return lines.length > 1 ? lines.slice(1) : [">"];
}

/** Without its quote marks: the body of a quote as the lines it holds. */
function unquote(lines) {
  return lines.map((line) => line.replace(QUOTE, ""));
}

/** The callout as a toggle (`:::details`, titled with its type), its body taken out of the quote. `colons`: the
 *  length of the new fence (more than the container it is in). */
export function calloutToToggle(lines, colons = 3) {
  const type = calloutTypeOf(lines);
  if (!type) return { error: "This is not a callout" };
  const body = unquote(lines.slice(1));
  if (body.some((line) => FENCE.test(line))) {
    return { error: "This callout has lines starting with ::: that would become containers: change them first" };
  }
  while (body.length && body[0].trim() === "") body.shift();
  while (body.length && body[body.length - 1].trim() === "") body.pop();
  const fence = ":".repeat(colons);
  return [`${fence}details {title="${escapeTitle(typeLabel(type))}"}`, ...body, fence];
}

// --- titles (R16.3) ---------------------------------------------------------------------------------------------

/** A title as written in `title="..."`: backslashes and quotes escaped, on one line. */
export function escapeTitle(text) {
  return text.replace(/[\r\n]+/g, " ").replace(/\\/g, "\\\\").replace(/"/g, '\\"');
}

// --- R16.2 highlight --------------------------------------------------------------------------------------------

// Spans a highlight must not start or end inside: code spans, links ([text](url), ![alt](src), [[...]]), autolinks
const SPANS = [/(`+)[^`]*?\1/g, /!?\[[^\]\n]*\]\([^)\n]*\)/g, /\[\[[^\]\n]*\]\]/g, /<[a-z][a-z0-9+.-]*:[^>\s]*>/gi];

function spans(text) {
  const found = [];
  for (const re of SPANS) {
    re.lastIndex = 0;
    for (const m of text.matchAll(re)) found.push([m.index, m.index + m[0].length]);
  }
  return found;
}

/** `text` with `a`..`b` highlighted (`==...==`), or the highlight taken away if the selection has one (its marks
 *  just outside it, or as its first and last characters). Answers {text, a, b} (the new selection) or {error} when
 *  the selection starts or ends inside a link or a code span. */
export function toggleHighlight(text, a, b) {
  // R16.11: spaces at the ends of the selection stay outside the marks ("==an encrypted ==" is not a highlight: a
  // mark must touch its text). A Mac double click selects a word with the space after it.
  while (a < b && /\s/.test(text[a])) a++;
  while (b > a && /\s/.test(text[b - 1])) b--;
  if (text.slice(a - 2, a) === "==" && text.slice(b, b + 2) === "==" && a >= 2) {
    return { text: text.slice(0, a - 2) + text.slice(a, b) + text.slice(b + 2), a: a - 2, b: b - 2 };
  }
  const inner = text.slice(a, b);
  if (inner.length >= 4 && inner.startsWith("==") && inner.endsWith("==")) {
    return { text: text.slice(0, a) + inner.slice(2, -2) + text.slice(b), a, b: b - 4 };
  }
  for (const [s, e] of spans(text)) {
    const crosses = (a > s && a < e) || (b > s && b < e);
    if (crosses && !(a <= s && b >= e)) {
      return { error: "A highlight cannot start or end inside a link or a code span: select all of it, or none" };
    }
  }
  if (inner.includes("\n")) return { error: "A highlight stays on one line: select text on one line" };
  return { text: `${text.slice(0, a)}==${inner}==${text.slice(b)}`, a: a + 2, b: b + 2 };
}

// --- R16.3 toggles (and every container) ------------------------------------------------------------------------

const TITLE = /(\btitle=)"((?:[^"\\\n]|\\.)*)"/;

/** A container's open line with its title set to `title` (other attributes kept as written). */
export function setTitle(line, title) {
  const value = `"${escapeTitle(title)}"`;
  if (TITLE.test(line)) return line.replace(TITLE, (_, key) => `${key}${value}`);
  const brace = line.indexOf("{");
  if (brace >= 0) {
    const rest = line.slice(brace + 1);
    return `${line.slice(0, brace + 1)}title=${value}${rest.trim().startsWith("}") ? "" : " "}${rest}`;
  }
  return `${line.replace(/[ \t]+$/, "")} {title=${value}}`;
}

/** The text of the insert menu's blocks (written for the top level) with every fence `extra` colons longer, so it can
 *  go inside a container. */
export function deepen(text, colons) {
  const extra = colons - 3;
  if (extra <= 0) return text;
  return text.split("\n").map((line) => (FENCE.test(line) ? ":".repeat(extra) + line : line)).join("\n");
}

/** A container's lines without its fences: its blocks stay as they are. */
export function unwrap(lines) {
  if (lines.length < 2 || !FENCE.test(lines[0]) || !FENCE.test(lines[lines.length - 1])) {
    return { error: "This is not a container" };
  }
  const body = lines.slice(1, -1);
  while (body.length && body[0].trim() === "") body.shift();
  while (body.length && body[body.length - 1].trim() === "") body.pop();
  return body;
}

/** A toggle as a callout: its body quoted. Its title becomes the type when it names one ("Tip"), else a bold first
 *  line (a toggle titled "Details", or with no title, has none). `hasContainers`: the toggle holds containers, which
 *  cannot be in a quote (refused). */
export function toggleToCallout(lines, title, hasContainers = false) {
  const body = unwrap(lines);
  if (!Array.isArray(body)) return body;
  if (hasContainers) return { error: "This toggle holds containers (columns, toggles), which a callout cannot hold" };
  const named = CALLOUT_TYPES.find((t) => t === (title || "").trim().toUpperCase());
  const lead = !named && title && title.trim() && title.trim() !== "Details" ? [`**${title.trim()}**`, ""] : [];
  const quoted = [...lead, ...body].map((line) => (line.trim() === "" ? ">" : `> ${line}`));
  return [`> [!${named || "NOTE"}]`, ...quoted];
}

// --- R16.4 columns ----------------------------------------------------------------------------------------------

export const MAX_COLUMNS = 4;

/** The colons of a fence line (0 when it is not one). */
export function colonsOf(line) {
  const m = FENCE.exec(line ?? "");
  return m ? m[1].length : 0;
}

/** `lines` with the fence lines at `fences` (indexes, from the outline) `extra` colons longer. */
export function lengthen(lines, fences, extra) {
  if (extra <= 0) return lines;
  const at = new Set(fences);
  return lines.map((line, i) => (at.has(i) ? ":".repeat(extra) + line : line));
}

/** `:::columns` with `count` empty columns (the insert menu's text; "§" in the first). */
export function columnsText(count) {
  const columns = [];
  for (let i = 0; i < count; i++) columns.push("::::column", ...(i === 0 ? ["§"] : []), "::::"); // others empty
  return [":::columns", ...columns, ":::"].join("\n");
}

function columnFence(lines, cols) {
  return ":".repeat(colonsOf(lines[cols[0][0]]) || colonsOf(lines[0]) + 1);
}

/** The columns container `lines` (its first and last lines are its fences; `cols` are its columns' [first, last]
 *  line indexes) with a new empty column before (side -1) or after (side 1) column `index`. */
export function addColumn(lines, cols, index, side) {
  if (cols.length >= MAX_COLUMNS) return { error: `At most ${MAX_COLUMNS} columns` };
  const fence = columnFence(lines, cols);
  const empty = [`${fence}column`, fence];
  const at = cols.length === 0 ? lines.length - 1 : side < 0 ? cols[index][0] : cols[index][1] + 1;
  return [...lines.slice(0, at), ...empty, ...lines.slice(at)];
}

/** Without column `index` (and what is in it). The last column is not removed: unwrap the columns instead. */
export function removeColumn(lines, cols, index) {
  if (cols.length <= 1) return { error: "This is the only column: unwrap the columns instead" };
  const [s, e] = cols[index];
  return [...lines.slice(0, s), ...lines.slice(e + 1)];
}

/** Column `index` swapped with the one before (dir -1) or after (dir 1) it. */
export function swapColumn(lines, cols, index, dir) {
  const other = index + dir;
  if (other < 0 || other >= cols.length) return { error: "There is no column on that side" };
  const [a, b] = dir < 0 ? [cols[other], cols[index]] : [cols[index], cols[other]];
  return [...lines.slice(0, a[0]), ...lines.slice(b[0], b[1] + 1), ...lines.slice(a[1] + 1, b[0]),
    ...lines.slice(a[0], a[1] + 1), ...lines.slice(b[1] + 1)];
}

/** Back to one column: the columns' blocks one after the other (one blank line between columns), no fences. Lines
 *  between the columns (anything not in a column) are kept where they are. */
export function unwrapColumns(lines, cols) {
  const chunks = [];
  let at = 1;
  const trimmed = (part) => {
    const body = [...part];
    while (body.length && body[0].trim() === "") body.shift();
    while (body.length && body[body.length - 1].trim() === "") body.pop();
    return body;
  };
  for (const [s, e] of cols) {
    chunks.push(trimmed(lines.slice(at, s)));
    const body = unwrap(lines.slice(s, e + 1));
    chunks.push(Array.isArray(body) ? body : []);
    at = e + 1;
  }
  chunks.push(trimmed(lines.slice(at, lines.length - 1)));
  const out = [];
  for (const chunk of chunks.filter((c) => c.length)) {
    if (out.length) out.push("");
    out.push(...chunk);
  }
  return out;
}

// --- R16.5 sections and the page --------------------------------------------------------------------------------

/** Blocks ([first, last] line indexes in `lines`, in order) as units that move together: a block that starts right
 *  after the one before it (no blank line between: list items of one list) joins it. Each unit is its lines. */
export function unitsOf(lines, ranges) {
  const units = [];
  let last = null;
  for (const [s, e] of ranges) {
    if (last !== null && s === last + 1 && units.length) units[units.length - 1].push(...lines.slice(s, e + 1));
    else units.push(lines.slice(s, e + 1));
    last = e;
  }
  return units;
}

/** Units laid out in `count` columns (`colons` for `:::columns`, one more for each column), each column getting
 *  about the same number of lines, cut between units; or, for one column, one after the other. One blank line
 *  between units. */
export function arrange(units, count, colons = 3) {
  const joined = (group) => group.flatMap((unit, i) => (i ? ["", ...unit] : unit));
  if (count <= 1) return joined(units);
  const total = units.reduce((n, unit) => n + unit.length, 0) || 1;
  const groups = Array.from({ length: count }, () => []);
  let before = 0;
  let group = 0;
  for (const unit of units) {
    const want = Math.min(count - 1, Math.floor((before * count) / total)); // where the unit starts
    group = Math.max(group, want);
    groups[group].push(unit);
    before += unit.length;
  }
  const outer = ":".repeat(colons);
  const inner = ":".repeat(colons + 1);
  return [`${outer}columns`, ...groups.flatMap((g) => [`${inner}column`, ...joined(g), inner]), outer];
}

/** A section (`lines`: its heading's lines, then its blocks) collapsed into a toggle titled `title`: the heading goes
 *  (the toggle's title says it), the blocks go inside. `body`: the blocks as units. */
export function sectionToToggle(title, body, colons = 3) {
  const fence = ":".repeat(colons);
  return [`${fence}details {title="${escapeTitle(title)}"}`, ...arrange(body, 1), fence];
}
