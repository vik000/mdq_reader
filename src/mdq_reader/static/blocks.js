// R15.1 The block surface: an unlocked Rendered or MD native view shows the file being edited as blocks (like a live
// preview), built from mdq's outline of the editor's text. Each block is rendered on its own by the server (and
// sanitised there); nothing is compiled, so variables show as written. The editor (CodeMirror) stays the one text
// model: the surface is redrawn from its text after every change, and block edits (R15.2+) are changes to it.
// R15.2: a block is selected by a click (or Up/Down); Delete removes it, Cmd+D duplicates it. Each is one editor
// change, so Cmd+Z undoes it (with typing in Source, in the same history), and drafts, Cmd+S and versions follow.
// R15.3: Enter, a double click or a click on the selected block types in it: the block shows its own Markdown in a
// text box (like Obsidian's live preview), with a toolbar and Cmd+B/I/E/K; Enter continues a list or a quote. Each
// keystroke goes to the editor; Esc, Cmd+Enter or a click elsewhere shows the block rendered again.
import { blocks } from "./api.js";
import { enhance } from "./rich.js";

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
  { label: "Link", name: "Link (Cmd+K)", run: (t) => link(t) },
  { label: "H1", name: "Heading 1", run: (t) => heading(t, 1) },
  { label: "H2", name: "Heading 2", run: (t) => heading(t, 2) },
  { label: "H3", name: "Heading 3", run: (t) => heading(t, 3) },
  { label: "•", name: "Bulleted list", run: (t) => prefix(t, "- ") },
  { label: "1.", name: "Numbered list", run: (t) => prefix(t, "1. ") },
  { label: "☐", name: "Checklist", run: (t) => prefix(t, "- [ ] ") },
  { label: "❝", name: "Quote", run: (t) => prefix(t, "> ") },
];

// Cmd (Ctrl) + key in the text box
const SHORTCUTS = { b: (t) => wrap(t, "**"), i: (t) => wrap(t, "*"), e: (t) => wrap(t, "`"), k: (t) => link(t) };

/** Put `mark` around the selection (or take it away if it is there already). */
function wrap(t, mark) {
  const a = t.selectionStart;
  const b = t.selectionEnd;
  const v = t.value;
  const n = mark.length;
  if (a >= n && v.slice(a - n, a) === mark && v.slice(b, b + n) === mark) {
    t.setRangeText(v.slice(a, b), a - n, b + n, "select");
    return;
  }
  t.setRangeText(`${mark}${v.slice(a, b)}${mark}`, a, b, "end");
  t.setSelectionRange(a + n, b + n);
}

/** `[selection](url)`, with "url" selected to be typed over. */
function link(t) {
  const a = t.selectionStart;
  const b = t.selectionEnd;
  const text = t.value.slice(a, b) || "link";
  t.setRangeText(`[${text}](url)`, a, b, "end");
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
  t.setRangeText(lines.join("\n"), from, to, "end");
}

function prefix(t, mark) {
  const [from, to] = selectedLines(t);
  const lines = t.value.slice(from, to).split("\n");
  const all = lines.every((line) => line.startsWith(mark));
  t.setRangeText(lines.map((line, i) => {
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
    t.setRangeText(m[1], from, at, "end"); // an empty item: the list ends here
    return true;
  }
  const marker = m[2] ?? (m[3] ? `${Number(m[3]) + 1}${m[4]}` : m[5]);
  t.setRangeText(`\n${m[1]}${marker}${m[6]}${m[7] ? "[ ] " : ""}`, at, at, "end");
  return true;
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
export function initBlocks(host, { editor = null, onChanged = () => {}, onNote = () => {} } = {}) {
  let request = 0;
  let selectedLine = null; // the first line of the selected block (kept across redraws)
  let active = null; // R15.3: the block being typed in: {el, input, start, end}
  host.tabIndex = 0;

  function fit(input) {
    input.style.height = "auto"; // CSSOM, which the CSP allows
    input.style.height = `${input.scrollHeight + 2}px`;
  }

  /** R15.3: type in block `el`: its Markdown in a text box. Containers are frames: their blocks are typed in. */
  function openText(el) {
    if (el.classList.contains("kind-container")) return;
    if (!editor || !editor.editable()) {
      onNote("This file is read-only: it cannot be changed here");
      return;
    }
    closeText({ redraw: false });
    select(el, { scroll: false });
    const start = Number(el.dataset.start);
    const end = Number(el.dataset.end);
    const lines = [];
    for (let n = start; n <= end; n++) lines.push(editor.line(n));
    const input = document.createElement("textarea");
    input.className = "block-input";
    input.value = lines.join("\n");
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
      button.addEventListener("click", () => {
        tool.run(input);
        typed();
        input.focus();
      });
      bar.append(button);
    }
    el.classList.add("typing");
    el.replaceChildren(bar, input);
    active = { el, input, start, end };
    fit(input);
    input.focus();
    input.setSelectionRange(input.value.length, input.value.length);
    input.addEventListener("input", typed);
    input.addEventListener("keydown", textKey);
    input.addEventListener("blur", () => {
      setTimeout(() => {
        if (active?.input === input && !el.contains(document.activeElement)) closeText();
      }, 0);
    });
  }

  /** Each change of the text box goes to the editor (its lines replace the block's lines). */
  function typed() {
    if (!active) return;
    const lines = active.input.value.split("\n");
    if (editor.replaceLines(active.start, active.end, lines, { typing: true })) {
      active.end = active.start + lines.length - 1;
    }
    fit(active.input);
  }

  function textKey(e) {
    const t = e.currentTarget;
    const mod = e.metaKey || e.ctrlKey;
    const key = e.key.toLowerCase();
    if (e.key === "Escape" || (mod && e.key === "Enter")) {
      e.preventDefault();
      e.stopPropagation();
      closeText();
      host.focus();
      return;
    }
    const shortcut = mod && !e.altKey && !e.shiftKey ? SHORTCUTS[key] : undefined;
    let done = false;
    if (shortcut) {
      shortcut(t);
      done = true;
    } else if (!mod && !e.altKey && !e.shiftKey && e.key === "Enter") {
      done = continueLine(t);
    }
    if (done) {
      e.preventDefault();
      typed();
    }
  }

  /** Show the block typed in rendered again (the blocks are redrawn from the editor's text). An emptied block is
   *  removed. */
  function closeText({ redraw = true } = {}) {
    if (!active) return;
    const { input, start, end } = active;
    active = null;
    if (input.value.trim() === "" && editor.lineCount() >= end) {
      let from = start;
      let to = end;
      if (to < editor.lineCount() && blank(editor.line(to + 1))) to += 1;
      else if (from > 1 && blank(editor.line(from - 1))) from -= 1;
      editor.replaceLines(from, to, []);
    }
    selectedLine = start;
    if (redraw) onChanged();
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
    selectedLine = el ? Number(el.dataset.start) : null;
    if (!el) return;
    el.classList.add("selected");
    el.setAttribute("aria-selected", "true");
    if (scroll) el.scrollIntoView({ block: "nearest" });
  }

  /** After a redraw: the block at the selected line, or the next one (the one that moved up), or the last. */
  function reselect() {
    if (selectedLine === null) return;
    const blocks = all();
    const at = blocks.find((b) => Number(b.dataset.start) >= selectedLine) || blocks[blocks.length - 1] || null;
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
    let from = Number(el.dataset.start);
    let to = Number(el.dataset.end);
    if (to < editor.lineCount() && blank(editor.line(to + 1))) to += 1;
    else if (from > 1 && blank(editor.line(from - 1))) from -= 1;
    edit(from, to, [], from);
  }

  /** A copy of the block right after it (after a blank line, unless it is in a run of lines like a list). */
  function duplicate(el) {
    const from = Number(el.dataset.start);
    const to = Number(el.dataset.end);
    const lines = [];
    for (let n = from; n <= to; n++) lines.push(editor.line(n));
    const tight = to < editor.lineCount() && !blank(editor.line(to + 1));
    edit(to + 1, to, tight ? lines : ["", ...lines], tight ? to + 1 : to + 2);
  }

  host.addEventListener("click", (e) => {
    const target = e.target instanceof Element ? e.target : null;
    if (active && target && active.el.contains(target)) return; // in the text box or its toolbar
    if (target?.closest("a[href]")) e.preventDefault(); // links are followed from the document (R15.7 edits them)
    const el = target?.closest("[data-mdq-block]");
    if (!el || !host.contains(el)) return;
    if (el.classList.contains("selected") && !target.closest("a[href]")) openText(el); // R15.3: a second click
    else select(el, { scroll: false });
  });

  host.addEventListener("dblclick", (e) => {
    const el = e.target instanceof Element ? e.target.closest("[data-mdq-block]") : null;
    if (el && host.contains(el) && !(active && active.el.contains(el))) openText(el);
  });

  host.addEventListener("keydown", (e) => {
    if (active && e.target instanceof Node && active.el.contains(e.target)) return; // typed in the text box
    const mod = e.metaKey || e.ctrlKey;
    const el = selected();
    const blocks = all();
    if (!mod && !e.altKey && (e.key === "ArrowDown" || e.key === "ArrowUp")) {
      e.preventDefault();
      const i = blocks.indexOf(el);
      const next = e.key === "ArrowDown" ? blocks[Math.min(blocks.length - 1, i + 1)] : blocks[Math.max(0, i - 1)];
      select(next || null);
    } else if (!mod && !e.altKey && (e.key === "Delete" || e.key === "Backspace") && el && editor) {
      e.preventDefault();
      remove(el);
    } else if (mod && !e.altKey && !e.shiftKey && e.key.toLowerCase() === "d" && el && editor) {
      e.preventDefault(); // not the browser's bookmark shortcut
      duplicate(el);
    } else if (!mod && !e.altKey && e.key === "Enter" && el) {
      e.preventDefault();
      openText(el); // R15.3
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
    if (block.kind === "front_matter") {
      const pre = document.createElement("pre");
      pre.className = "front-matter";
      pre.textContent = block.source; // text, never HTML
      el.title = "Front matter (the document's metadata)";
      el.append(pre);
    } else if (block.kind === "container") {
      const label = document.createElement("div");
      label.className = "container-label";
      label.textContent = `:::${block.name || ""}`;
      const body = document.createElement("div");
      body.className = "container-body";
      el.append(label, body);
    } else {
      el.innerHTML = block.html; // sanitised by the server (nh3); the page's CSP forbids inline scripts besides
    }
    return el;
  }

  async function show(path, text, mode) {
    const mine = ++request;
    if (!hasBlocks(path)) return "only documents are shown as blocks: this file is edited as source";
    if (active) return null; // R15.3: typing in a block; it is redrawn when the text box closes
    let answer;
    try {
      answer = await blocks(path, text, mode === "plain" ? "plain" : "rich");
    } catch (err) {
      if (mine !== request) return undefined;
      return `cannot show it as blocks: ${err.message}`;
    }
    if (mine !== request) return undefined; // a newer text is on its way
    if (active) return null; // typing started while it was on its way
    if (answer.problem) return `cannot show it as blocks (${answer.problem.message}): it is edited as source`;
    const made = new Map();
    const fragment = document.createDocumentFragment();
    for (const block of answer.blocks) {
      const el = blockElement(block);
      made.set(block.id, el);
      const parent = block.parent === null ? null : made.get(block.parent);
      (parent ? parent.querySelector(":scope > .container-body") || parent : fragment).append(el);
    }
    if (!answer.blocks.length) {
      const empty = document.createElement("p");
      empty.className = "blocks-empty";
      empty.textContent = "Empty document";
      fragment.append(empty);
    }
    const scroll = host.scrollTop;
    host.replaceChildren(fragment);
    host.scrollTop = scroll;
    reselect();
    delete host.dataset.rich;
    if (mode !== "plain") enhance(host); // maths and diagrams, as in the document view
    host.dataset.shown = path;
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
      selectedLine = null;
      active = null;
      host.replaceChildren();
      delete host.dataset.shown;
    },
  };
}
