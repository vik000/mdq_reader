// R6.8 Package files in the Explorer. Victor (2026-12-17): see the files inside a `.mdq` package and click one to view
// or edit just that file. A package in the Explorer gets a fold arrow; unfolded, it lists its files (from the server's
// Package view, the same list as Data > Package). A document member opens in the reader (and can be edited, R13.7),
// a text member opens in the source view, other members are listed only. The reader's own data in the package
// (`.mdq-reader/`, its history) is never listed. Names come from the package: they are set as text, never as HTML.
//
// Packages unfolded in this tab are remembered while the tab lives (sessionStorage); the package of the document
// shown unfolds by itself. A render answer carries the same Package view, so the list is refreshed from it without
// asking the server again.
import { newMember, packageInfo } from "./api.js";
import { icon } from "./explorer.js";

const STORE_KEY = "mdq-reader-open-packages";
const shown = new Map(); // package path -> {li, toggle, list, path}
let actions = { openDocument: () => {}, openSource: () => {}, unsavedIn: () => false };
let current = null; // the path shown in the reader

function opened() {
  try {
    const list = JSON.parse(sessionStorage.getItem(STORE_KEY) || "[]");
    return new Set(Array.isArray(list) ? list.filter((p) => typeof p === "string") : []);
  } catch {
    return new Set();
  }
}

function remember(path, open) {
  const set = opened();
  if (open) set.add(path);
  else set.delete(path);
  try {
    sessionStorage.setItem(STORE_KEY, JSON.stringify([...set].slice(0, 500)));
  } catch {
    // storage full or off: not remembered
  }
}

/** `openDocument(path)` opens a document member, `openSource(path)` shows a text member, `unsavedIn(pkg)` says
 *  whether the editor holds unsaved changes to a file of package `pkg` (R6.9: save them before adding a file). */
export function initMembers(callbacks) {
  actions = { ...actions, ...callbacks };
}

/** The Explorer is being rebuilt: forget the old rows. */
export function resetMembers() {
  shown.clear();
}

/** Give the package row `row` (in `li`, for package `path`) a fold arrow and a list of its files. */
export function addMembers(li, row, path) {
  const toggle = document.createElement("button");
  toggle.type = "button";
  toggle.className = "fold";
  toggle.title = `Show the files in ${path}`;
  toggle.setAttribute("aria-label", `Files in ${path}`);
  toggle.setAttribute("aria-expanded", "false");
  const list = document.createElement("ul");
  list.className = "members";
  list.setAttribute("aria-label", `Files in ${path}`);
  list.hidden = true;
  row.prepend(toggle);
  li.append(list);
  const state = { li, toggle, list, path };
  shown.set(path, state);
  toggle.addEventListener("click", () => setOpen(state, toggle.getAttribute("aria-expanded") !== "true", true));
  if (opened().has(path)) setOpen(state, true, false);
}

async function setOpen(state, open, byUser) {
  state.toggle.setAttribute("aria-expanded", String(open));
  state.list.hidden = !open;
  if (byUser) remember(state.path, open);
  if (!open) return;
  if (!state.list.childElementCount) note(state, "Reading the package…");
  try {
    const answer = await packageInfo(state.path);
    fill(state, answer.package);
  } catch (err) {
    note(state, `Could not read the package: ${err.message}`);
  }
}

function note(state, text) {
  const li = document.createElement("li");
  li.className = "note";
  li.textContent = text;
  state.list.replaceChildren(li);
}

/** List the files of `pkg` (a Package view) under its row. */
function fill(state, pkg) {
  if (!pkg || pkg.state === "broken") {
    note(state, "The package cannot be opened: open it to see its problems.");
    return;
  }
  if (pkg.state !== "open") {
    note(state, "Locked: open the package to unlock it.");
    return;
  }
  const items = pkg.files.map((f) => {
    const li = document.createElement("li");
    li.className = `member member-${f.kind}`;
    const path = `${pkg.path}/${f.name}`;
    const opens = f.kind === "document" || f.kind === "text";
    const item = document.createElement(opens ? "button" : "span");
    const kind = f.kind === "document" ? "doc" : f.kind === "text" ? "data" : f.kind === "image" ? "image" : "other";
    item.append(icon(kind, f.name), document.createTextNode(f.name));
    item.dataset.path = path;
    if (opens) {
      item.type = "button";
      item.className = f.kind === "document" ? "file member-file" : "data-file member-file";
      item.title = f.kind === "document" ? `Open ${f.name}` : `Show ${f.name} (as text)`;
      if (f.name === pkg.manifest.entrypoint) item.title += " (the package's first page)";
      item.addEventListener("click", () => (f.kind === "document" ? actions.openDocument(path)
        : actions.openSource(path)));
    } else {
      item.className = "other-file";
      item.title = `${f.name} (not shown by the reader)`;
    }
    li.append(item);
    return li;
  });
  if (!items.length) {
    const empty = document.createElement("li");
    empty.className = "note";
    empty.textContent = "This package has no files.";
    items.push(empty);
  }
  if (!pkg.encrypted || pkg.key) items.push(newFileItem(pkg.path, (answer) => fill(state, answer.package))); // R6.9
  state.list.replaceChildren(...items);
  mark();
}

// --- R6.9 New file in a package ---------------------------------------------------------------------------------

/** "New file…" for package `pkg`, which turns into a name box: the last row of an unfolded package in the
 *  Explorer, and of the Package section in the Data pane (Victor, 2026-12-18: "create file there"). `onAdded(answer)`
 *  runs once the file is in the package, before it opens. */
export function newFileItem(pkg, onAdded = () => {}) {
  const li = document.createElement("li");
  li.className = "new-member";
  const button = document.createElement("button");
  button.type = "button";
  button.className = "new-file";
  button.textContent = "New file…";
  button.title = `Add a new file to ${pkg}`;
  button.addEventListener("click", () => {
    if (actions.unsavedIn(pkg)) {
      say(li, "Save your changes in this package first.");
      return;
    }
    const form = document.createElement("form");
    form.className = "new-member-form";
    const input = document.createElement("input");
    input.type = "text";
    input.name = "name";
    input.placeholder = "notes.md";
    input.setAttribute("aria-label", `Name of the new file in ${pkg}`);
    input.title = "A document (.md) unless you type another ending (.yaml, .json, .csv, .txt…); / makes folders";
    input.maxLength = 255;
    input.spellcheck = false;
    form.append(input);
    form.addEventListener("submit", (e) => {
      e.preventDefault();
      create(pkg, li, input, onAdded);
    });
    input.addEventListener("keydown", (e) => {
      if (e.key === "Escape") {
        e.preventDefault();
        e.stopPropagation();
        li.replaceChildren(button);
        button.focus();
      }
    });
    li.replaceChildren(form);
    input.focus();
  });
  li.append(button);
  return li;
}

function say(li, text) {
  let p = li.querySelector(".note");
  if (!p) {
    p = document.createElement("p");
    p.className = "note";
    p.setAttribute("role", "status");
    li.append(p);
  }
  p.textContent = text;
}

async function create(pkg, li, input, onAdded) {
  const name = input.value.trim();
  if (!name) {
    input.focus();
    return;
  }
  input.disabled = true;
  say(li, "Adding…");
  try {
    const answer = await newMember(pkg, name);
    onAdded(answer);
    if (/\.(md|mdq)$/i.test(answer.path)) await actions.openDocument(answer.path);
    else await actions.openSource(answer.path);
  } catch (err) {
    input.disabled = false;
    say(li, `Not added: ${err.message}`);
    input.focus();
  }
}

/** Mark the member shown in the reader. */
function mark() {
  for (const state of shown.values()) {
    for (const item of state.list.querySelectorAll(".member-file")) {
      if (item.dataset.path === current) item.setAttribute("aria-current", "page");
      else item.removeAttribute("aria-current");
    }
  }
}

/** The reader shows `path` now: unfold its package (if it is in one) and mark it. */
export function showCurrent(path) {
  current = path;
  for (const [pkg, state] of shown) {
    if (path && path.startsWith(`${pkg}/`) && state.toggle.getAttribute("aria-expanded") !== "true") {
      setOpen(state, true, false);
    }
  }
  mark();
}

/** A render answer's Package view (or null): refresh that package's list if it is unfolded. */
export function updateMembers(pkg) {
  if (!pkg) return;
  const state = shown.get(pkg.path);
  if (state && state.toggle.getAttribute("aria-expanded") === "true") fill(state, pkg);
}
