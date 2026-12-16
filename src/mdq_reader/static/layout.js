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
