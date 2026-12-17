// R17.1 The side editor: code-like blocks (code, maths, diagrams) are edited in a panel beside the page, with their
// source on the left and a live preview on the right, errors under it. Done writes the block back as one change (one
// undo step in the source editor); Esc (or Cancel) writes nothing.
// The preview uses the page's own bundled KaTeX and Mermaid (rich.js): nothing is fetched from the network, a
// diagram is shown as an image (it never runs code), and a formula's macros are KaTeX's, with `trust: false`.
import { previewDiagram, previewMaths } from "./rich.js";

const FENCE = /^( {0,3})(`{3,}|~{3,})(.*)$/;
const DOLLARS = /^\s*\$\$/;

/** What the side editor makes of a block's lines: `{kind: "maths" | "diagram" | "code", lang, body}` (body: the text
 *  between the fences), or null when the block is not code-like. */
export function sideKind(lines) {
  if (!lines.length) return null;
  const first = lines[0];
  const fence = FENCE.exec(first);
  if (fence) {
    const [, , marks, info] = fence;
    const last = lines.length > 1 ? lines[lines.length - 1] : null;
    const closed = last !== null && new RegExp(`^ {0,3}${marks[0] === "`" ? "`" : "~"}{${marks.length},}\\s*$`).test(last);
    const body = lines.slice(1, closed ? -1 : undefined).join("\n");
    const lang = info.trim().split(/\s+/)[0] || "";
    return { kind: kindOf(lang), lang, info: info.trim(), body };
  }
  if (DOLLARS.test(first)) {
    const text = lines.join("\n").trim();
    if (!text.startsWith("$$") || !text.endsWith("$$") || text.length < 4) return null;
    return { kind: "maths", lang: "", info: "", body: text.slice(2, -2).replace(/^\n/, "").replace(/\n$/, "") };
  }
  return null;
}

/** The side editor's kind for a code block's language: diagram (Mermaid), calc (R19.4) or code. */
function kindOf(lang) {
  const l = lang.trim().toLowerCase();
  return l === "mermaid" ? "diagram" : l === "calc" ? "calc" : "code";
}

/** R19.4: the calc editor's preview rows for `body` and mdq's answer `got` ({results: [{line, name, display}],
 *  error: {line, message} | null}, lines counted in the body from 1): one row per line, with its result, its error,
 *  or nothing (blank lines and # comments). */
export function calcRows(body, got) {
  const lines = body.replace(/\r\n?/g, "\n").split("\n");
  return lines.map((text, i) => {
    const n = i + 1;
    const r = got?.results?.find((x) => x.line === n) || null;
    const error = got?.error && got.error.line === n ? got.error.message : null;
    return { line: n, text, result: r ? r.display : null, name: r ? r.name : null, error };
  });
}

/** The block's lines for `body` (what the side editor holds). A code fence grows longer than any fence-like line in
 *  the body, so the body never ends it early. Maths refuses what would end the formula early: `{error}`. */
export function sideLines({ kind, info = "" }, body) {
  const inner = body.replace(/\r\n?/g, "\n").replace(/\n+$/, "");
  if (kind === "yaml") return { lines: inner === "" ? [] : inner.split("\n") }; // R18.2: the front matter's lines
  if (kind === "maths") {
    if (inner.trim() === "") return { error: "The formula is empty" };
    const lines = inner.split("\n");
    if (lines.some((l) => l.trim() === "")) return { error: "A blank line would end the formula: remove it" };
    if (lines.some((l) => l.includes("$$"))) return { error: "$$ inside a formula would end it: remove it" };
    return { lines: ["$$", ...lines, "$$"] };
  }
  let longest = 2;
  for (const line of inner.split("\n")) {
    const m = /^ {0,3}(`+)/.exec(line);
    if (m) longest = Math.max(longest, m[1].length);
  }
  const marks = "`".repeat(longest + 1);
  const lines = inner === "" ? [] : inner.split("\n");
  return { lines: [`${marks}${info}`, ...lines, marks] };
}

const TITLES = { maths: "Maths", diagram: "Diagram", code: "Code", yaml: "Front matter (YAML)", calc: "Calculation" };
// R18.2: the blocks and the Properties tab each have a panel; only one is open at a time (one #mdqr-side)
let openPanel = null;

/** The panel, added to `parent` (hidden until a block is opened). */
export function initSide(parent, { onNote = () => {} } = {}) {
  const panel = document.createElement("aside");
  panel.id = "mdqr-side";
  panel.className = "side-editor";
  panel.setAttribute("role", "dialog");
  panel.setAttribute("aria-label", "Side editor");
  panel.hidden = true;

  const head = document.createElement("div");
  head.className = "side-head";
  const title = document.createElement("strong");
  title.className = "side-title";
  const lang = document.createElement("input");
  lang.className = "side-lang";
  lang.type = "text";
  lang.maxLength = 60;
  lang.placeholder = "language";
  lang.setAttribute("aria-label", "Language of the code");
  lang.spellcheck = false;
  const tools = document.createElement("span");
  tools.className = "side-tools";
  head.append(title, lang, tools);

  const body = document.createElement("div");
  body.className = "side-body";
  const input = document.createElement("textarea");
  input.className = "side-source";
  input.spellcheck = false;
  input.setAttribute("aria-label", "Source");
  const preview = document.createElement("div");
  preview.className = "side-preview";
  preview.setAttribute("aria-label", "Preview");
  preview.setAttribute("aria-live", "polite");
  body.append(input, preview);

  const error = document.createElement("div");
  error.className = "side-error";
  error.setAttribute("role", "status");

  const foot = document.createElement("div");
  foot.className = "side-foot";
  const hint = document.createElement("span");
  hint.className = "side-hint";
  hint.textContent = "Done: Cmd+Enter · Cancel: Esc";
  const cancel = document.createElement("button");
  cancel.type = "button";
  cancel.textContent = "Cancel";
  cancel.title = "Close without changing the document (Esc)";
  const del = document.createElement("button"); // R17.12: an existing block can be deleted from here
  del.type = "button";
  del.className = "danger side-delete";
  del.textContent = "Delete block";
  del.title = "Delete this block from the document";
  del.hidden = true;
  const done = document.createElement("button");
  done.type = "button";
  done.className = "primary";
  done.textContent = "Done";
  done.title = "Write this block into the document (Cmd+Enter)";
  foot.append(del, hint, cancel, done);
  panel.append(head, body, error, foot); // put in `parent` while open only (nothing extra in the page otherwise)

  let current = null; // {kind, info, onDone(lines) -> string|null, onClose(), check(text) -> Promise<string|null>}
  let timer = null;
  let drawn = 0;
  let url = null;

  function release() {
    if (url) URL.revokeObjectURL(url);
    url = null;
  }

  async function draw() {
    if (!current) return;
    const mine = ++drawn;
    const text = input.value;
    panel.dataset.preview = "pending";
    let problem = null;
    if (current.kind === "maths") {
      const box = document.createElement("div");
      box.className = "side-maths";
      problem = text.trim() === "" ? null : await previewMaths(text, box);
      if (mine !== drawn) return;
      preview.replaceChildren(box);
    } else if (current.kind === "diagram") {
      try {
        const made = text.trim() === "" ? null : await previewDiagram(text);
        if (mine !== drawn) {
          if (made) URL.revokeObjectURL(made);
          return;
        }
        release();
        url = made;
        if (made) {
          const img = document.createElement("img");
          img.className = "mdq-diagram";
          img.alt = "Diagram preview";
          img.src = made;
          preview.replaceChildren(img);
        } else {
          preview.replaceChildren();
        }
      } catch (err) {
        if (mine !== drawn) return;
        problem = String(err.message || err); // the last good picture stays, dimmed
        preview.classList.add("stale");
      }
    } else if (current.kind === "yaml") {
      preview.replaceChildren(); // R18.2: no preview: the check below says whether mdq reads it
    } else if (current.kind === "calc") { // R19.4: each line's result, as mdq computes the document with it
      let got = null;
      try {
        got = current.evaluate ? await current.evaluate(text) : null;
      } catch (err) {
        got = { results: [], error: null, problem: String(err.message || err) };
      }
      if (mine !== drawn) return;
      const table = document.createElement("table");
      table.className = "side-calc";
      table.setAttribute("aria-label", "Results");
      const body = document.createElement("tbody");
      for (const row of calcRows(text, got)) {
        const tr = document.createElement("tr");
        tr.dataset.line = String(row.line);
        const src = document.createElement("td");
        src.className = "side-calc-src";
        src.textContent = row.text; // text, never HTML
        const out = document.createElement("td");
        out.className = row.error ? "side-calc-out bad" : "side-calc-out";
        out.textContent = row.error ? row.error : row.result !== null ? `= ${row.result}` : "";
        if (row.error) tr.classList.add("bad");
        tr.append(src, out);
        body.append(tr);
      }
      table.append(body);
      preview.replaceChildren(table);
      if (got?.problem) problem = got.problem;
      else if (got?.error && !table.querySelector("tr.bad")) problem = got.error.message; // not on one of its lines
    } else {
      const pre = document.createElement("pre");
      const code = document.createElement("code");
      code.textContent = text; // text, never HTML
      pre.append(code);
      preview.replaceChildren(pre);
    }
    if (mine !== drawn) return;
    if (!problem && current.check) { // R18.2: mdq reads the YAML; its problem is shown, and Done waits for a fix
      problem = await current.check(text);
      if (mine !== drawn) return;
    }
    if (!problem) preview.classList.remove("stale");
    const shape = sideLines(current, text);
    if (!problem && shape.error) problem = shape.error;
    error.textContent = problem || "";
    error.hidden = !problem;
    panel.dataset.preview = problem ? "error" : "done";
  }

  function later() {
    clearTimeout(timer);
    timer = setTimeout(draw, 150);
  }

  function close() {
    if (!current) return;
    const was = current;
    current = null;
    if (openPanel === close) openPanel = null;
    clearTimeout(timer);
    drawn++;
    release();
    panel.hidden = true;
    panel.remove();
    preview.replaceChildren();
    tools.replaceChildren();
    delete panel.dataset.kind;
    delete panel.dataset.preview;
    was.onClose?.();
  }

  async function finish() {
    if (!current) return;
    const info = current.kind === "maths" || current.kind === "yaml" ? "" : lang.value.replace(/[`\n]/g, "").trim();
    const shape = sideLines({ ...current, info }, input.value);
    if (!shape.error && current.check) { // R18.2: YAML mdq refuses is never written (nothing to save)
      const was = current;
      const problem = await current.check(input.value);
      if (was !== current) return;
      if (problem) shape.error = problem;
    }
    if (shape.error) {
      error.textContent = shape.error;
      error.hidden = false;
      onNote(shape.error);
      input.focus();
      return;
    }
    const refused = current.onDone(shape.lines);
    if (refused) {
      onNote(refused);
      error.textContent = refused;
      error.hidden = false;
      return;
    }
    close();
  }

  /** Insert `text` at the cursor of the source (a template), as typing would (the text box's own undo has it). */
  function insert(text) {
    input.focus();
    const at = text.indexOf("§");
    const clean = text.replace("§", "");
    const from = input.selectionStart;
    if (!document.execCommand("insertText", false, clean)) input.setRangeText(clean, from, input.selectionEnd, "end");
    if (at >= 0) input.setSelectionRange(from + at, from + at);
    later();
  }

  input.addEventListener("input", later);
  lang.addEventListener("input", () => {
    if (!current) return;
    current.kind = kindOf(lang.value);
    panel.dataset.kind = current.kind;
    title.textContent = TITLES[current.kind];
    later();
  });
  done.addEventListener("click", finish);
  cancel.addEventListener("click", close);
  del.addEventListener("click", () => { // R17.12
    if (!current?.onDelete) return;
    const why = current.onDelete();
    if (why) {
      error.textContent = why;
      error.hidden = false;
      return;
    }
    close();
  });
  panel.addEventListener("keydown", (e) => {
    if (e.key === "Escape") {
      e.preventDefault();
      e.stopPropagation();
      close();
    } else if ((e.metaKey || e.ctrlKey) && e.key === "Enter") {
      e.preventDefault();
      e.stopPropagation();
      finish();
    } else if (e.key === "Tab" && !e.shiftKey && e.target === input && !(e.metaKey || e.ctrlKey || e.altKey)) {
      e.preventDefault(); // two spaces in the source (code and diagrams are indented)
      insert("  ");
    }
  });

  return {
    /** Open the panel for a block: `shape` is sideKind's answer (or a new block's); `onDone(lines)` writes them and
     *  answers null, or why it could not; `onClose()` runs when the panel closes either way. `templates`: optional
     *  [{label, text}] put in the source (R17.2, R17.3). `onDelete()` (R17.12, an existing block only): deletes the
     *  block and answers null, or why it could not. `evaluate(body)` (R19.4, calc): mdq's results for the body,
     *  {results: [{line, name, display}], error: {line, message} | null, problem}, lines counted in the body. */
    open(shape, { onDone, onClose, onDelete = null, templates = [], check = null, evaluate = null } = {}) {
      if (openPanel && openPanel !== close) openPanel();
      close();
      openPanel = close;
      current = { kind: shape.kind, info: shape.info || "", onDone, onClose, onDelete, check, evaluate };
      del.hidden = !onDelete;
      panel.dataset.kind = shape.kind;
      title.textContent = TITLES[shape.kind];
      lang.hidden = shape.kind === "maths" || shape.kind === "yaml";
      lang.value = shape.kind === "maths" ? "" : shape.info || "";
      input.value = shape.body;
      tools.replaceChildren();
      for (const t of templates) {
        const button = document.createElement("button");
        button.type = "button";
        button.textContent = t.label;
        button.title = t.title || `Insert: ${t.label}`;
        button.setAttribute("aria-label", t.title || t.label);
        button.addEventListener("mousedown", (e) => e.preventDefault());
        button.addEventListener("click", () => {
          if (t.replace) {
            input.focus();
            input.select();
          }
          insert(t.text);
        });
        tools.append(button);
      }
      error.textContent = "";
      error.hidden = true;
      preview.classList.remove("stale");
      preview.replaceChildren();
      parent.append(panel);
      panel.hidden = false;
      input.focus();
      const caret = input.value.length;
      input.setSelectionRange(caret, caret);
      draw();
    },
    close,
    isOpen: () => current !== null,
    element: panel,
  };
}
