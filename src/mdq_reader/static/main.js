// The page: a project's files on the left, one document and its problems on the right.
// All backend access goes through api.js.
import { renderDocument, tree } from "./api.js";

// Look up our own elements once, before any document HTML is inserted, so ids inside a document can never
// shadow them.
const ui = {
  path: document.getElementById("mdqr-path"),
  status: document.getElementById("mdqr-status"),
  reload: document.getElementById("mdqr-reload"),
  root: document.getElementById("mdqr-root"),
  tree: document.getElementById("mdqr-tree"),
  treeNote: document.getElementById("mdqr-tree-note"),
  problems: document.getElementById("mdqr-problems"),
  problemCount: document.getElementById("mdqr-problem-count"),
  problemList: document.getElementById("mdqr-problem-list"),
  doc: document.getElementById("mdqr-document"),
  outline: document.getElementById("mdqr-outline"),
  outlineList: document.getElementById("mdqr-outline-list"),
};

const OUTLINE_LEVELS = "h1[id], h2[id], h3[id]";

let currentPath = null; // null = the launch document
let latest = 0; // number of the newest render request; answers to older ones are dropped
const fileButtons = new Map(); // root-relative path -> its button in the files list

function where(d) {
  return [d.path, d.line, d.column].filter((x) => x !== null && x !== undefined).join(":");
}

function showProblems(diagnostics) {
  ui.problemList.replaceChildren(
    ...diagnostics.map((d) => {
      const li = document.createElement("li");
      const code = document.createElement("code");
      code.textContent = d.code;
      const loc = document.createElement("span");
      loc.className = "where";
      loc.textContent = where(d);
      li.append(code, " ", loc, loc.textContent ? " " : "", d.message); // text only: never parsed as HTML
      if (d.hint) {
        const hint = document.createElement("div");
        hint.className = "hint";
        hint.textContent = d.hint;
        li.append(hint);
      }
      return li;
    }),
  );
  ui.problemCount.textContent = `(${diagnostics.length})`;
  ui.problems.hidden = diagnostics.length === 0;
}

function showMessage(text) {
  const p = document.createElement("p");
  p.className = "empty";
  p.textContent = text;
  ui.doc.replaceChildren(p);
}

function showDocument(html) {
  if (html) {
    // `html` was sanitised by the server (nh3), and the page's CSP forbids inline scripts besides.
    ui.doc.innerHTML = html;
  } else {
    showMessage("Nothing to show: see the problems above.");
  }
}

/** "On this page": the document's headings (levels 1-3) as links to their anchors. */
function showOutline() {
  const headings = [...ui.doc.querySelectorAll(OUTLINE_LEVELS)];
  ui.outlineList.replaceChildren(
    ...headings.map((h) => {
      const li = document.createElement("li");
      li.className = `level-${h.tagName.slice(1)}`;
      const a = document.createElement("a");
      a.href = `#${encodeURIComponent(h.id)}`;
      a.textContent = h.textContent; // text only
      li.append(a);
      return li;
    }),
  );
  ui.outline.hidden = headings.length < 2;
}

function markCurrentFile() {
  for (const [path, button] of fileButtons) {
    if (path === currentPath) button.setAttribute("aria-current", "page");
    else button.removeAttribute("aria-current");
  }
}

// --- files list ---------------------------------------------------------------------------------------------

function buildTree(entries) {
  fileButtons.clear();
  const lists = new Map([["", ui.tree]]); // folder path -> the <ul> holding its children
  ui.tree.replaceChildren();
  for (const entry of entries) {
    const slash = entry.path.lastIndexOf("/");
    const parent = lists.get(entry.path.slice(0, Math.max(slash, 0))) || ui.tree;
    const name = entry.path.slice(slash + 1);
    const li = document.createElement("li");
    if (entry.kind === "dir") {
      li.className = "dir";
      const details = document.createElement("details");
      details.open = true;
      const summary = document.createElement("summary");
      summary.textContent = name;
      const ul = document.createElement("ul");
      details.append(summary, ul);
      li.append(details);
      lists.set(entry.path, ul);
    } else {
      li.className = "doc";
      const button = document.createElement("button");
      button.type = "button";
      button.className = "file";
      button.title = entry.path;
      button.textContent = name;
      button.addEventListener("click", () => openDocument(entry.path));
      li.append(button);
      fileButtons.set(entry.path, button);
    }
    parent.append(li);
  }
  markCurrentFile();
}

async function loadTree() {
  try {
    const result = await tree();
    ui.root.textContent = result.root || "Files";
    buildTree(result.entries);
    ui.treeNote.hidden = !(result.truncated || result.entries.length === 0);
    ui.treeNote.textContent = result.truncated
      ? "Too many files: only the first ones are listed."
      : "No .md or .mdq documents in this folder.";
  } catch (err) {
    ui.treeNote.hidden = false;
    ui.treeNote.textContent = `Could not list the files: ${err.message}`;
  }
}

// --- documents ----------------------------------------------------------------------------------------------

/** Scroll to the element with id `anchor` (as written in a link: maybe percent-encoded) inside the document. */
function scrollToAnchor(anchor) {
  let id = anchor;
  try {
    id = decodeURIComponent(anchor);
  } catch {
    // not valid percent-encoding: use it as written
  }
  const target = document.getElementById(id);
  if (target && ui.doc.contains(target)) {
    target.scrollIntoView();
    return true;
  }
  return false;
}

/** Render `currentPath` again. `keepScroll`: stay at the same reading position (reload); `anchor`: scroll to
 *  it; neither: go to the top. Resolves to the rendered path. */
async function load({ keepScroll = false, anchor = null } = {}) {
  const mine = ++latest;
  ui.status.textContent = "Rendering…";
  const scrollY = window.scrollY;
  try {
    const result = await renderDocument(currentPath);
    if (mine !== latest) return currentPath; // the user has already asked for another document
    currentPath = result.path;
    ui.path.textContent = result.path || "";
    document.title = result.path ? `${result.path} · mdq-reader` : "mdq-reader";
    showProblems(result.diagnostics);
    if (result.path === null) showMessage("Pick a document from the files list.");
    else showDocument(result.html);
    showOutline();
    markCurrentFile();
    if (!(anchor && scrollToAnchor(anchor))) window.scrollTo(0, keepScroll ? scrollY : 0);
    ui.status.textContent = result.path ? `Rendered ${new Date().toLocaleTimeString()}` : "";
  } catch (err) {
    if (mine !== latest) return currentPath;
    showProblems([{ code: err.code || "MDQ_READER_ERROR", message: err.message, path: null, line: null, column: null }]);
    ui.status.textContent = "Failed";
  }
  return currentPath;
}

// Browser Back/Forward move between documents: every history entry carries {path, anchor}. The address bar
// stays at "/" (plus "#anchor"): the reader has no URL routes, so Tauri (R7) can keep this as it is.
function remember(push, anchor) {
  const state = { path: currentPath, anchor: anchor || null };
  const url = window.location.pathname + (anchor ? `#${anchor}` : "");
  if (push) history.pushState(state, "", url);
  else history.replaceState(state, "", url);
}

/** Show another document of the project (root-relative path; a folder path ending in "/" opens its index
 *  document), optionally at `anchor`. */
export async function openDocument(path, anchor = null) {
  currentPath = path;
  remember(true, anchor);
  await load({ anchor });
  remember(false, anchor); // a folder may have opened its index document: record the real path
}

window.addEventListener("popstate", (e) => {
  const state = e.state;
  if (!state || !("path" in state)) return;
  if (state.path !== currentPath) {
    currentPath = state.path;
    load({ anchor: state.anchor });
  } else if (state.anchor) {
    scrollToAnchor(state.anchor);
  }
});

// Following a link inside the document to an anchor (#first-week) is plain browser behaviour; record which
// document that history entry belongs to.
window.addEventListener("hashchange", () => remember(false, window.location.hash.slice(1)));

// Links in a document were rewritten by the server (render/links.py): /view/... is another document of the
// project, /doc/... an image file, #... a place in this document; anything else is an external http(s) or
// mailto link, which opens outside the reader.
function onDocumentLink(e) {
  const link = e.target instanceof Element ? e.target.closest("a[href]") : null;
  if (!link || !ui.doc.contains(link)) return;
  const href = link.getAttribute("href");
  if (href.startsWith("#")) return;
  e.preventDefault();
  if (e.type === "auxclick" && e.button !== 1) return;
  if (href.startsWith("/view/")) {
    const hash = href.indexOf("#");
    const encoded = hash < 0 ? href.slice(6) : href.slice(6, hash);
    openDocument(decodeURIComponent(encoded), hash < 0 ? null : href.slice(hash + 1));
  } else {
    window.open(link.href, "_blank", "noopener,noreferrer");
  }
}
ui.doc.addEventListener("click", onDocumentLink);
ui.doc.addEventListener("auxclick", onDocumentLink);

function reload() {
  loadTree();
  return load({ keepScroll: true });
}

ui.reload.addEventListener("click", reload);
document.addEventListener("keydown", (e) => {
  const typing = e.target instanceof HTMLElement && e.target.closest("input, textarea, [contenteditable]");
  if (e.key === "r" && !e.metaKey && !e.ctrlKey && !e.altKey && !typing) {
    e.preventDefault();
    reload();
  }
});

loadTree();
load({ keepScroll: true }).then(() => remember(false, null));
