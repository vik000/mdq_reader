// R15.1 The block surface: an unlocked Rendered or MD native view shows the file being edited as blocks (like a live
// preview), built from mdq's outline of the editor's text. Each block is rendered on its own by the server (and
// sanitised there); nothing is compiled, so variables show as written. The editor (CodeMirror) stays the one text
// model: the surface is redrawn from its text after every change, and block edits (R15.2+) are changes to it.
// R15.2: a block is selected by a click (or Up/Down); Delete removes it, Cmd+D duplicates it. Each is one editor
// change, so Cmd+Z undoes it (with typing in Source, in the same history), and drafts, Cmd+S and versions follow.
import { blocks } from "./api.js";
import { enhance } from "./rich.js";

/** The files the surface can show: documents (Markdown). Data files are edited in Source. */
export function hasBlocks(path) {
  return /\.(md|mdq|markdown)$/i.test(path || "");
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
  host.tabIndex = 0;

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
    if (target?.closest("a[href]")) e.preventDefault(); // links are followed from the document (R15.7 edits them)
    const el = target?.closest("[data-mdq-block]");
    if (el && host.contains(el)) select(el, { scroll: false });
  });

  host.addEventListener("keydown", (e) => {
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
    let answer;
    try {
      answer = await blocks(path, text, mode === "plain" ? "plain" : "rich");
    } catch (err) {
      if (mine !== request) return undefined;
      return `cannot show it as blocks: ${err.message}`;
    }
    if (mine !== request) return undefined; // a newer text is on its way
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
    clear() {
      request++;
      selectedLine = null;
      host.replaceChildren();
      delete host.dataset.shown;
    },
  };
}
