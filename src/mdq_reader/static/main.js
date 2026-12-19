// The page: a project's files on the left, one document and its problems on the right.
// All backend access goes through api.js.
import { ApiError, deleteDraft, getDraft, putDraft, renderDocument, saveFile, source, trashEntry, tree } from "./api.js";
import { askDesktop, inDesktopApp } from "./desktop.js";
import { showData } from "./data.js";
import { usesSection } from "./uses.js";
import { enhance } from "./rich.js";
import { onSettingsSaved, showSettings } from "./settings.js";
import { sourcesSection } from "./sources.js";
import { initPermission } from "./permission.js";
import { initPackage, packageSection } from "./package.js";
import { initUnlock } from "./unlock.js";
import "./audit.js"; // R5.5: adds the audit log to the Settings view
import "./appearance.js"; // R10.2: Light, Dark or System
import { toggleSidePane } from "./activity.js";
import { foldedFolders, icon, opensInApp, saveFolded } from "./explorer.js";
import { addMembers, initMembers, resetMembers, showCurrent, updateMembers } from "./members.js";
import "./projects.js"; // R9.3: fills the Projects view
import { initDrop } from "./drop.js";
import { initVersions, restoreShown, showCompare, showVersions, when } from "./versions.js";
import { initEditor } from "./editor.js";
import { initWatch } from "./watch.js";
import { initFiles, startNewDocument } from "./files.js";
import { initTreeMenu, rowOf } from "./treemenu.js";
import { initMove, openMoveMenu } from "./move.js";
import { hasBlocks, initBlocks } from "./blocks.js";
import { initProperties } from "./properties.js";
import { initSide } from "./side.js";

// Look up our own elements once, before any document HTML is inserted, so ids inside a document can never
// shadow them.
const ui = {
  path: document.getElementById("mdqr-path"),
  status: document.getElementById("mdqr-status"),
  reload: document.getElementById("mdqr-reload"),
  view: document.getElementById("mdqr-view"), // R14.8: Rendered | MD native | Source
  viewButtons: [...document.querySelectorAll("#mdqr-view button")],
  lock: document.getElementById("mdqr-lock"), // R14.8: the edit lock
  split: document.getElementById("mdqr-split"), // R14.8: source beside the rendered page
  root: document.getElementById("mdqr-root"),
  tree: document.getElementById("mdqr-tree"),
  treeNote: document.getElementById("mdqr-tree-note"),
  problems: document.getElementById("mdqr-problems"),
  problemCount: document.getElementById("mdqr-problem-count"),
  problemList: document.getElementById("mdqr-problem-list"),
  doc: document.getElementById("mdqr-document"),
  blocks: document.getElementById("mdqr-blocks"), // R15.1: the block surface (an unlocked rendered view)
  blocksNote: document.getElementById("mdqr-blocks-note"),
  source: document.getElementById("mdqr-source"),
  sourcePath: document.getElementById("mdqr-source-path"),
  sourceNote: document.getElementById("mdqr-source-note"),
  sourceText: document.getElementById("mdqr-source-text"),
  sourceClose: document.getElementById("mdqr-source-close"),
  outline: document.getElementById("mdqr-outline"),
  outlineList: document.getElementById("mdqr-outline-list"),
  outlineEmpty: document.getElementById("mdqr-outline-empty"),
  data: document.getElementById("mdqr-data"),
  dataToggle: document.getElementById("mdqr-data-toggle"),
  right: document.getElementById("mdqr-right"),
  tabOutline: document.getElementById("mdqr-tab-outline"),
  tabData: document.getElementById("mdqr-tab-data"),
  tabVersions: document.getElementById("mdqr-tab-versions"), // R12.3
  tabProperties: document.getElementById("mdqr-tab-properties"), // R18.2
  properties: document.getElementById("mdqr-properties"),
  versions: document.getElementById("mdqr-versions"),
  versionBanner: document.getElementById("mdqr-version-banner"),
  versionText: document.getElementById("mdqr-version-text"),
  versionBack: document.getElementById("mdqr-version-back"),
  versionRestore: document.getElementById("mdqr-version-restore"), // R12.5
  compare: document.getElementById("mdqr-compare"), // R12.4
  compareTitle: document.getElementById("mdqr-compare-title"),
  compareNote: document.getElementById("mdqr-compare-note"),
  compareBody: document.getElementById("mdqr-compare-body"),
  compareClose: document.getElementById("mdqr-compare-close"),
  calc: document.getElementById("mdqr-calc"),
  settings: document.getElementById("mdqr-settings"),
  settingsToggle: document.getElementById("mdqr-activity-settings"), // R11.2: the gear at the bottom of the activity bar
  settingsClose: document.getElementById("mdqr-settings-close"),
  content: document.querySelector(".content"),
  edit: document.getElementById("mdqr-edit"), // R13.1
  editPath: document.getElementById("mdqr-edit-path"),
  editNote: document.getElementById("mdqr-edit-note"),
  editHost: document.getElementById("mdqr-editor"),
  editClose: document.getElementById("mdqr-edit-close"),
  editMessage: document.getElementById("mdqr-edit-message"), // R13.3
  editSave: document.getElementById("mdqr-edit-save"),
  editBanner: document.getElementById("mdqr-edit-banner"),
  editFile: document.getElementById("mdqr-edit-file"), // R13.5
  sourceEdit: document.getElementById("mdqr-source-edit"),
};

const OUTLINE_LEVELS = "h1[id], h2[id], h3[id]";

// R8.4: the address carries the document being read (`/?doc=guides/setup.md`) unless it is the launch document,
// so reloading the page (or a desktop window, R8.4/R8.5) comes back to the same document. Only a hint: the server
// still checks the path against the root, as for any other request.
let currentPath = new URLSearchParams(window.location.search).get("doc"); // null = the launch document
let launchPath = null; // the launch document's real path, once known
let mode = sessionStorage.getItem("mdq-reader-mode") === "plain" ? "plain" : "rich"; // R3.1
let latest = 0; // number of the newest render request; answers to older ones are dropped
const fileButtons = new Map(); // root-relative path -> its button in the files list

// R4: what the user typed for each document's inputs ({path: {name: text}}), kept for this tab.
const INPUTS_KEY = "mdq-reader-inputs";
const inputValues = JSON.parse(sessionStorage.getItem(INPUTS_KEY) || "{}");
// R11.1: the right pane (outline and data tabs) is shown or hidden as a whole (D); remembered for this tab. The tab
// last picked is remembered on this computer (localStorage); a document that waits for values opens Data.
let dataShown = sessionStorage.getItem("mdq-reader-data") !== "hidden";
const TAB_KEY = "mdq-reader-right-tab";
const RIGHT_TABS = ["outline", "data", "properties", "versions"];
let rightTab = RIGHT_TABS.includes(localStorage.getItem(TAB_KEY)) ? localStorage.getItem(TAB_KEY) : "data";
let outlineAvailable = false;
// R6.7: the Outline tab can always be clicked (a page with fewer than two headings says so). Such a short outline is
// shown only when the user picked it for this document; otherwise the pane opens on another tab, as before.
let outlinePickedFor = undefined;
// R12.3: the older version shown ("original", "v0001", ...), read-only; null = the document as it is now. Not kept
// across documents: opening another document (or going Back) shows it as it is now.
let version = null;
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

/** The tabs this document has. Versions (R12.3) and Properties (R18.2) exist for every document. */
function availableTabs() {
  const any = currentPath !== null;
  return { outline: any, data: dataAvailable, properties: any, versions: any };
}

/** The tabs that may open by themselves: an outline of fewer than two headings only once picked here (R6.7). */
function showableTabs() {
  const available = availableTabs();
  return { ...available, outline: outlineAvailable || (available.outline && outlinePickedFor === currentPath) };
}

/** The right pane's tab to show: the one picked, if this document has it, else Data or Outline. Versions and
 *  Properties are shown only when picked: a document with no outline and no data opens with the pane closed. */
function visibleTab() {
  const available = showableTabs();
  return available[rightTab] ? rightTab
    : RIGHT_TABS.find((t) => available[t] && t !== "versions" && t !== "properties") || null;
}

function updateDataPanel() {
  const available = availableTabs();
  const tab = visibleTab();
  const wasProperties = !ui.properties.hidden;
  ui.right.hidden = !(dataShown && tab);
  ui.outline.hidden = tab !== "outline";
  ui.data.hidden = tab !== "data";
  ui.properties.hidden = tab !== "properties";
  ui.versions.hidden = tab !== "versions";
  if (!wasProperties && !ui.right.hidden && tab === "properties") properties.refresh(); // R18.2: read when shown
  for (const [name, button] of [["outline", ui.tabOutline], ["data", ui.tabData], ["properties", ui.tabProperties],
    ["versions", ui.tabVersions]]) {
    button.setAttribute("aria-selected", String(tab === name));
    button.disabled = !available[name];
  }
  ui.dataToggle.setAttribute("aria-pressed", String(dataShown && tab !== null));
  ui.dataToggle.disabled = !tab && !available.versions;
}

/** R11.1: show a tab of the right pane (opening the pane). `remember`: the user picked it. */
function showRightTab(tab, { remember = true } = {}) {
  rightTab = tab;
  if (remember) localStorage.setItem(TAB_KEY, tab);
  if (tab === "outline") outlinePickedFor = currentPath; // R6.7: shown even with no headings yet
  dataShown = true;
  sessionStorage.setItem("mdq-reader-data", "shown");
  updateDataPanel();
}

function toggleData() {
  if (visibleTab() === null) {
    // R18.6: a document with no outline and no data (a new one) opens its Properties, to add metadata
    if (currentPath !== null) showRightTab("properties", { remember: false });
    return;
  }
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
        loc.addEventListener("click", () => {
          // R13.2/R13.5: while editing, a file of the document opens in the editor, at the place
          if (editing && editable(d.path)) editAt(d.path, d.line, d.column);
          else openSource(d.path, d.line, d.column);
        });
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

/** R13.2: the preview shows the last text that compiled; say so while the text in the editor does not. */
function markPreviewStale() {
  ui.doc.classList.add("stale");
  ui.doc.dataset.staleNote = "Preview of the last version that compiled: see the problems above.";
}

function showDocument(html) {
  ui.doc.classList.remove("stale");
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
  ui.outlineEmpty.hidden = headings.length > 0; // R6.7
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
  outlineAvailable = headings.length >= 2;
  updateDataPanel();
}

function markCurrentFile() {
  revealCurrentFile();
  for (const [path, button] of fileButtons) {
    // R6.2: a package is current while one of its documents is shown (report.mdq/sections/costs.md)
    const inside = button.dataset.package === "true" && currentPath && currentPath.startsWith(`${path}/`);
    if (path === currentPath || inside) button.setAttribute("aria-current", "page");
    else button.removeAttribute("aria-current");
  }
  showCurrent(currentPath); // R6.8: the member shown, in its unfolded package
}

// --- files list ---------------------------------------------------------------------------------------------

// R9.2 Explorer: every file and folder of the project, at any depth, each with an icon. Documents (and packages)
// open in the reader, data files in the source view, pictures in the page (R20.3); other files open in their
// own app in the desktop app when harmless, else they are only listed. Folders
// fold and unfold; the folded ones are remembered per project, and the current document's folders always open.
let projectName = "";
let folded = new Set();
const folderDetails = new Map(); // folder path -> its <details>

function fileEntry(entry, name) {
  const opens = entry.kind === "doc" || entry.kind === "package";
  // R20.3: pictures show in the page; other files open in their own app (desktop app, harmless kinds only)
  const inApp = entry.kind === "other" && desktopApp && opensInApp(name);
  const clickable = opens || entry.kind === "data" || entry.kind === "image" || inApp;
  const item = document.createElement(clickable ? "button" : "span");
  item.append(icon(entry.kind, name), document.createTextNode(name));
  if (clickable) item.type = "button";
  if (opens) {
    item.className = "file";
    item.title = entry.kind === "package" ? `${entry.path} (package)` : entry.path;
    item.dataset.package = String(entry.kind === "package");
    item.addEventListener("click", () => openDocument(entry.path));
    fileButtons.set(entry.path, item);
  } else if (entry.kind === "data") {
    item.className = "data-file";
    item.title = `${entry.path} (shown as text)`;
    item.addEventListener("click", () => openSource(entry.path));
  } else if (entry.kind === "image") {
    item.className = "image-file";
    item.title = `${entry.path} (shown in the page)`;
    item.addEventListener("click", () => openImage(entry.path));
  } else if (inApp) {
    item.className = "other-file opens";
    item.title = `${entry.path} (opens in its own app)`;
    item.addEventListener("click", () => askDesktop("open-file", { path: entry.path }));
  } else {
    item.className = "other-file";
    item.title = `${entry.path} (not shown by the reader${desktopApp ? "; right-click: Reveal in Finder" : ""})`;
  }
  return item;
}

/** R20.3: show the picture `path` of the project in the source pane (read-only, like a data file). */
function openImage(path) {
  closeEdit();
  closeSettings();
  closeCompare();
  ++sourceRequest;
  shownSource = null;
  ui.sourcePath.textContent = path;
  ui.sourceNote.textContent = "Picture";
  ui.sourceEdit.hidden = true;
  const img = document.createElement("img");
  img.className = "file-image";
  img.alt = path.slice(path.lastIndexOf("/") + 1);
  img.src = `/doc/${path.split("/").map(encodeURIComponent).join("/")}`;
  img.addEventListener("error", () => {
    ui.sourceNote.textContent = "Cannot show this picture.";
  });
  ui.sourceText.replaceChildren(img);
  ui.doc.hidden = !split;
  ui.source.hidden = false;
  showView();
  if (!split) window.scrollTo(0, 0);
}

function buildTree(entries) {
  fileButtons.clear();
  folderDetails.clear();
  resetMembers();
  const lists = new Map([["", ui.tree]]); // folder path -> the <ul> holding its children
  ui.tree.replaceChildren();
  for (const entry of entries) {
    const slash = entry.path.lastIndexOf("/");
    const parent = lists.get(entry.path.slice(0, Math.max(slash, 0))) || ui.tree;
    const name = entry.path.slice(slash + 1);
    const li = document.createElement("li");
    li.dataset.path = entry.path;
    li.draggable = true; // R20.6: drag a row onto a folder to move it
    if (entry.kind === "dir") {
      li.className = "dir";
      const details = document.createElement("details");
      details.open = !folded.has(entry.path);
      const summary = document.createElement("summary");
      summary.title = entry.path;
      summary.append(icon("dir"), document.createTextNode(name));
      const ul = document.createElement("ul");
      details.append(summary, ul);
      details.addEventListener("toggle", () => {
        if (details.open) folded.delete(entry.path);
        else folded.add(entry.path);
        saveFolded(projectName, folded);
      });
      li.append(details);
      lists.set(entry.path, ul);
      folderDetails.set(entry.path, details);
    } else {
      li.className = entry.kind === "package" ? "doc package" : entry.kind === "doc" ? "doc" : entry.kind;
      if (entry.kind === "package") {
        // R6.8: a package row folds open to list its files
        const row = document.createElement("div");
        row.className = "row";
        row.append(fileEntry(entry, name));
        li.append(row);
        addMembers(li, row, entry.path);
      } else {
        li.append(fileEntry(entry, name));
      }
    }
    parent.append(li);
  }
  markCurrentFile();
}

/** Open the folders that lead to the current document, so it can be seen in the Explorer. */
function revealCurrentFile() {
  if (!currentPath) return;
  const parts = currentPath.split("/");
  for (let i = 1; i < parts.length; i++) {
    const details = folderDetails.get(parts.slice(0, i).join("/"));
    if (details && !details.open) {
      details.open = true;
      folded.delete(parts.slice(0, i).join("/")); // the toggle event saves it
    }
  }
}

/** Fold every folder (the Explorer's "Collapse folders" button). */
function collapseAll() {
  for (const details of folderDetails.values()) details.open = false;
}

async function loadTree() {
  try {
    const result = await tree();
    projectName = result.root || "";
    folded = foldedFolders(projectName);
    ui.root.textContent = result.root || "Files";
    buildTree(result.entries);
    ui.treeNote.hidden = !(result.truncated || result.entries.length === 0);
    ui.treeNote.textContent = result.truncated
      ? "Too many files: only the first ones are listed."
      : "This folder is empty.";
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
  closeEdit();
  closeSettings();
  closeCompare();
  const mine = ++sourceRequest;
  shownSource = [path, line, column];
  ui.sourceEdit.hidden = false; // R20.3: hidden while a picture is shown
  ui.sourcePath.textContent = path;
  ui.sourceNote.textContent = "Loading…";
  ui.sourceText.replaceChildren();
  ui.doc.hidden = !split; // R14.8: split, the rendered page stays beside the source
  ui.source.hidden = false;
  showView();
  // R17.11: beside the source the document pane is the Rendered page, also when MD native was shown alone
  if (split && shownProfile && shownProfile !== docProfile()) load({ keepScroll: true });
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
    else if (!split) window.scrollTo(0, 0);
  } catch (err) {
    if (mine === sourceRequest) ui.sourceNote.textContent = `Cannot show it: ${err.message}`;
  }
}

/** Leave Source. R14.11: the split stays switched on (only its button changes it); it shows again with the source. */
function closeSource() {
  sourceRequest++;
  ui.source.hidden = true;
  ui.doc.hidden = false;
  showView();
}

// --- R14.8 the view switch (Rendered | MD native | Source), the edit lock and the split view ----------------------
// Unlocked = editing (the R13 editor). R14.10: the switch names the main (left) pane; split adds the rendered page
// on the right (always rendered, never edited). R15.1: unlocked, a rendered view (Rendered or MD native) shows the
// file as blocks on the left (the block surface); Source shows the editor. Split adds the live result on the right.

let split = sessionStorage.getItem("mdq-reader-split") === "1";

function setSplit(on) {
  split = on;
  sessionStorage.setItem("mdq-reader-split", on ? "1" : "0");
}

/** True while two panes are shown (the source and the rendered page). */
function splitShown() {
  return split && (editing || !ui.source.hidden);
}

/** R17.11: the profile the document pane is rendered with. The split's right side is always the Rendered page
 *  (Victor): MD native or Source on the left, highlights, callouts and columns still show on the right. */
function docProfile() {
  return splitShown() ? "rich" : mode;
}
let shownProfile = null; // the profile of the page in the document pane

function currentViewType() {
  if (editing && onBlocks) return mode === "plain" ? "plain" : "rendered"; // R15.1
  if (editing || !ui.source.hidden) return "source";
  return mode === "plain" ? "plain" : "rendered";
}

function showView() {
  const view = currentViewType();
  const two = splitShown();
  ui.content.classList.toggle("split", two);
  ui.view.dataset.view = view;
  for (const button of ui.viewButtons) button.setAttribute("aria-pressed", String(button.dataset.pick === view));
  ui.lock.setAttribute("aria-pressed", String(editing));
  ui.lock.title = !editing ? "Locked: click to edit (E)"
    : onBlocks ? "Editing the page as blocks. Click to lock (E)" : "Editing the source. Click to lock (E)";
  showSurface();
  // R14.11: the button shows the setting, which stays across views (a rendered view is shown alone until R15)
  ui.split.setAttribute("aria-pressed", String(split));
  ui.split.title = split ? "Split on: the rendered page beside the source (2 turns it off)"
    : "Split: the rendered page beside the source (2)";
}

/** A click on the view switch. */
async function pickView(view) {
  if (!currentPath) return;
  if (editing) return pickEditView(view); // R15.1: the left pane changes, editing goes on
  if (view === "source") {
    if (editing) editor.focus(); // the source is shown already (alone or split)
    else if (ui.source.hidden) await openSource(currentPath);
    showView();
    return;
  }
  // a rendered view (locked): the document, alone (the split has nothing to add beside it)
  const wanted = view === "plain" ? "plain" : "rich";
  closeEdit();
  closeSource();
  if (mode !== wanted || shownProfile !== wanted) { // R17.11: the split may have left a Rendered page there
    setMode(wanted);
    await load({ keepScroll: true });
  }
  showView();
}

/** Split on or off: the live rendered page beside the left pane. Locked, from a rendered view, the source opens
 *  beside it (a read-only split). */
async function toggleSplit() {
  if (!currentPath) return;
  setSplit(!split);
  if (editing) {
    showView();
    if (split) await load({ keepScroll: true, live: true });
    return;
  }
  if (split) {
    await openSource(!ui.source.hidden && shownSource ? shownSource[0] : currentPath);
    return;
  }
  if (!ui.source.hidden) ui.doc.hidden = true; // the source alone
  showView();
}

function toggleSource() {
  if (currentViewType() === "source") pickView(mode === "plain" ? "plain" : "rendered");
  else pickView("source");
}

// --- R15.1 the block surface: an unlocked rendered view shows the file in the editor as blocks ------------------

let onBlocks = false; // editing in a rendered view (Rendered or MD native): the blocks, not the editor, are shown
let blocksProblem = null; // why the file in the editor is shown as source instead (null: as blocks)
let blocksTimer = null;
// R15.2: block edits go to the source editor (made further down: reached through these functions)
const surface = initBlocks(ui.blocks, {
  editor: {
    lineCount: () => editor.lineCount(),
    line: (n) => editor.line(n),
    replaceLines: (from, to, lines, options) => editor.replaceLines(from, to, lines, options),
    editable: () => editor.editable(),
  },
  onChanged: () => refreshBlocks(),
  onNote: (text) => { ui.status.textContent = text; },
  onFollow: (link) => followLink(link), // R15.7
  draftOf: (path) => currentDrafts()?.[path] ?? null, // R17.13: an embed shows the same text as the preview
  values: () => lastData, // R19.2: the {{ picker
  onNewVariable: (name) => newVariable(name), // R19.2
  calcPreview: (path, text) => renderDocument(currentPath, "plain", { // R19.4: the calc editor's results
    inputs: inputsFor(currentPath), valuation, drafts: { ...(currentDrafts() || {}), [path]: text },
  }),
  calcShown: () => showCalc, // R19.6
  onToggleCalc: () => toggleCalc(),
  onShowVariable: (name) => showVariable(name),
});

function blocksShown() {
  return editing && onBlocks && blocksProblem === null;
}

/** The edit pane shows the blocks or the editor (a data file, or a text mdq cannot outline: the editor). */
function showSurface() {
  const on = blocksShown();
  ui.blocks.hidden = !on;
  ui.editHost.hidden = on;
  ui.edit.dataset.surface = on ? "blocks" : "source";
  const why = editing && onBlocks ? blocksProblem : null;
  ui.blocksNote.textContent = why ? `Shown as source: ${why}` : "";
  ui.blocksNote.hidden = !why;
}

/** Draw the blocks of the editor's text (now). */
async function refreshBlocks() {
  clearTimeout(blocksTimer);
  if (!editing || !onBlocks) return;
  const file = editor.file();
  if (!file) {
    surface.clear();
    blocksProblem = "the file cannot be opened";
    showSurface();
    return;
  }
  const why = await surface.show(file.path, editor.text(), mode);
  if (why === undefined || !editing || !onBlocks) return; // a newer text, or another view, came first
  blocksProblem = why;
  showSurface();
}

function scheduleBlocks() {
  clearTimeout(blocksTimer);
  blocksTimer = setTimeout(refreshBlocks, PREVIEW_DELAY);
}

/** A click on the view switch while editing: the left pane changes (blocks or the editor), the text stays. */
async function pickEditView(view) {
  if (view === "source") {
    onBlocks = false;
    showView();
    editor.focus();
    return;
  }
  const wanted = view === "plain" ? "plain" : "rich";
  const entering = !onBlocks;
  onBlocks = true;
  if (entering) blocksProblem = hasBlocks(editor.file()?.path) ? null : blocksProblem;
  if (mode !== wanted) setMode(wanted); // R17.11: the split's right side stays the Rendered page
  showView();
  await refreshBlocks();
}

// --- R13.1 edit mode: the source in an editor beside the preview ----------------------------------------------

let editing = false;
let previewShown = false; // R13.2: the preview holds a rendered document (kept while the text does not compile)
let previewTimer = null;
const PREVIEW_DELAY = 300; // ms after the last keystroke

/** R13.2: the editor's unsaved text, compiled instead of the file (null when there is none). */
function currentDrafts() {
  if (!editing) return null;
  const drafts = {};
  for (const [path, kept] of otherEdits) drafts[path] = kept.text; // R13.5: the document's other edited files
  if (editor.dirty()) drafts[editor.file().path] = editor.text();
  return Object.keys(drafts).length ? drafts : null;
}

function schedulePreview() {
  clearTimeout(previewTimer);
  previewTimer = setTimeout(() => {
    if (editing) load({ keepScroll: true, live: true });
  }, PREVIEW_DELAY);
}

const editor = initEditor({ path: ui.editPath, note: ui.editNote, host: ui.editHost }, {
  onChange: edited,
  onSave: () => saveEdit(),
});

// --- R18.2 the Properties tab: front matter changed through mdq, put in the editor as one change -------------

/** The document's text in the editor (unsaved edits included), or null: the server reads the saved file. */
function documentText() {
  if (!editing || !currentPath) return null;
  if (editor.file()?.path === currentPath) return editor.text();
  return otherEdits.get(currentPath)?.text ?? null;
}

/** Put `next` in the editor as ONE change: only the lines that differ are replaced (one undo step). */
function replaceText(next) {
  const now = editor.text();
  if (now === null) return false;
  if (now === next) return true;
  const separator = editor.file()?.separator || "\n";
  const a = now.split(separator);
  const b = next.split(separator);
  let head = 0;
  while (head < a.length && head < b.length && a[head] === b[head]) head++;
  let tail = 0;
  while (tail < a.length - head && tail < b.length - head && a[a.length - 1 - tail] === b[b.length - 1 - tail]) tail++;
  return editor.replaceLines(head + 1, a.length - tail, b.slice(head, b.length - tail));
}

const propertiesSide = initSide(document.body, { onNote: (text) => { ui.status.textContent = text; } });
const properties = initProperties(ui.properties, {
  path: () => currentPath,
  text: documentText,
  canEdit: () => editing && editor.file()?.path === currentPath && editor.editable(),
  apply: (text) => editing && editor.file()?.path === currentPath && replaceText(text),
  unlock: () => (editing ? editAt(currentPath) : openEdit(currentPath)).then(() => refreshProperties()),
  editYaml: (shape, options) => propertiesSide.open(shape, options),
  inputs: () => inputsFor(currentPath),
  onNote: (text) => { ui.status.textContent = text; },
  values: () => lastData, // R19.1
});
let propertiesTimer = null;

/** R19.6: the Properties tab with the variable `name` shown (from the calc toolbar's "Uses"). */
async function showVariable(name) {
  showRightTab("properties", { remember: false });
  await properties.refresh();
  properties.reveal(name);
}

/** R19.2: the {{ picker's "New variable": the Properties tab, with "Add variable" open for `name`. */
async function newVariable(name) {
  showRightTab("properties", { remember: false });
  await properties.refresh();
  properties.newVariable(name);
}

function refreshProperties() {
  clearTimeout(propertiesTimer);
  if (!ui.properties.hidden) properties.refresh();
}

function scheduleProperties() {
  clearTimeout(propertiesTimer);
  if (!ui.properties.hidden) propertiesTimer = setTimeout(() => properties.refresh(), PREVIEW_DELAY);
}

// --- R13.3 save, unsaved marker, drafts -----------------------------------------------------------------------

let baseTitle = document.title;
let saving = false;
let draftTimer = null;
const DRAFT_DELAY = 1000; // ms after the last keystroke, the unsaved text is kept on the server
let draftKept = false; // the server holds a draft for the open file
let offerPending = false; // a kept draft is offered back: do not overwrite it until the user chooses

function edited() {
  schedulePreview();
  scheduleProperties(); // R18.2
  if (onBlocks) scheduleBlocks(); // R15.1
  showDirty();
  if (!offerPending) {
    clearTimeout(draftTimer);
    draftTimer = setTimeout(keepDraft, DRAFT_DELAY);
  }
}

/** The unsaved marker: a dot after the path and in the window title; Save is enabled only with changes. */
function showDirty() {
  const dirty = editing && editor.dirty();
  ui.edit.classList.toggle("dirty", dirty);
  ui.editPath.title = dirty ? "Unsaved changes" : "";
  ui.editSave.disabled = !dirty || saving;
  document.title = dirty || (editing && otherEdits.size) ? `● ${baseTitle}` : baseTitle;
  const option = ui.editFile.selectedOptions[0]; // R13.5: the picker's dot for the file shown
  if (option) option.textContent = `${dirty ? "● " : ""}${option.value}${option.value === currentPath ? " (document)" : ""}`;
}

/** Keep the editor's unsaved text on the server (or forget it once there is none). Never writes the file. */
async function keepDraft() {
  clearTimeout(draftTimer);
  const file = editor.file();
  if (!file || !file.editable || offerPending) return;
  try {
    if (editor.dirty()) {
      await putDraft(file.path, editor.text(), file.sha256); // arguments read now, before any await
      draftKept = true;
    } else if (draftKept) {
      draftKept = false;
      await deleteDraft(file.path);
    }
  } catch (err) {
    ui.editNote.textContent = `Unsaved text not kept: ${err.message}`;
  }
}

function showBanner(text, actions) {
  const message = document.createElement("span");
  message.textContent = text;
  const buttons = actions.map(({ label, run }) => {
    const button = document.createElement("button");
    button.type = "button";
    button.textContent = label;
    button.addEventListener("click", () => {
      hideBanner();
      run();
    });
    return button;
  });
  ui.editBanner.replaceChildren(message, ...buttons);
  ui.editBanner.hidden = false;
}

function hideBanner() {
  ui.editBanner.hidden = true;
  ui.editBanner.replaceChildren();
}

/** A draft kept from an earlier session of this file: offer it back (Restore) or forget it (Discard). */
async function offerDraft(file) {
  draftKept = false;
  offerPending = false;
  hideBanner();
  if (!file || !file.editable) return;
  let answer;
  try {
    answer = await getDraft(file.path);
  } catch {
    return; // no draft to offer: nothing is lost by not offering it
  }
  const draft = answer.draft;
  if (!draft || editor.file() !== file) return;
  draftKept = true;
  if (draft.text === file.text) {
    keepDraft(); // the same as the file: nothing to offer
    return;
  }
  offerPending = true;
  const changed = draft.base === file.sha256 ? "" : " The file has changed since.";
  showBanner(`Unsaved edits from ${when(draft.at)} were kept.${changed}`, [
    { label: "Restore", run: () => { offerPending = false; editor.setText(draft.text); editor.focus(); } },
    { label: "Discard", run: () => { offerPending = false; keepDraft(); } },
  ]);
}

/** Open `path` in the editor, keeping the unsaved text of the file it showed first. */
async function editFile(path) {
  const before = editor.file();
  if (before && before.path !== path && editor.dirty() && otherEdits.size < MAX_OTHER_EDITS) {
    otherEdits.set(before.path, { text: editor.text(), base: before.sha256 }); // R13.5: back to it later
  }
  if (editor.dirty()) await keepDraft();
  const file = await editor.open(path);
  watchFiles();
  if (editing && file && editor.file() === file) {
    const kept = otherEdits.get(file.path);
    otherEdits.delete(file.path);
    if (kept && kept.base === file.sha256 && file.editable) {
      editor.setText(kept.text); // edited earlier in this session, unchanged on disk since: carry on
      offerPending = false;
      draftKept = true;
    } else {
      offerDraft(file);
    }
    editor.setProblems(lastProblems.filter((d) => d.path === file.path));
    showDirty();
  }
  showFilePicker();
  if (editing && onBlocks) {
    blocksProblem = null; // until the blocks of this file say otherwise
    await refreshBlocks();
  }
  return file;
}

// --- R13.5 other files: the document's imports and data files in the same editor ------------------------------

// R19: the last render's data that compiled (variables, declared values, calc results) for the Variables panel and
// the {{ picker; kept while a broken edit stops compiling
let lastData = null;
let lastDataPath = null;
let lastProblems = []; // the last render's diagnostics, underlined in whichever file the editor shows
const otherEdits = new Map(); // path -> {text, base}: unsaved edits of files the editor showed before (kept)
const MAX_OTHER_EDITS = 19; // with the file in the editor, the 20 drafts a render takes (more stay as drafts only)

/** May this file of the shown document be opened in the editor? (the server still decides if it can be saved) */
function hidden(path) {
  return path.split("/").some((part) => part.startsWith("."));
}

/** The files of the shown document the editor offers: the ones it read (a folder document), or (R13.7) the text
 *  members of its package, when the package is open (R14.4: unlocked, if it is encrypted). */
function editableFiles() {
  if (shownPackage) {
    if (shownPackage.state !== "open") return [currentPath]; // R14.4: an unlocked encrypted package too
    return shownPackage.files.filter((f) => f.kind === "document" || f.kind === "text")
      .map((f) => `${shownPackage.path}/${f.name}`);
  }
  return Object.keys(shownFiles).filter((p) => shownFiles[p] !== null);
}

function editable(path) {
  return Boolean(path) && !hidden(path) && (path === editor.file()?.path || editableFiles().includes(path));
}

/** R14.9: the Data tab's "Files it reads": show one (in the editor while editing) or edit it. */
function usesFor(result) {
  return usesSection(result, {
    onShow: (path) => (editing && editable(path) ? editAt(path) : openSource(path)),
    onEdit: (path) => editAt(path),
    canEdit: editable,
  });
}

/** Open `path` in the editor (if it is not shown yet) and put the cursor at `line`, `column`. */
async function editAt(path, line = null, column = null) {
  if (!editing) await openEdit(path);
  else if (editor.file()?.path !== path) await editFile(path);
  if (line && editor.file()?.path === path) editor.goTo(line, column || 1);
  editor.focus();
}

/** The picker in the edit bar: the document and the files it reads that can be edited. Hidden with only one. */
function showFilePicker() {
  const shown = editor.file()?.path;
  const paths = [...new Set([currentPath, ...editableFiles(), shown])].filter((p) => p && editable(p));
  ui.editFile.replaceChildren(...paths.map((p) => {
    const option = document.createElement("option");
    option.value = p;
    const unsaved = otherEdits.has(p) || (p === shown && editor.dirty());
    option.textContent = `${unsaved ? "● " : ""}${p}${p === currentPath ? " (document)" : ""}`;
    option.selected = p === shown;
    return option;
  }));
  ui.editFile.hidden = paths.length < 2;
  ui.editPath.hidden = !ui.editFile.hidden;
}

ui.editFile.addEventListener("change", () => editAt(ui.editFile.value));

/** Save the editor's text as a new version (Cmd+S). `base`: save over this hash (Keep mine after a 409). */
async function saveEdit(base = null) {
  const file = editor.file();
  if (!editing || !file || !file.editable || saving) return;
  if (!editor.dirty() && base === null) {
    ui.status.textContent = "No changes to save";
    return;
  }
  const text = editor.text();
  saving = true;
  showDirty();
  ui.status.textContent = "Saving…";
  // R14.7: the file changes on disk before the answer comes (seconds for an encrypted package): not "theirs".
  // Held until the preview below has re-read the files (a package is watched under its own path too).
  const release = watcher.hold();
  try {
    const result = await saveFile(file.path, text, base ?? file.sha256, ui.editMessage.value.trim());
    editor.saved(text, result.sha256);
    watcher.expect(file.path, result.sha256); // R13.4: our own change, not one to report
    ui.editMessage.value = "";
    hideBanner();
    offerPending = false;
    await keepDraft(); // typed while saving: kept; otherwise the draft is forgotten
    clearTimeout(previewTimer);
    if (editing) await load({ keepScroll: true, live: true }); // the preview now shows the saved file
    showVersions(currentPath, null);
    ui.status.textContent = `Saved as ${result.version.label}`;
  } catch (err) {
    if (err instanceof ApiError && err.status === 409) {
      ui.status.textContent = "Not saved: the file changed on disk";
      showBanner("The file was changed on disk since you opened it. Keep mine saves over it (theirs stays in "
        + "Versions); Reload theirs drops your edits.", [
        { label: "Keep mine", run: () => saveEdit(err.current) },
        { label: "Reload theirs", run: () => reloadTheirs(file.path) },
      ]);
    } else {
      ui.status.textContent = `Not saved: ${err.message}`;
    }
  } finally {
    release();
    saving = false;
    showDirty();
  }
}

async function reloadTheirs(path) {
  offerPending = false;
  draftKept = true;
  await editor.open(path); // the edits are dropped (as asked): not kept as a draft
  await keepDraft(); // forgets the draft (the editor is unchanged now)
  showDirty();
  load({ keepScroll: true, live: true });
}

// --- R13.4 watch files: reload what changed on disk ---------------------------------------------------------

let shownPackage = null; // R13.7: the Package section of the shown document (members, state), or null
let shownFiles = {}; // the files the shown document was compiled from, with their hashes then (render result)

function watchFiles() {
  const file = editing ? editor.file() : null;
  const files = { ...shownFiles };
  if (file) files[file.path] = file.sha256 ?? undefined; // as the editor loaded it
  watcher.watch(files);
}

/** Files changed on disk ({path: sha256 | null}). Unchanged editor: reload. Unsaved edits to a changed file: ask. */
async function changedOnDisk(changed) {
  const file = editing ? editor.file() : null;
  if (file && saving && file.path in changed) delete changed[file.path]; // our own save, answered first
  const paths = Object.keys(changed);
  if (!paths.length) return;
  const mine = file && file.path in changed;
  if (mine && editor.dirty()) {
    const theirs = changed[file.path];
    showBanner(theirs === null
      ? `${file.path} is gone from disk (deleted or moved). Your text is still in the editor, but it cannot be `
        + "saved there: copy it before you leave."
      : `${file.path} was changed on disk. Keep mine keeps your edits (saving keeps theirs in Versions); `
        + "Reload theirs drops them.", theirs === null ? [] : [
      { label: "Keep mine", run: () => editor.rebase(theirs) },
      { label: "Reload theirs", run: () => reloadTheirs(file.path) },
    ]);
  } else if (mine) {
    await editFile(file.path); // nothing unsaved: show their text
  }
  if (version !== null) {
    showVersions(currentPath, version); // an older version is shown: it does not change; its list may
    return;
  }
  await load({ keepScroll: true, live: editing });
  const what = paths.length === 1 ? paths[0] : `${paths.length} files`;
  ui.status.textContent = mine && editor.dirty() ? `${what} changed on disk` : `Reloaded: ${what} changed on disk`;
}

const watcher = initWatch({ onChange: changedOnDisk });

ui.editSave.addEventListener("click", () => saveEdit());
ui.editMessage.addEventListener("keydown", (e) => {
  if (e.key === "Enter") {
    e.preventDefault();
    saveEdit();
  }
});

/** Edit the current document (as it is now: an older version shown read-only is left first). */
async function openEdit(path = null, line = null) {
  if (!currentPath) return;
  if (path === null && !ui.source.hidden && shownSource) [path, line] = shownSource; // R13.5: the file in Source
  path ??= currentPath;
  // R14.8: from Source the editor takes its place. R15.1: a rendered view stays: its blocks become editable (the
  // split, if on, shows the live result beside them)
  onBlocks = ui.source.hidden;
  blocksProblem = onBlocks && !hasBlocks(path) ? "only documents are shown as blocks: this file is edited as source" : null;
  if (onBlocks) surface.clear();
  closeSource();
  closeSettings();
  closeCompare();
  editing = true;
  ui.edit.hidden = false;
  ui.content.classList.add("editing");
  document.body.classList.add("mdqr-editing");
  // the preview is the document as it is now (not an older version); R14.8: MD native is kept if chosen
  const reRender = version !== null;
  version = null;
  showView();
  if (reRender) load({ keepScroll: true });
  await editFile(path);
  if (editing) {
    if (line) editor.goTo(line, 1);
    editor.focus();
    load({ keepScroll: true, live: true }); // underline the file's problems, if any
  }
  refreshProperties(); // R18.2: the tab can change the properties now
}

/** Stop editing. `lock` (the lock, E, the editor's Lock button) keeps the view: Source shows the source read-only,
 *  alone or beside the rendered page; a rendered view (R15.1) shows the document. Otherwise the editor just closes
 *  (another view is about to be shown). */
function closeEdit({ lock = false } = {}) {
  if (!editing) return;
  const edited = editor.file()?.path || currentPath;
  const hadDraft = editor.dirty() || otherEdits.size > 0;
  otherEdits.clear(); // they were kept as drafts when the editor left them
  clearTimeout(previewTimer);
  if (hadDraft) keepDraft(); // R13.3: the unsaved text is kept (reads the editor before it closes)
  hideBanner();
  offerPending = false;
  editing = false;
  const fromBlocks = onBlocks;
  onBlocks = false;
  clearTimeout(blocksTimer);
  surface.clear();
  editor.close();
  const kept = "Unsaved edits kept: unlock (E) to get them back";
  if (hadDraft) { // the preview showed unsaved text: show the file again
    // R17.10: the note stays after the render ("Rendered <time>" hid it, so the page looked as if edits were lost)
    load({ keepScroll: true }).then(() => { if (!editing) ui.status.textContent = kept; });
  }
  ui.edit.hidden = true;
  ui.content.classList.remove("editing");
  document.body.classList.remove("mdqr-editing");
  showDirty();
  showView();
  if (lock && edited && !fromBlocks) openSource(edited);
  // R17.11: the split showed the Rendered page; alone, the document pane follows the view (MD native)
  else if (!hadDraft && shownProfile && shownProfile !== docProfile()) load({ keepScroll: true });
  if (hadDraft) ui.status.textContent = kept;
  refreshProperties(); // R18.2: locked again
}

function toggleEdit() {
  if (editing) closeEdit({ lock: true });
  else openEdit();
}

ui.editClose.addEventListener("click", () => closeEdit({ lock: true }));
for (const button of ui.viewButtons) button.addEventListener("click", () => pickView(button.dataset.pick));
ui.lock.addEventListener("click", toggleEdit);
ui.split.addEventListener("click", toggleSplit);

// --- settings view (R5.1) -----------------------------------------------------------------------------------

function openSettings() {
  closeEdit();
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

document.getElementById("mdqr-collapse").addEventListener("click", collapseAll); // R9.2
ui.settingsToggle.addEventListener("click", toggleSettings);
ui.settingsClose.addEventListener("click", closeSettings);
onSettingsSaved(() => load({ keepScroll: true })); // the open document's permission may have changed
initPermission({ onChanged: () => load({ keepScroll: true }), onOpenSettings: openSettings });
// R6.3: members listed in the Package section open like files of the project
initPackage({
  onOpenDocument: (path) => openDocument(path),
  onOpenSource: (path) => openSource(path),
  onConverted: () => loadTree(), // R6.10: the page is a package now (its icon and fold arrow)
});
initMembers({ // R6.8, R6.9
  openDocument: (path) => openDocument(path),
  openSource: (path) => openSource(path),
  unsavedIn: (pkg) => { // the package, or a plain page about to become one (R6.10)
    const inside = (p) => typeof p === "string" && (p === pkg || p.startsWith(`${pkg}/`));
    return (editing && editor.dirty() && inside(editor.file()?.path)) || [...otherEdits.keys()].some(inside);
  },
});
initUnlock({ onChanged: () => load({ keepScroll: true }) }); // R6.4
ui.outline.addEventListener("click", (e) => {
  if (e.target instanceof Element && e.target.closest("a")) closeSource(); // a heading is in the document view
});
ui.sourceClose.addEventListener("click", closeSource);
ui.sourceEdit.addEventListener("click", () => openEdit()); // R13.5: edit the file shown in Source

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
async function load({ keepScroll = false, anchor = null, live = false } = {}) {
  const mine = ++latest;
  ui.status.textContent = live ? "Updating preview…" : "Rendering…";
  const scrollY = window.scrollY;
  try {
    const asked = currentPath;
    const profile = docProfile();
    const result = await renderDocument(currentPath, profile, {
      inputs: inputsFor(currentPath), valuation, showCalc, version, drafts: currentDrafts(),
    });
    if (mine !== latest) return currentPath; // the user has already asked for another document
    currentPath = result.path;
    if (asked === null) launchPath = result.path;
    if (asked === null && result.path !== null && Object.keys(inputsFor(result.path)).length) {
      // The launch document (asked for without a path, e.g. after reloading the tab) has inputs typed earlier
      // in this tab: render it again with them.
      return load({ keepScroll, anchor });
    }
    const shownPath = result.path;
    shownProfile = profile;
    shownFiles = result.files || {};
    shownPackage = result.package || null; // R13.7
    updateMembers(shownPackage); // R6.8: the Explorer's list of its files
    watchFiles();
    if (editing) showFilePicker();
    dataAvailable = showData(ui.data, result, {
      inputValues: inputsFor(shownPath),
      onApply: (values) => applyInputs(shownPath, values),
      onOpenSource: (path, line) => (editing && editable(path) ? editAt(path, line) : openSource(path, line)),
      onValuation: setValuation,
      extra: [usesFor, packageSection, sourcesSection],
    });
    const needs = result.needs_inputs || [];
    const refresh = result.needs_refresh || [];
    const needsKey = result.needs_key === true;
    if ((needs.length || refresh.length || needsKey) && !live && visibleTab() !== "properties") {
      // R4.8, R5.2: the document only waits for values (from the user, or from a refresh). Not a failure: say
      // what is needed, panel open. R18.3: not while editing it, or from the Properties tab (where a source was
      // just added, which waits for a refresh too).
      dataShown = true;
      rightTab = "data"; // not remembered: the next document opens the tab the user picked
    }
    updateDataPanel();
    if (needs.length) ui.data.querySelector(".mdqr-inputs .missing")?.focus();
    if (needsKey) ui.data.querySelector(".mdqr-unlock .passphrase")?.focus();
    ui.path.textContent = result.path || "";
    document.title = result.path ? `${result.path} · MDQ Studio` : "MDQ Studio";
    baseTitle = document.title; // R13.3: showDirty() puts the unsaved dot in front of it
    showDirty();
    showProblems(result.diagnostics.filter((d) => !(needs.length && isMissingInput(d))
      && !(refresh.length && isMissingSource(d)) && !(needsKey && isMissingKey(d))));
    const keepPreview = editing && !result.html && previewShown; // R13.2: keep the last good preview
    if (result.path === null) showMessage("Pick a document from the files list.");
    else if (needsKey) showNeedsKey(result.package);
    else if (needs.length) showNeedsInputs(needs);
    else if (refresh.length) showNeedsRefresh(refresh, result.sources.declared);
    else if (keepPreview) markPreviewStale();
    else showDocument(result.html);
    if (!keepPreview) previewShown = Boolean(result.html) && !needsKey && !needs.length && !refresh.length;
    lastProblems = result.diagnostics;
    if (result.data || lastDataPath !== result.path) {
      lastData = result.data || null;
      lastDataPath = result.path;
      if (live && !ui.properties.hidden) properties.draw(); // R19.1: the values shown follow the edit
    }
    if (editing) editor.setProblems(lastProblems.filter((d) => d.path === editor.file()?.path));
    showOutline();
    markCurrentFile();
    showVersionBanner(result.version || null);
    if (!live) showVersions(result.path, version);
    if (!live) refreshProperties(); // R18.2
    if (!(anchor && scrollToAnchor(anchor))) window.scrollTo(0, keepScroll ? scrollY : 0);
    const stamp = `Rendered ${new Date().toLocaleTimeString()}`; // the only clock read here (test_r4_4)
    ui.status.textContent = result.path ? (live ? stamp.replace("Rendered", "Preview") : stamp) : "";
    // An mdq without the `rich` export profile flattens details, columns, callouts and highlights itself.
    ui.status.title = profile === "rich" && !result.rich_profile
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
// stays at "/" (plus "?doc=" for another document than the launch one, R8.4, and "#anchor"): the reader has no URL
// routes, so Tauri (R7) can keep this as it is.
function remember(push, anchor) {
  const state = { path: currentPath, anchor: anchor || null };
  const query = currentPath && currentPath !== launchPath ? `?doc=${encodeURIComponent(currentPath)}` : "";
  const url = window.location.pathname + query + (anchor ? `#${anchor}` : "");
  if (push) history.pushState(state, "", url);
  else history.replaceState(state, "", url);
}

/** Show another document of the project (root-relative path; a folder path ending in "/" opens its index
 *  document), optionally at `anchor`. */
export async function openDocument(path, anchor = null) {
  const sourceSplit = split && !editing && !ui.source.hidden; // R14.8: a read-only split shows the new document too
  closeSource();
  closeSettings();
  closeCompare();
  version = null; // R12.3: another document is shown as it is now
  currentPath = path;
  remember(true, anchor);
  await load({ anchor });
  remember(false, anchor); // a folder may have opened its index document: record the real path
  if (editing && currentPath) await editFile(currentPath); // R13.1: keep editing, now this document
  else if (sourceSplit && currentPath) await openSource(currentPath);
}

window.addEventListener("popstate", (e) => {
  const state = e.state;
  if (!state || !("path" in state)) return;
  if (state.path !== currentPath) {
    closeSource();
    closeSettings();
    closeCompare();
    version = null;
    currentPath = state.path;
    load({ anchor: state.anchor }).then(() => { if (editing && currentPath) editFile(currentPath); });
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
  followLink(link);
}

/** Follow a link of a document (or, R15.7, of a block: Cmd+click). */
function followLink(link) {
  const href = link.getAttribute("href");
  if (href.startsWith("#")) {
    scrollToAnchor(href.slice(1));
  } else if (href.startsWith("/source/")) {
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

// --- R12.3 versions: an older version is shown read-only, with a banner ------------------------------------

function showVersionBanner(shown) {
  ui.versionBanner.hidden = shown === null;
  document.body.classList.toggle("mdqr-old-version", shown !== null);
  if (shown === null) return;
  const note = shown.note ? ` (${shown.note})` : "";
  ui.versionText.textContent = `${shown.label} of ${when(shown.at)}${note}, read-only.`;
}

/** Show version `id` of the current document ("original", "v0001", ...); null = the document as it is now. */
function viewVersion(id) {
  closeEdit();
  closeSource();
  closeSettings();
  closeCompare();
  version = id;
  return load();
}

/** R12.4: what changed from version `a` to `b`, in place of the document. */
function openCompare(a, b) {
  closeEdit();
  closeSource();
  closeSettings();
  ui.doc.hidden = true;
  ui.compare.hidden = false;
  window.scrollTo(0, 0);
  return showCompare({ body: ui.compareBody, title: ui.compareTitle, note: ui.compareNote }, currentPath, a, b);
}

function closeCompare() {
  if (ui.compare.hidden) return;
  ui.compare.hidden = true;
  ui.doc.hidden = false;
}

/** R12.5: a version was written back: show the document as it is now, with the new version listed. */
function restored(saved) {
  closeCompare();
  version = null;
  loadTree();
  return load({ keepScroll: true }).then(async () => {
    if (editing && currentPath) await editFile(currentPath); // R13.3: the editor shows the restored text
    ui.status.textContent = `Restored as ${saved.label}`;
  });
}

initVersions(ui.versions, { onView: viewVersion, onCompare: openCompare, onRestored: restored, onShared: () => loadTree() });
ui.versionRestore.addEventListener("click", () => {
  if (version === null) return;
  showRightTab("versions");
  restoreShown(version);
});
ui.compareClose.addEventListener("click", closeCompare);
ui.versionBack.addEventListener("click", () => viewVersion(null));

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
  showView();
  document.body.classList.toggle("mdqr-plain", mode === "plain");
}

function toggleMode() {
  return pickView(mode === "plain" ? "rendered" : "plain"); // R14.8: the switch's MD native (P)
}

setMode(mode);
ui.dataToggle.addEventListener("click", toggleData);
ui.tabOutline.addEventListener("click", () => showRightTab("outline"));
ui.tabData.addEventListener("click", () => showRightTab("data"));
ui.tabVersions.addEventListener("click", () => showRightTab("versions"));
ui.tabProperties.addEventListener("click", () => showRightTab("properties")); // R18.2
ui.calc.setAttribute("aria-pressed", String(showCalc));
ui.calc.addEventListener("click", toggleCalc);
document.addEventListener("keydown", (e) => {
  // R13.1: composedPath()[0] is the element really typed in, also inside the editor's shadow root (e.target is
  // then the editor's host element)
  const target = e.composedPath()[0];
  const typing = target instanceof HTMLElement && target.closest("input, textarea, [contenteditable]");
  if ((e.metaKey || e.ctrlKey) && e.altKey && !e.shiftKey && e.code === "KeyN") {
    e.preventDefault(); // R13.6: New document (Cmd+Option+N; e.code, since Option+N types a dead key on a Mac)
    startNewDocument();
    return;
  }
  if ((e.metaKey || e.ctrlKey) && !e.altKey && !e.shiftKey && e.key.toLowerCase() === "s" && editing) {
    const handled = e.defaultPrevented; // the editor saved already (its own Mod-s)
    e.preventDefault(); // R13.3: Cmd+S saves wherever the focus is, never the browser's "Save page"
    if (!handled) saveEdit();
    return;
  }
  const z = e.key.toLowerCase();
  if ((e.metaKey || e.ctrlKey) && !e.altKey && !typing && blocksShown() && (z === "z" || (z === "y" && !e.shiftKey))) {
    e.preventDefault(); // R15.2: undo and redo on the blocks are the editor's (block edits and typing alike)
    if (z === "y" || e.shiftKey ? editor.redo() : editor.undo()) refreshBlocks();
    return;
  }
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
  } else if (e.key === "e") {
    e.preventDefault();
    toggleEdit(); // R13.1
  } else if (e.key === "2") {
    e.preventDefault();
    toggleSplit(); // R14.8
  } else if (e.key === "b") {
    e.preventDefault();
    toggleSidePane(); // R9.1
  } else if (e.key === ",") {
    e.preventDefault();
    toggleSettings();
  } else if (e.key === "v") {
    e.preventDefault();
    if (currentPath) showRightTab("versions"); // R12.3
  } else if (e.key === "i") {
    e.preventDefault();
    if (currentPath) showRightTab("properties"); // R18.2
  } else if (e.key === "Escape" && !ui.source.hidden) {
    closeSource();
  } else if (e.key === "Escape" && !ui.compare.hidden) {
    closeCompare();
  } else if (e.key === "Escape" && !ui.settings.hidden) {
    closeSettings();
  } else if (e.key === "Escape" && version !== null) {
    viewVersion(null);
  }
});

// R13.6, R20.4: the Files pane's + menu makes pages, folders and packages; a new page opens in the editor, ready to
// type under its title; a new package opens like any document.
initFiles({
  async onCreated(path, kind) {
    await loadTree();
    await openDocument(path);
    if (kind === "package") return;
    // R15.1: typed into as source, beside its live preview, until the blocks can be typed into (R15.3)
    if (!editing) {
      setSplit(true);
      await openSource(currentPath);
      await openEdit();
    } else if (onBlocks) {
      await pickEditView("source");
    }
    const lines = (editor.text() || "").split("\n").length;
    editor.goTo(lines, 1);
    editor.focus();
  },
  refresh: () => loadTree(),
  rootName: () => projectName,
  currentFolder: () => (currentPath && currentPath.includes("/") ? currentPath.slice(0, currentPath.lastIndexOf("/")) : ""),
});

// R20.5: the tree's menu (right-click, F2): rename and duplicate files and folders.
const under = (path, top) => path === top || path.startsWith(`${top}/`);
function canChange(path) {
  const shownEdits = editing && editor.dirty() && currentPath && under(currentPath, path);
  const kept = [...otherEdits.keys()].find((p) => under(p, path));
  if (shownEdits || kept) return `Save or undo the changes to ${kept || currentPath} first.`;
  return true;
}
async function afterMove(old, now) {
  await loadTree();
  if (currentPath && under(currentPath, old)) await openDocument(now + currentPath.slice(old.length));
}
initTreeMenu({
  canChange,
  onRenamed: afterMove,
  onDuplicated: () => loadTree(),
  extraItems: (row) => {
    const path = row.dataset.path;
    const items = [["Move to…", () => {
      const box = row.getBoundingClientRect();
      openMoveMenu(path, box.left + 24, box.bottom);
    }], ["Move to Trash", () => moveToTrash(path), "⌘⌫"]];
    if (desktopApp) items.push(["Reveal in Finder", () => askDesktop("reveal", { path })]);
    return items;
  },
});

// R20.7: Move to Trash (the menu, or Cmd+Backspace on a row of the tree). Nothing is deleted for good.
let desktopApp = false;
inDesktopApp().then((yes) => {
  desktopApp = yes;
  if (yes) loadTree(); // R20.3: other files in the tree can now open in their own app
});
async function moveToTrash(path) {
  const reason = canChange(path);
  const note = document.getElementById("mdqr-new-note");
  note.hidden = false;
  if (reason !== true) {
    note.textContent = reason;
    return;
  }
  try {
    await trashEntry(path);
    note.textContent = `Moved ${path} to the Trash.`;
    const wasShown = currentPath && under(currentPath, path);
    await loadTree();
    if (wasShown) {
      const next = [...fileButtons.keys()][0];
      if (next) await openDocument(next);
    }
  } catch (err) {
    note.textContent = `Not moved to the Trash: ${err.message}`;
  }
}
document.getElementById("mdqr-tree").addEventListener("keydown", (e) => {
  if (e.key !== "Backspace" || !(e.metaKey || e.ctrlKey)) return;
  const row = rowOf(e.target);
  if (!row) return;
  e.preventDefault();
  moveToTrash(row.dataset.path);
});
// R20.6: drag rows onto folders, or "Move to…", with a warning when links would break.
initMove({ canChange, onMoved: afterMove, rootName: () => projectName });

// R9.5: drop files and folders on the Explorer to copy them into the project.
initDrop({
  zone: document.getElementById("mdqr-files"),
  note: document.getElementById("mdqr-drop-note"),
  refresh: loadTree,
  rootName: () => projectName,
});

loadTree();
load({ keepScroll: true }).then(() => remember(false, null));
