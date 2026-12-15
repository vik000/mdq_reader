// R12.3: the Versions tab of the right pane. Lists the versions of the file the shown document is saved in (the
// document itself, or the whole package it is in): Current first, then older versions newest first, the Original
// last. Clicking one shows it rendered, read-only (main.js renders it and shows the banner).
import { versions as fetchVersions } from "./api.js";

let panel = null;
let hooks = { onView: () => {} };
let shownPath = null; // the document whose versions are listed
let request = 0;

/** When a version was written, in the user's own format. */
export function when(at) {
  const date = new Date(at);
  return Number.isNaN(date.getTime()) ? at : date.toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
}

function size(bytes) {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

function note(text, cls = "note") {
  const p = document.createElement("p");
  p.className = cls;
  p.textContent = text;
  return p;
}

/** One row: a button that shows the version (or the current file), with its time, size and note. */
function row(id, label, details, viewing) {
  const li = document.createElement("li");
  li.dataset.version = id;
  const button = document.createElement("button");
  button.type = "button";
  button.className = "version";
  if (viewing) button.setAttribute("aria-current", "true");
  const name = document.createElement("b");
  name.textContent = label;
  const meta = document.createElement("span");
  meta.className = "meta";
  meta.textContent = details;
  button.append(name, meta);
  button.addEventListener("click", () => hooks.onView(id === "current" ? null : id));
  li.append(button);
  return li;
}

/** Fill the panel for document `path`; `viewing` is the version shown (null: the document as it is now). */
export async function showVersions(path, viewing = null) {
  if (!panel) return;
  const mine = ++request;
  shownPath = path;
  if (path === null) {
    panel.replaceChildren(note("Open a document to see its versions."));
    return;
  }
  let data;
  try {
    data = await fetchVersions(path);
  } catch (err) {
    if (mine === request) panel.replaceChildren(note(`No versions: ${err.message}`));
    return;
  }
  if (mine !== request) return;
  const head = document.createElement("p");
  head.className = "note";
  head.textContent = data.package
    ? `Versions of the package ${data.file}: a package is saved whole.`
    : `Versions of ${data.file}.`;
  const parts = [head];
  if (data.problem) parts.push(note(data.problem, "note bad"));
  const list = document.createElement("ul");
  list.className = "versions";
  if (data.current) {
    const outside = data.changed_outside ? " · changed outside the reader" : "";
    list.append(row("current", "Current", `on disk · ${size(data.current.size)}${outside}`, viewing === null));
  }
  for (const v of data.versions) {
    const details = [when(v.at), size(v.size), v.note].filter(Boolean).join(" · ");
    list.append(row(v.id, v.label, details, viewing === v.id));
  }
  parts.push(list);
  if (!data.versions.length && !data.problem) {
    parts.push(note("No older versions yet. The reader keeps the original the first time this file changes, "
      + "and every save after that."));
  }
  panel.replaceChildren(...parts);
  panel.dataset.file = data.file;
}

/** The document whose versions are listed (null: none). */
export function listedPath() {
  return shownPath;
}

export function initVersions(element, { onView }) {
  panel = element;
  hooks = { onView };
}
