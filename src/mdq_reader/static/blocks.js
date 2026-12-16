// R15.1 The block surface: an unlocked Rendered or MD native view shows the file being edited as blocks (like a live
// preview), built from mdq's outline of the editor's text. Each block is rendered on its own by the server (and
// sanitised there); nothing is compiled, so variables show as written. The editor (CodeMirror) stays the one text
// model: the surface is redrawn from its text after every change, and block edits (R15.2+) are changes to it.
import { blocks } from "./api.js";
import { enhance } from "./rich.js";

/** The files the surface can show: documents (Markdown). Data files are edited in Source. */
export function hasBlocks(path) {
  return /\.(md|mdq|markdown)$/i.test(path || "");
}

/**
 * The surface in `host` (an element; its children are replaced). `note`: where a file shown as source says why.
 * `show(path, text, mode)` resolves to null when the blocks are shown, or to the reason they are not (the page then
 * shows the editor instead).
 */
export function initBlocks(host) {
  let request = 0;

  function blockElement(block) {
    const el = document.createElement("div");
    el.className = `mdqr-block kind-${block.kind.replace(/[^a-z_]/g, "")}`;
    el.dataset.mdqBlock = String(block.id);
    el.dataset.lines = `${block.start_line}-${block.end_line}`;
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
    delete host.dataset.rich;
    if (mode !== "plain") enhance(host); // maths and diagrams, as in the document view
    host.dataset.shown = path;
    return null;
  }

  return {
    show,
    /** Forget the shown blocks (an answer still on its way is dropped). */
    clear() {
      request++;
      host.replaceChildren();
      delete host.dataset.shown;
    },
  };
}
