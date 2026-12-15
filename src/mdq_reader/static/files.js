// R13.6 Files view: make a new document (a name, a folder, then it opens in the editor) and see the documents
// changed lately. Cmd+Option+N (Ctrl+Alt+N elsewhere) comes here with the name ready to type; in the desktop app the
// File menu's New Document… does the same. New project… (Cmd+Shift+N) is here too in the desktop app.
import { ApiError, newDocument, projects, recentDocuments, tree } from "./api.js";
import { onViewShown, showView } from "./activity.js";
import { askDesktop } from "./desktop.js";
import { when } from "./versions.js";

const form = document.getElementById("mdqr-new-doc");
const nameInput = document.getElementById("mdqr-new-name");
const folderSelect = document.getElementById("mdqr-new-folder");
const note = document.getElementById("mdqr-new-note");
const recentList = document.getElementById("mdqr-recent-docs");
const recentNote = document.getElementById("mdqr-recent-note");
const actions = document.getElementById("mdqr-files-actions");

const UNTITLED = "Untitled";
const MAX_UNTITLED = 50;

let hooks = { onCreated: () => {}, onOpen: () => {}, currentFolder: () => "" };

async function fillFolders() {
  const keep = folderSelect.value;
  let folders = [];
  try {
    const listing = await tree();
    folders = listing.entries.filter((e) => e.kind === "dir").map((e) => e.path);
    folderSelect.dataset.root = listing.root;
  } catch {
    // the top folder only
  }
  const top = document.createElement("option");
  top.value = "";
  top.textContent = `${folderSelect.dataset.root || "Project"} (top)`;
  folderSelect.replaceChildren(top, ...folders.map((path) => {
    const option = document.createElement("option");
    option.value = path;
    option.textContent = path;
    return option;
  }));
  const wanted = keep || hooks.currentFolder();
  folderSelect.value = folders.includes(wanted) ? wanted : "";
}

async function fillRecent() {
  try {
    const { documents } = await recentDocuments();
    recentList.replaceChildren(...documents.map((d) => {
      const li = document.createElement("li");
      const button = document.createElement("button");
      button.type = "button";
      button.className = "project";
      const name = document.createElement("span");
      name.className = "name";
      name.textContent = d.path.split("/").pop();
      const where = document.createElement("span");
      where.className = "where";
      where.textContent = `${d.path} · ${when(d.changed)}`;
      button.append(name, where);
      button.addEventListener("click", () => hooks.onOpen(d.path));
      li.append(button);
      return li;
    }));
    recentNote.textContent = documents.length ? "" : "No documents yet.";
  } catch (err) {
    recentNote.textContent = `Could not list the documents: ${err.message}`;
  }
}

async function fillActions() {
  try {
    actions.hidden = !(await projects()).can_switch; // New project… needs the desktop app
  } catch {
    actions.hidden = true;
  }
}

function refresh() {
  fillFolders();
  fillRecent();
  fillActions();
}

async function create(e) {
  e.preventDefault();
  const typed = nameInput.value.trim();
  const folder = folderSelect.value;
  note.textContent = "Creating…";
  // An empty name is "Untitled", then "Untitled 2", ...: the user did not pick that name, so a free one is fine.
  const names = typed ? [typed] : Array.from({ length: MAX_UNTITLED }, (_, i) => (i ? `${UNTITLED} ${i + 1}` : UNTITLED));
  for (const name of names) {
    try {
      const { path } = await newDocument(folder, name);
      nameInput.value = "";
      note.textContent = `Created ${path}`;
      fillRecent();
      await hooks.onCreated(path);
      return;
    } catch (err) {
      if (err instanceof ApiError && err.status === 409 && !typed) continue;
      note.textContent = `Not created: ${err.message}`;
      nameInput.focus();
      return;
    }
  }
  note.textContent = "Not created: too many untitled documents here";
}

/** Show the Files view with the name box ready (Cmd+Option+N, File > New Document…). */
export function startNewDocument() {
  showView("files", { toggle: false });
  note.textContent = "";
  folderSelect.value = [...folderSelect.options].some((o) => o.value === hooks.currentFolder()) ? hooks.currentFolder() : "";
  nameInput.focus();
  nameInput.select();
}

/** `onCreated(path)`: a document was made (open it for editing); `onOpen(path)`: a recent one was clicked;
 *  `currentFolder()`: the folder of the document shown (the default place for a new one). */
export function initFiles(given) {
  hooks = { ...hooks, ...given };
  form.addEventListener("submit", create);
  document.getElementById("mdqr-files-new-project").addEventListener("click", () => askDesktop("new-project"));
  window.addEventListener("mdqr-new-document", startNewDocument); // the desktop app's File > New Document…
  onViewShown("files", refresh);
}
