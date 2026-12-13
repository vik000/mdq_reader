// The page: a project's files on the left, one document and its problems on the right.
// All backend access goes through api.js.
import { packageInfo, renderDocument, source, tree } from "./api.js";
import { showData } from "./data.js";
import { enhance } from "./rich.js";
import { onSettingsSaved, showSettings } from "./settings.js";
import { sourcesSection } from "./sources.js";
import { initPermission } from "./permission.js";
import { packageSection, size } from "./package.js";
import { initUnlock } from "./unlock.js";
import "./audit.js"; // R5.5: adds the audit log to the Settings view

// Look up our own elements once, before any document HTML is inserted, so ids inside a document can never
// shadow them.
const ui = {
  path: document.getElementById("mdqr-path"),
  status: document.getElementById("mdqr-status"),
  reload: document.getElementById("mdqr-reload"),
  plain: document.getElementById("mdqr-plain"),
  root: document.getElementById("mdqr-root"),
  tree: document.getElementById("mdqr-tree"),
  treeNote: document.getElementById("mdqr-tree-note"),
  problems: document.getElementById("mdqr-problems"),
  problemCount: document.getElementById("mdqr-problem-count"),
  problemList: document.getElementById("mdqr-problem-list"),
  doc: document.getElementById("mdqr-document"),
  viewSource: document.getElementById("mdqr-view-source"),
  source: document.getElementById("mdqr-source"),
  sourcePath: document.getElementById("mdqr-source-path"),
  sourceNote: document.getElementById("mdqr-source-note"),
  sourceText: document.getElementById("mdqr-source-text"),
  sourceClose: document.getElementById("mdqr-source-close"),
  outline: document.getElementById("mdqr-outline"),
  outlineList: document.getElementById("mdqr-outline-list"),
  data: document.getElementById("mdqr-data"),
  dataToggle: document.getElementById("mdqr-data-toggle"),
  calc: document.getElementById("mdqr-calc"),
  settings: document.getElementById("mdqr-settings"),
  settingsToggle: document.getElementById("mdqr-settings-toggle"),
  settingsClose: document.getElementById("mdqr-settings-close"),
};

const OUTLINE_LEVELS = "h1[id], h2[id], h3[id]";

let currentPath = null; // null = the launch document
let mode = sessionStorage.getItem("mdq-reader-mode") === "plain" ? "plain" : "rich"; // R3.1
let latest = 0; // number of the newest render request; answers to older ones are dropped
const fileButtons = new Map(); // root-relative path -> its button in the files list
const packageLists = new Map(); // R6.6: package path -> {li, toggle, list} in the files list
const expanded = new Set(); // packages the user opened in the files list (kept across Reload)

// R4: what the user typed for each document's inputs ({path: {name: text}}), kept for this tab.
const INPUTS_KEY = "mdq-reader-inputs";
const inputValues = JSON.parse(sessionStorage.getItem(INPUTS_KEY) || "{}");
let dataShown = sessionStorage.getItem("mdq-reader-data") !== "hidden";
// R4.4: the valuation time for currency conversions, for every document in this tab; null = latest observation.
let valuation = sessionStorage.getItem("mdq-reader-valuation");

// R4.5: show the calc blocks' source (with their results) in the document; remembered for this tab.
let showCalc = sessionStorage.getItem("mdq-reader-calc") === "shown";

function toggleCalc() {
  showCalc = !showCalc;
  sessionStorage.setItem("mdq-reader-calc", showCalc ? "shown" : "hidden");
  ui.calc.setAttribute("aria-pressed", String(showCalc));
  return load({ keepScroll: true });
}

function setValuation(next) {
  valuation = next;
  if (next === null) sessionStorage.removeItem("mdq-reader-valuation");
  else sessionStorage.setItem("mdq-reader-valuation", next);
  return load({ keepScroll: true });
}
let dataAvailable = false;

function inputsFor(path) {
  return (path !== null && inputValues[path]) || {};
}

function applyInputs(path, values) {
  inputValues[path] = values;
  sessionStorage.setItem(INPUTS_KEY, JSON.stringify(inputValues));
  return load({ keepScroll: true });
}

function updateDataPanel() {
  ui.data.hidden = !(dataShown && dataAvailable);
  ui.dataToggle.setAttribute("aria-pressed", String(dataShown));
  ui.dataToggle.disabled = !dataAvailable;
}

function toggleData() {
  dataShown = !dataShown;
  sessionStorage.setItem("mdq-reader-data", dataShown ? "shown" : "hidden");
  updateDataPanel();
}

function where(d) {
  return [d.path, d.line, d.column].filter((x) => x !== null && x !== undefined).join(":");
}

function showProblems(diagnostics) {
  ui.problemList.replaceChildren(
    ...diagnostics.map((d) => {
      const li = document.createElement("li");
      li.className = d.severity === "warning" ? "warning" : "error";
      const code = document.createElement("code");
      code.textContent = d.code;
      // A problem with a file opens that file's source at the problem (R2.4).
      const loc = document.createElement(d.path ? "button" : "span");
      loc.className = "where";
      loc.textContent = where(d);
      if (d.path) {
        loc.type = "button";
        loc.title = "Show this place in the source";
        loc.addEventListener("click", () => openSource(d.path, d.line, d.column));
      }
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

/** The diagnostic mdq gives for a host-supplied variable without a value (R4.8). */
function isMissingInput(d) {
  return d.code === "MDQ_SOURCE_UNRESOLVED" && d.hint && d.hint.includes("under Inputs");
}

/** The diagnostics R5.2 turns into a card: a sourced value not recorded yet, or recorded for an older declaration. */
function isMissingSource(d) {
  return d.code === "MDQ_SOURCE_UNRESOLVED" && d.hint && d.hint.includes("under Sources");
}

/** R5.2: a document whose network values are not recorded yet says so: nothing was fetched, and how to refresh. */
function showNeedsRefresh(names, sources) {
  const box = document.createElement("div");
  box.className = "mdqr-needs-inputs mdqr-needs-refresh";
  const title = document.createElement("p");
  title.className = "title";
  title.textContent = "This document gets values from the network";
  const what = document.createElement("p");
  const hosts = [...new Set(sources.filter((s) => names.includes(s.name) && s.host).map((s) => s.host))];
  names.forEach((n, i) => {
    const code = document.createElement("code");
    code.textContent = n;
    what.append(i === 0 ? "" : i === names.length - 1 ? " and " : ", ", code);
  });
  what.append(names.length === 1 ? " is not recorded yet" : " are not recorded yet");
  if (hosts.length) what.append(` (from ${hosts.join(", ")})`);
  what.append(". Nothing has been fetched: opening a document never uses the network.");
  const how = document.createElement("p");
  how.textContent = "To record them, approve this document and press Refresh under Sources, on the right.";
  box.append(title, what, how);
  ui.doc.replaceChildren(box);
}

/** R6.4: a document in an encrypted package says so, and where to unlock it. */
function showNeedsKey(pkg) {
  const box = document.createElement("div");
  box.className = "mdqr-needs-inputs mdqr-needs-key";
  const title = document.createElement("p");
  title.className = "title";
  title.textContent = "This package is encrypted";
  const what = document.createElement("p");
  what.textContent = `${pkg.path} can only be shown with its key. Give its passphrase or age identity under `
    + "Package, on the right. Nothing in it has been read.";
  box.append(title, what);
  ui.doc.replaceChildren(box);
}

/** The diagnostic that only says an encrypted package needs its key (shown as a card instead). */
function isMissingKey(d) {
  return d.code === "MDQ_SECURITY_DENIED" && d.hint && d.hint.startsWith("Unlock the package");
}

/** R4.8: a document that waits for the user's values says so, instead of showing an error and an empty page. */
function showNeedsInputs(names) {
  const box = document.createElement("div");
  box.className = "mdqr-needs-inputs";
  const title = document.createElement("p");
  title.className = "title";
  title.textContent = "This document needs a few values from you";
  const what = document.createElement("p");
  what.append("Fill in ");
  names.forEach((n, i) => {
    const code = document.createElement("code");
    code.textContent = n;
    what.append(i === 0 ? "" : i === names.length - 1 ? " and " : ", ", code);
  });
  what.append(" under Inputs on the right, then press Apply.");
  box.append(title, what);
  ui.doc.replaceChildren(box);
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
    delete ui.doc.dataset.rich;
    if (mode === "rich") enhance(ui.doc); // maths and diagrams, typeset in the browser (R3.5, R3.6)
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
    // R6.2: a package is current while one of its documents is shown (report.mdq/sections/costs.md)
    const inside = button.dataset.package === "true" && currentPath && currentPath.startsWith(`${path}/`);
    if (path === currentPath || inside) button.setAttribute("aria-current", "page");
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
      li.className = entry.kind === "package" ? "doc package" : "doc";
      if (entry.kind === "package") {
        // R6.6: a package expands like a folder; its files are fetched when it is first opened
        const toggle = document.createElement("button");
        toggle.type = "button";
        toggle.className = "toggle";
        toggle.setAttribute("aria-expanded", "false");
        toggle.title = `Show the files in ${entry.path}`;
        toggle.textContent = "▸";
        toggle.addEventListener("click", () => togglePackage(entry.path));
        const list = document.createElement("ul");
        list.className = "members";
        list.hidden = true;
        packageLists.set(entry.path, { li, toggle, list, filled: false });
        li.append(toggle);
        li.classList.add("has-toggle");
      }
      const button = document.createElement("button");
      button.type = "button";
      button.className = "file";
      button.title = entry.kind === "package" ? `${entry.path} (package)` : entry.path;
      button.textContent = name;
      button.dataset.package = String(entry.kind === "package");
      button.addEventListener("click", () => openDocument(entry.path));
      li.append(button);
      if (entry.kind === "package") li.append(packageLists.get(entry.path).list); // R6.6: its files, below it
      fileButtons.set(entry.path, button);
    }
    parent.append(li);
  }
  markCurrentFile();
}

// --- package explorer (R6.6) --------------------------------------------------------------------------------

function memberItem(pkg, f) {
  const li = document.createElement("li");
  li.className = `member member-${f.kind}`;
  const path = `${pkg.path}/${f.name}`;
  const name = document.createElement(f.kind === "document" || f.kind === "text" ? "button" : "span");
  name.className = "file";
  name.textContent = f.name;
  name.title = `${f.name} · ${size(f.size)}${f.name === pkg.manifest.entrypoint ? " · entrypoint" : ""}`;
  if (f.kind === "document" || f.kind === "text") {
    name.type = "button";
    name.addEventListener("click", () => (f.kind === "document" ? openDocument(path) : openSource(path)));
    if (f.kind === "document") fileButtons.set(path, name);
  }
  if (f.name === pkg.manifest.entrypoint) li.classList.add("entrypoint");
  li.append(name);
  return li;
}

/** Fill a package's list in the files list from its Package view (a render answer's, or /api/package's). */
function fillPackage(pkg) {
  const entry = packageLists.get(pkg.path);
  if (!entry) return;
  for (const p of [...fileButtons.keys()]) if (p.startsWith(`${pkg.path}/`)) fileButtons.delete(p);
  if (pkg.state === "open") {
    entry.list.replaceChildren(...pkg.files.map((f) => memberItem(pkg, f)));
  } else {
    const li = document.createElement("li");
    li.className = "note";
    li.textContent = pkg.state === "locked" ? "encrypted: open it to unlock" : "cannot be opened";
    entry.list.replaceChildren(li);
  }
  entry.filled = pkg.state === "open";
  markCurrentFile();
}

function showPackage(path, open) {
  const entry = packageLists.get(path);
  if (!entry) return;
  entry.list.hidden = !open;
  entry.toggle.setAttribute("aria-expanded", String(open));
  entry.toggle.textContent = open ? "▾" : "▸";
  if (open) expanded.add(path);
  else expanded.delete(path);
}

async function togglePackage(path) {
  const entry = packageLists.get(path);
  if (!entry) return;
  const open = entry.list.hidden;
  showPackage(path, open);
  if (open && !entry.filled) {
    try {
      const r = await packageInfo(path);
      if (r.package) fillPackage(r.package);
    } catch (err) {
      entry.list.replaceChildren(Object.assign(document.createElement("li"), { className: "note",
        textContent: `Could not list it: ${err.message}` }));
    }
  }
}

async function loadTree() {
  try {
    const result = await tree();
    ui.root.textContent = result.root || "Files";
    packageLists.clear();
    buildTree(result.entries);
    // keep open what was open, and the package of the document shown (if the tree arrived after the document)
    for (const path of packageLists.keys()) if (currentPath && currentPath.startsWith(`${path}/`)) expanded.add(path);
    for (const path of [...expanded]) {
      if (packageLists.has(path)) {
        expanded.delete(path);
        togglePackage(path);
      }
    }
    ui.treeNote.hidden = !(result.truncated || result.entries.length === 0);
    ui.treeNote.textContent = result.truncated
      ? "Too many files: only the first ones are listed."
      : "No .md or .mdq documents in this folder.";
  } catch (err) {
    ui.treeNote.hidden = false;
    ui.treeNote.textContent = `Could not list the files: ${err.message}`;
  }
}

// --- source view (R2.4) -------------------------------------------------------------------------------------

let sourceRequest = 0;
let shownSource = null; // [path, line, column] in the source view, so Reload can show it again

/** One line of source as text, with the character at `column` (1-based, in Unicode code points, as mdq counts)
 *  wrapped in <mark>. Text only: the file's content is never parsed as HTML. */
function sourceLine(text, number, line, column) {
  const span = document.createElement("span");
  span.className = "line";
  span.dataset.line = String(number);
  if (number !== line) {
    span.textContent = text;
    return span;
  }
  span.classList.add("hit");
  const chars = Array.from(text);
  if (column && column >= 1 && column <= chars.length) {
    const mark = document.createElement("mark");
    mark.textContent = chars[column - 1];
    span.append(chars.slice(0, column - 1).join(""), mark, chars.slice(column).join(""));
  } else {
    span.textContent = text;
  }
  return span;
}

/** Show the source of root-relative `path`, scrolled to `line` (and `column`) if given. */
async function openSource(path, line = null, column = null) {
  closeSettings();
  const mine = ++sourceRequest;
  shownSource = [path, line, column];
  ui.sourcePath.textContent = path;
  ui.sourceNote.textContent = "Loading…";
  ui.sourceText.replaceChildren();
  ui.doc.hidden = true;
  ui.source.hidden = false;
  ui.viewSource.setAttribute("aria-pressed", "true");
  try {
    const result = await source(path);
    if (mine !== sourceRequest) return;
    if (result.text === null) {
      const d = result.diagnostics[0] || { message: "cannot show this file" };
      ui.sourceNote.textContent = `Cannot show it: ${d.message}`;
      return;
    }
    ui.sourcePath.textContent = result.path;
    const lines = result.text.replace(/\r\n?/g, "\n").split("\n");
    if (lines.length > 1 && lines[lines.length - 1] === "") lines.pop();
    // A fragment, not replaceChildren(...lines): spreading 100,000+ lines would exceed the argument limit.
    const fragment = document.createDocumentFragment();
    lines.forEach((text, i) => fragment.append(sourceLine(text, i + 1, line, column)));
    ui.sourceText.replaceChildren(fragment);
    const where = line ? `line ${line}${column ? `, column ${column}` : ""}` : "";
    ui.sourceNote.textContent = [where, result.truncated ? "file too big: only its beginning is shown" : ""]
      .filter(Boolean).join(" · ");
    const hit = ui.sourceText.querySelector(".hit");
    if (hit) hit.scrollIntoView({ block: "center" });
    else window.scrollTo(0, 0);
  } catch (err) {
    if (mine === sourceRequest) ui.sourceNote.textContent = `Cannot show it: ${err.message}`;
  }
}

function closeSource() {
  sourceRequest++;
  ui.source.hidden = true;
  ui.doc.hidden = false;
  ui.viewSource.setAttribute("aria-pressed", "false");
}

function toggleSource() {
  if (!ui.source.hidden) closeSource();
  else if (currentPath) openSource(currentPath);
}

ui.viewSource.addEventListener("click", toggleSource);

// --- settings view (R5.1) -----------------------------------------------------------------------------------

function openSettings() {
  closeSource();
  ui.doc.hidden = true;
  ui.settings.hidden = false;
  ui.settingsToggle.setAttribute("aria-pressed", "true");
  window.scrollTo(0, 0);
  return showSettings();
}

function closeSettings() {
  if (ui.settings.hidden) return;
  ui.settings.hidden = true;
  ui.doc.hidden = false;
  ui.settingsToggle.setAttribute("aria-pressed", "false");
}

function toggleSettings() {
  if (ui.settings.hidden) openSettings();
  else closeSettings();
}

ui.settingsToggle.addEventListener("click", toggleSettings);
ui.settingsClose.addEventListener("click", closeSettings);
onSettingsSaved(() => load({ keepScroll: true })); // the open document's permission may have changed
initPermission({ onChanged: () => load({ keepScroll: true }), onOpenSettings: openSettings });
initUnlock({ onChanged: () => load({ keepScroll: true }) }); // R6.4
ui.outline.addEventListener("click", (e) => {
  if (e.target instanceof Element && e.target.closest("a")) closeSource(); // a heading is in the document view
});
ui.sourceClose.addEventListener("click", closeSource);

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
    // A heading inside a closed :::details (R3.3) is hidden: open every details around it first.
    for (let d = target.closest("details"); d; d = d.parentElement.closest("details")) d.open = true;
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
    const asked = currentPath;
    const result = await renderDocument(currentPath, mode, {
      inputs: inputsFor(currentPath), valuation, showCalc,
    });
    if (mine !== latest) return currentPath; // the user has already asked for another document
    currentPath = result.path;
    if (asked === null && result.path !== null && Object.keys(inputsFor(result.path)).length) {
      // The launch document (asked for without a path, e.g. after reloading the tab) has inputs typed earlier
      // in this tab: render it again with them.
      return load({ keepScroll, anchor });
    }
    const shownPath = result.path;
    if (result.package) {
      // R6.6: the open document's package is expanded in the files list (its files come with the answer)
      if (result.package.state === "open" || !packageLists.get(result.package.path)?.filled) fillPackage(result.package);
      showPackage(result.package.path, true);
    }
    dataAvailable = showData(ui.data, result, {
      inputValues: inputsFor(shownPath),
      onApply: (values) => applyInputs(shownPath, values),
      onOpenSource: (path, line) => openSource(path, line),
      onValuation: setValuation,
      extra: [packageSection, sourcesSection],
    });
    const needs = result.needs_inputs || [];
    const refresh = result.needs_refresh || [];
    const needsKey = result.needs_key === true;
    if (needs.length || refresh.length || needsKey) {
      // R4.8, R5.2: the document only waits for values (from the user, or from a refresh). Not a failure: say
      // what is needed, panel open.
      dataShown = true;
    }
    updateDataPanel();
    if (needs.length) ui.data.querySelector(".mdqr-inputs .missing")?.focus();
    if (needsKey) ui.data.querySelector(".mdqr-unlock .passphrase")?.focus();
    ui.path.textContent = result.path || "";
    document.title = result.path ? `${result.path} · mdq-reader` : "mdq-reader";
    showProblems(result.diagnostics.filter((d) => !(needs.length && isMissingInput(d))
      && !(refresh.length && isMissingSource(d)) && !(needsKey && isMissingKey(d))));
    if (result.path === null) showMessage("Pick a document from the files list.");
    else if (needsKey) showNeedsKey(result.package);
    else if (needs.length) showNeedsInputs(needs);
    else if (refresh.length) showNeedsRefresh(refresh, result.sources.declared);
    else showDocument(result.html);
    showOutline();
    markCurrentFile();
    if (!(anchor && scrollToAnchor(anchor))) window.scrollTo(0, keepScroll ? scrollY : 0);
    ui.status.textContent = result.path ? `Rendered ${new Date().toLocaleTimeString()}` : "";
    // An mdq without the `rich` export profile flattens details, columns, callouts and highlights itself.
    ui.status.title = mode === "rich" && !result.rich_profile
      ? "This mdq has no 'rich' export profile: details, columns, callouts and highlights show as plain Markdown."
      : "";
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
  closeSource();
  closeSettings();
  currentPath = path;
  remember(true, anchor);
  await load({ anchor });
  remember(false, anchor); // a folder may have opened its index document: record the real path
}

window.addEventListener("popstate", (e) => {
  const state = e.state;
  if (!state || !("path" in state)) return;
  if (state.path !== currentPath) {
    closeSource();
    closeSettings();
    currentPath = state.path;
    load({ anchor: state.anchor });
  } else if (state.anchor) {
    scrollToAnchor(state.anchor);
  }
});

// Following a link inside the document to an anchor (#first-week) is plain browser behaviour; record which
// document that history entry belongs to.
window.addEventListener("hashchange", () => {
  const anchor = window.location.hash.slice(1);
  if (anchor) scrollToAnchor(anchor); // also opens a closed :::details holding it (R3.3)
  remember(false, anchor);
});

// Links in a document were rewritten by the server (render/links.py): /view/... is another document of the
// project, /source/... a data file shown as text, /doc/... an image file, #... a place in this document; anything else is an external http(s) or
// mailto link, which opens outside the reader.
function onDocumentLink(e) {
  const link = e.target instanceof Element ? e.target.closest("a[href]") : null;
  if (!link || !ui.doc.contains(link)) return;
  const href = link.getAttribute("href");
  if (href.startsWith("#")) return;
  e.preventDefault();
  if (e.type === "auxclick" && e.button !== 1) return;
  if (href.startsWith("/source/")) {
    openSource(decodeURIComponent(href.slice(8).split("#")[0]));
  } else if (href.startsWith("/view/")) {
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
  if (!ui.source.hidden && shownSource) openSource(...shownSource);
  return load({ keepScroll: true });
}

ui.reload.addEventListener("click", reload);

/** Rich content or mdq's plain-Markdown fallbacks (R3.1). Remembered for this tab. */
function setMode(next) {
  mode = next;
  sessionStorage.setItem("mdq-reader-mode", mode);
  ui.plain.setAttribute("aria-pressed", String(mode === "plain"));
  document.body.classList.toggle("mdqr-plain", mode === "plain");
}

function toggleMode() {
  setMode(mode === "plain" ? "rich" : "plain");
  return load({ keepScroll: true });
}

setMode(mode);
ui.plain.addEventListener("click", toggleMode);
ui.dataToggle.addEventListener("click", toggleData);
ui.calc.setAttribute("aria-pressed", String(showCalc));
ui.calc.addEventListener("click", toggleCalc);
document.addEventListener("keydown", (e) => {
  const typing = e.target instanceof HTMLElement && e.target.closest("input, textarea, [contenteditable]");
  if (e.metaKey || e.ctrlKey || e.altKey || typing) return;
  if (e.key === "r") {
    e.preventDefault();
    reload();
  } else if (e.key === "p") {
    e.preventDefault();
    toggleMode();
  } else if (e.key === "c") {
    e.preventDefault();
    toggleCalc();
  } else if (e.key === "d") {
    e.preventDefault();
    toggleData();
  } else if (e.key === "s") {
    e.preventDefault();
    toggleSource();
  } else if (e.key === ",") {
    e.preventDefault();
    toggleSettings();
  } else if (e.key === "Escape" && !ui.source.hidden) {
    closeSource();
  } else if (e.key === "Escape" && !ui.settings.hidden) {
    closeSettings();
  }
});

loadTree();
load({ keepScroll: true }).then(() => remember(false, null));
