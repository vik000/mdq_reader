// R20.4 The Files pane's + menu: New page, New folder, New package and Import files…, all in one place (it
// replaces R13.6's separate Files view). A new item is named in place, in the tree, like VS Code: a box appears in
// the folder it goes into; Enter makes it, Escape (or leaving the box empty for a folder) cancels.
//
// Where new things go: the folder last clicked in the tree, or the folder of the file last opened, else the
// project's top. Cmd+Option+N (Ctrl+Alt+N) and the desktop app's File > New Document… start a new page here.
import { ApiError, copyFile, copyFolder, newDocument, newFolder } from "./api.js";
import { showView } from "./activity.js";
import { copyItems, summary } from "./drop.js";

const tree = document.getElementById("mdqr-tree");
const plus = document.getElementById("mdqr-plus");
const note = document.getElementById("mdqr-new-note");
const picker = document.getElementById("mdqr-import-files");

const UNTITLED = "Untitled";
const MAX_UNTITLED = 50;

const KINDS = {
  page: { label: "New page", placeholder: "Page name (.mdq or .md)" },
  folder: { label: "New folder", placeholder: "Folder name" },
  package: { label: "New package", placeholder: "Package name (.mdq)" },
};

let hooks = {
  onCreated: async () => {}, // (path, kind): a page or package was made: open it
  refresh: async () => {}, // reload the tree
  rootName: () => "",
  currentFolder: () => "",
};
let chosen = null; // the folder picked by a click in the tree (null: follow the current document)
let menu = null;
let editing = null; // the open name box's <li>

const folderOf = (path) => (path.includes("/") ? path.slice(0, path.lastIndexOf("/")) : "");

/** The folder new items go into ("" = the project's top). */
export function targetFolder() {
  return chosen ?? hooks.currentFolder();
}

function say(text) {
  note.hidden = !text;
  note.textContent = text;
}

function closeMenu() {
  menu?.remove();
  menu = null;
  plus.setAttribute("aria-expanded", "false");
}

function openMenu() {
  closeMenu();
  menu = document.createElement("div");
  menu.className = "mdqr-menu";
  menu.setAttribute("role", "menu");
  menu.setAttribute("aria-label", "New");
  const where = document.createElement("div");
  where.className = "menu-label";
  where.textContent = `In ${targetFolder() || hooks.rootName() || "the project"}`;
  menu.append(where);
  const items = [
    ["page", "New page", "Cmd+Option+N"],
    ["folder", "New folder", ""],
    ["package", "New package", ""],
    ["import", "Import files…", ""],
  ];
  for (const [kind, label, keys] of items) {
    const item = document.createElement("button");
    item.type = "button";
    item.setAttribute("role", "menuitem");
    item.dataset.kind = kind;
    item.textContent = label;
    if (keys) item.title = keys;
    item.addEventListener("click", () => {
      closeMenu();
      if (kind === "import") picker.click();
      else startNew(kind);
    });
    menu.append(item);
  }
  const box = plus.getBoundingClientRect();
  menu.style.left = `${box.left}px`;
  menu.style.top = `${box.bottom + 2}px`;
  document.body.append(menu);
  plus.setAttribute("aria-expanded", "true");
  menu.querySelector("button").focus();
}

/** The <ul> that lists folder `folder`'s contents (opening it), or the tree itself for the top. */
function listOf(folder) {
  if (!folder) return tree;
  const li = tree.querySelector(`li.dir[data-path="${CSS.escape(folder)}"]`);
  const details = li?.querySelector(":scope > details");
  if (!details) return tree;
  details.open = true;
  return details.querySelector(":scope > ul");
}

function cancel() {
  editing?.remove();
  editing = null;
}

/** Show a name box for a new `kind` ("page", "folder", "package") in the target folder. */
export function startNew(kind = "page") {
  showView("explorer", { toggle: false });
  cancel();
  say("");
  const folder = targetFolder();
  const li = document.createElement("li");
  li.className = "new-entry";
  const input = document.createElement("input");
  input.type = "text";
  input.maxLength = 255;
  input.autocomplete = "off";
  input.spellcheck = false;
  input.placeholder = KINDS[kind].placeholder;
  input.setAttribute("aria-label", `${KINDS[kind].label} in ${folder || hooks.rootName() || "the project"}`);
  li.append(input);
  listOf(folder).prepend(li);
  editing = li;
  input.focus();
  let busy = false;
  input.addEventListener("keydown", async (e) => {
    if (e.key === "Escape") {
      e.preventDefault();
      cancel();
    } else if (e.key === "Enter" && !busy) {
      e.preventDefault();
      busy = true;
      const done = await create(kind, folder, input.value.trim());
      busy = false;
      if (done) cancel();
      else input.focus();
    }
  });
  input.addEventListener("blur", () => {
    // leaving an empty box cancels; a typed name stays until Enter or Escape
    setTimeout(() => {
      if (editing === li && !busy && !input.value.trim() && document.activeElement !== input) cancel();
    }, 150);
  });
}

async function create(kind, folder, typed) {
  if (kind === "folder") {
    if (!typed) {
      say("Type a name for the folder.");
      return false;
    }
    try {
      const { path } = await newFolder(folder, typed);
      chosen = path;
      say(`Made ${path}`);
      await hooks.refresh();
      listOf(path);
      return true;
    } catch (err) {
      say(`Not made: ${err.message}`);
      return false;
    }
  }
  // An empty name is "Untitled", then "Untitled 2", ...: the user did not pick that name, so a free one is fine.
  const names = typed ? [typed] : Array.from({ length: MAX_UNTITLED }, (_, i) => (i ? `${UNTITLED} ${i + 1}` : UNTITLED));
  for (const name of names) {
    try {
      const { path } = await newDocument(folder, name, kind);
      say(`Made ${path}`);
      await hooks.onCreated(path, kind);
      return true;
    } catch (err) {
      if (err instanceof ApiError && err.status === 409 && !typed) continue;
      say(`Not made: ${err.message}`);
      return false;
    }
  }
  say("Not made: too many untitled documents here");
  return false;
}

async function importPicked() {
  const files = [...picker.files];
  picker.value = "";
  if (!files.length) return;
  const folder = targetFolder();
  const label = folder || hooks.rootName() || "the project";
  say(`Copying into ${label}...`);
  const items = files.map((file) => ({ kind: "file", parts: [file.name], file }));
  const result = await copyItems(items, folder, { copyFile, copyFolder });
  say(summary(result, label));
  await hooks.refresh();
}

/** Start a new page (Cmd+Option+N, File > New Document…). */
export function startNewDocument() {
  startNew("page");
}

/** `onCreated(path, kind)`: a page or package was made (open it); `refresh()`: reload the tree; `rootName()`: the
 *  project's name; `currentFolder()`: the folder of the document shown (where new items go by default). */
export function initFiles(given) {
  hooks = { ...hooks, ...given };
  plus.addEventListener("click", (e) => {
    e.stopPropagation();
    if (menu) closeMenu();
    else openMenu();
  });
  picker.addEventListener("change", importPicked);
  // A click in the tree picks where new items go: a folder itself, or the folder of a file.
  tree.addEventListener("click", (e) => {
    const row = e.target.closest("li[data-path]");
    if (!row || row.classList.contains("new-entry")) return;
    chosen = row.classList.contains("dir") ? row.dataset.path : folderOf(row.dataset.path);
  });
  document.addEventListener("click", (e) => {
    if (menu && !menu.contains(e.target)) closeMenu();
  });
  document.addEventListener("keydown", (e) => {
    if (menu && e.key === "Escape") closeMenu();
  });
  window.addEventListener("blur", closeMenu);
  window.addEventListener("mdqr-new-document", startNewDocument); // the desktop app's File > New Document…
}

/** Forget the folder picked by a click (a new document was opened elsewhere). */
export function followCurrent() {
  chosen = null;
}
