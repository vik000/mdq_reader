// R15.6 Tables on the block surface: a pipe table's lines as a small model (header, alignments, rows), changed by
// the table bar (rows, columns, alignment, header, sort) and written back as aligned Markdown. The rendering is
// still markdown-it's (server side); this only splits rows on unescaped "|" as GFM does, to know where each cell's
// text is. A table it cannot split exactly (a row with more cells than the header) is typed in as text instead.

/** The cells of one table line ("| a | b |" or "a | b"), or null if it is not a table line. */
function splitRow(line) {
  let text = line.trim();
  if (!text.includes("|")) return null;
  if (text.startsWith("|")) text = text.slice(1);
  if (text.endsWith("|") && !text.endsWith("\\|")) text = text.slice(0, -1);
  const cells = [];
  let cell = "";
  for (let i = 0; i < text.length; i++) {
    const c = text[i];
    if (c === "\\" && text[i + 1] === "|") {
      cell += "\\|"; // kept escaped: it is the cell's text as written
      i++;
    } else if (c === "|") {
      cells.push(cell.trim());
      cell = "";
    } else {
      cell += c;
    }
  }
  cells.push(cell.trim());
  return cells;
}

/** `lines` (a table block) as {header, align, rows}, or null when they are not a table this can edit exactly. */
export function parseTable(lines) {
  if (lines.length < 2) return null;
  const header = splitRow(lines[0]);
  const delimiter = splitRow(lines[1]);
  if (!header || !delimiter || header.length !== delimiter.length) return null;
  const align = [];
  for (const cell of delimiter) {
    const m = /^(:?)-+(:?)$/.exec(cell);
    if (!m) return null;
    align.push(m[1] && m[2] ? "center" : m[2] ? "right" : m[1] ? "left" : null);
  }
  const rows = [];
  for (const line of lines.slice(2)) {
    const cells = splitRow(line);
    if (!cells || cells.length > header.length) return null; // more cells than columns: they would be lost
    while (cells.length < header.length) cells.push("");
    rows.push(cells);
  }
  return { header, align, rows };
}

/** The model as Markdown lines, each column padded to its widest cell. */
export function formatTable({ header, align, rows }) {
  const width = header.map((h, c) => Math.max(3, h.length, ...rows.map((r) => r[c].length)));
  const line = (cells) => `| ${cells.map((cell, c) => cell.padEnd(width[c])).join(" | ")} |`;
  const rule = align.map((a, c) => {
    const dashes = "-".repeat(width[c] - (a === "center" ? 2 : a ? 1 : 0));
    return a === "center" ? `:${dashes}:` : a === "left" ? `:${dashes}` : a === "right" ? `${dashes}:` : dashes;
  });
  return [line(header), `| ${rule.join(" | ")} |`, ...rows.map(line)];
}

/** A cell's text as typed in one line: "|" escaped so it stays in its cell. */
export function cellText(typed) {
  return typed.replace(/\r?\n/g, " ").replace(/\\?\|/g, "\\|").trim();
}

/** Cell text as shown in the cell's input ("\|" back to "|"). */
export function cellInput(text) {
  return text.replace(/\\\|/g, "|");
}

const collator = new Intl.Collator(undefined, { numeric: true, sensitivity: "base" });

/** The table operations: each takes the model and the current cell {row (-1: header), col} and returns a new model
 *  and the cell to show as current. */
export const TABLE_OPS = {
  addRow(t, at) {
    const rows = t.rows.map((r) => [...r]);
    rows.splice(at.row + 1, 0, t.header.map(() => ""));
    return [{ ...t, rows }, { row: at.row + 1, col: at.col }];
  },
  removeRow(t, at) {
    if (at.row < 0 || !t.rows.length) return null; // the header row stays (see header)
    const rows = t.rows.filter((_, i) => i !== at.row);
    return [{ ...t, rows }, { row: Math.min(at.row, rows.length - 1), col: at.col }];
  },
  addColumn(t, at) {
    const c = at.col + 1;
    const ins = (cells, v) => [...cells.slice(0, c), v, ...cells.slice(c)];
    return [{ header: ins(t.header, "Column"), align: ins(t.align, null), rows: t.rows.map((r) => ins(r, "")) },
      { row: at.row, col: c }];
  },
  removeColumn(t, at) {
    if (t.header.length < 2) return null;
    const del = (cells) => cells.filter((_, i) => i !== at.col);
    return [{ header: del(t.header), align: del(t.align), rows: t.rows.map(del) },
      { row: at.row, col: Math.min(at.col, t.header.length - 2) }];
  },
  align(t, at, a) {
    const align = [...t.align];
    align[at.col] = align[at.col] === a ? null : a;
    return [{ ...t, align }, at];
  },
  /** The header row becomes the first row (an empty header is left), or the first row becomes the header. */
  header(t, at) {
    if (t.header.every((h) => h === "")) {
      if (!t.rows.length) return null;
      return [{ ...t, header: t.rows[0], rows: t.rows.slice(1) }, { row: -1, col: at.col }];
    }
    return [{ ...t, header: t.header.map(() => ""), rows: [t.header, ...t.rows] }, { row: 0, col: at.col }];
  },
  sort(t, at, dir) {
    const rows = [...t.rows].sort((a, b) => dir * collator.compare(a[at.col], b[at.col]));
    return [{ ...t, rows }, at];
  },
  setCell(t, at, text) {
    if (at.row < 0) {
      const header = [...t.header];
      header[at.col] = text;
      return [{ ...t, header }, at];
    }
    const rows = t.rows.map((r) => [...r]);
    rows[at.row][at.col] = text;
    return [{ ...t, rows }, at];
  },
};
