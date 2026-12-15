// R9.5: drop files and folders from the desktop onto the Explorer to copy them into the project.
//
// The drop target is the folder under the pointer (a file row means the folder it is in; empty space means the
// project's top folder). Dropped folders are walked with the browser's file-system entries and recreated one
// folder and one file at a time through api.js. The server never overwrites: a taken name becomes "name 2", and
// files inside a renamed folder go into the renamed folder.
import { copyFile, copyFolder } from "./api.js";

export const MAX_DROP_FILES = 2000; // one drop; more is cut off with a note rather than copied for minutes

/** True if a drag carries files from outside the page (not text or a link dragged inside it). */
export function carriesFiles(dataTransfer) {
  return !!dataTransfer && Array.from(dataTransfer.types || []).includes("Files");
}

/** The root-relative folder a drop on `element` goes to: the folder row it is in, or "" (the project's top). */
export function dropFolder(element) {
  const row = element instanceof Element ? element.closest("li[data-path]") : null;
  if (!row) return "";
  const path = row.dataset.path;
  if (row.classList.contains("dir")) return path;
  const slash = path.lastIndexOf("/");
  return slash < 0 ? "" : path.slice(0, slash);
}

function readBatch(reader) {
  return new Promise((resolve, reject) => reader.readEntries(resolve, reject));
}

function entryFile(entry) {
  return new Promise((resolve, reject) => entry.file(resolve, reject));
}

/** Everything a drop holds, as a flat list in copy order (a folder before its contents):
 *  {kind: "dir" | "file", parts: [names from the dropped item down], file?}. Hidden names (".DS_Store", ".git")
 *  are left out and counted. `roots` are FileSystemEntry objects (webkitGetAsEntry) or plain {file} items when
 *  the browser gives no entries. */
export async function collect(roots, limit = MAX_DROP_FILES) {
  const items = [];
  let hidden = 0;
  let files = 0;
  let truncated = false;
  async function walk(entry, parts) {
    if (truncated) return;
    if (entry.name.startsWith(".")) {
      hidden += 1;
      return;
    }
    const here = [...parts, entry.name];
    if (entry.isDirectory) {
      items.push({ kind: "dir", parts: here });
      const reader = entry.createReader();
      // readEntries answers in batches (about 100 at a time in Chromium); an empty batch means "no more".
      for (let batch = await readBatch(reader); batch.length; batch = await readBatch(reader)) {
        const sorted = [...batch].sort((a, b) => a.name.localeCompare(b.name));
        for (const child of sorted) await walk(child, here);
      }
    } else {
      if (files >= limit) {
        truncated = true;
        return;
      }
      files += 1;
      items.push({ kind: "file", parts: here, file: await entryFile(entry) });
    }
  }
  for (const root of roots) {
    if (root.entry) await walk(root.entry, []);
    else if (root.file && !root.file.name.startsWith(".")) {
      if (files >= limit) truncated = true;
      else {
        files += 1;
        items.push({ kind: "file", parts: [root.file.name], file: root.file });
      }
    } else if (root.file) hidden += 1;
  }
  return { items, hidden, truncated };
}

/** The dropped items of a drop event, read synchronously: DataTransfer items are only usable during the event. */
export function droppedRoots(dataTransfer) {
  const roots = [];
  const list = Array.from(dataTransfer.items || []).filter((item) => item.kind === "file");
  if (list.length) {
    for (const item of list) {
      const entry = typeof item.webkitGetAsEntry === "function" ? item.webkitGetAsEntry() : null;
      // Entries only for folders: a dropped file is taken with getAsFile(), which every browser gives during the
      // drop. WebKit can hand out a file entry that has no file behind it ("Path does not exist", R9.8).
      if (entry && entry.isDirectory) roots.push({ entry });
      else {
        const file = item.getAsFile();
        if (file) roots.push({ file });
        else if (entry) roots.push({ entry }); // no file object: the entry is all there is
      }
    }
  } else {
    for (const file of Array.from(dataTransfer.files || [])) roots.push({ file });
  }
  return roots;
}

/** Copy collected items into `folder`, one at a time. Resolves to {copied, renamed, failed: [{name, message}],
 *  first} where `first` is the path of the first top-level item copied. A folder that fails takes its contents
 *  with it (they are reported as failed too). */
export async function copyItems(items, folder, api = { copyFile, copyFolder }) {
  const placed = new Map(); // dropped folder path ("a/b") -> where it was really created
  const result = { copied: 0, renamed: 0, failed: [], first: null };
  for (const item of items) {
    const parentKey = item.parts.slice(0, -1).join("/");
    const name = item.parts[item.parts.length - 1];
    const label = item.parts.join("/");
    const parent = parentKey ? placed.get(parentKey) : folder;
    if (parent === undefined) {
      result.failed.push({ name: label, message: "its folder could not be created" });
      continue;
    }
    try {
      const answer = item.kind === "dir" ? await api.copyFolder(parent, name) : await api.copyFile(parent, name, item.file);
      if (item.kind === "dir") placed.set(label, answer.path);
      else result.copied += 1;
      if (answer.renamed) result.renamed += 1;
      if (result.first === null && item.parts.length === 1) result.first = answer.path;
    } catch (err) {
      result.failed.push({ name: label, message: err.message });
    }
  }
  return result;
}

/** One line for the Explorer after a drop. */
export function summary(result, folderLabel, { hidden = 0, truncated = false } = {}) {
  const files = `${result.copied} file${result.copied === 1 ? "" : "s"}`;
  const parts = [`Copied ${files} into ${folderLabel}.`];
  if (result.renamed) parts.push(`${result.renamed} renamed because the name was taken.`);
  if (result.failed.length) {
    const f = result.failed[0];
    parts.push(`${result.failed.length} not copied (${f.name}: ${f.message}).`);
  }
  if (hidden) parts.push(`${hidden} hidden item${hidden === 1 ? "" : "s"} skipped.`);
  if (truncated) parts.push(`Only the first ${MAX_DROP_FILES} files were copied.`);
  return parts.join(" ");
}

/** Make `zone` (the Explorer) accept drops. `refresh()` reloads the file list; `note` shows the outcome;
 *  `rootName()` names the project's top folder in the note. */
export function initDrop({ zone, note, refresh, rootName }) {
  let busy = false;
  let marked = null;

  function mark(element) {
    const folder = element ? dropFolder(element) : null;
    const row = folder ? zone.querySelector(`li.dir[data-path="${CSS.escape(folder)}"]`) : null;
    if (marked && marked !== row) marked.classList.remove("drop-target");
    marked = row;
    if (row) row.classList.add("drop-target");
    zone.classList.toggle("dropping", element !== null);
  }

  zone.addEventListener("dragover", (e) => {
    if (!carriesFiles(e.dataTransfer)) return;
    e.preventDefault();
    e.dataTransfer.dropEffect = busy ? "none" : "copy";
    mark(e.target);
  });
  zone.addEventListener("dragleave", (e) => {
    if (!zone.contains(e.relatedTarget)) mark(null);
  });
  zone.addEventListener("drop", async (e) => {
    if (!carriesFiles(e.dataTransfer)) return;
    e.preventDefault();
    e.stopPropagation();
    const folder = dropFolder(e.target);
    mark(null);
    if (busy) return;
    busy = true;
    const roots = droppedRoots(e.dataTransfer); // before any await: the drop's data is gone afterwards
    const label = folder || rootName() || "the project";
    note.hidden = false;
    note.textContent = `Copying into ${label}...`;
    try {
      const found = await collect(roots);
      const result = await copyItems(found.items, folder);
      note.textContent = summary(result, label, found);
      zone.dispatchEvent(new CustomEvent("mdqr-dropped", { detail: { folder, ...result } }));
    } catch (err) {
      note.textContent = `Could not copy: ${err.message}`;
    } finally {
      busy = false;
      refresh();
    }
  });

  // Anywhere else, a dropped file must not replace the page (the browser's default is to open it).
  for (const type of ["dragover", "drop"]) {
    window.addEventListener(type, (e) => {
      if (carriesFiles(e.dataTransfer) && !zone.contains(e.target)) {
        e.preventDefault();
        e.dataTransfer.dropEffect = "none";
      }
    });
  }
}
