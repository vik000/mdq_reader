// R12.3: the Versions tab of the right pane. Lists the versions of the file the shown document is saved in (the
// document itself, or the whole package it is in): Current first, then older versions newest first, the Original
// last. Clicking one shows it rendered, read-only (main.js renders it and shows the banner).
import {
  compareVersions, encryptHistory, restoreVersion, sharePackage, unlockHistory, versions as fetchVersions,
} from "./api.js";

let panel = null;
let hooks = { onView: () => {}, onCompare: () => {}, onRestored: () => {}, onShared: () => {} };
let listed = null; // the last answer of versions(): its current hash is what a restore saves against
let shownPath = null; // the document whose versions are listed
let request = 0;

/** When a version was written, in the user's own format. */
export function when(at) {
  const date = new Date(at);
  return Number.isNaN(date.getTime()) ? at : date.toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
}

/** A size in whole units, with integer arithmetic only (the reader never formats numbers as floats, R4.6). */
function size(bytes) {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${Math.max(1, Math.round(bytes / 1024))} KB`;
  return `${Math.round(bytes / (1024 * 1024))} MB`;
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
  // R12.4: tick two to compare them
  const tick = document.createElement("input");
  tick.type = "checkbox";
  tick.className = "pick";
  tick.value = id;
  tick.setAttribute("aria-label", `Compare ${label}`);
  tick.addEventListener("change", updateCompare);
  li.append(tick, button);
  if (id !== "current") li.append(restoreButton(id, label)); // R12.5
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
  if (data.history === "package") {
    // R14.2: a member of a package: its history is kept inside the package itself
    head.textContent = `Versions of ${data.file}, kept inside ${data.package_file}.`;
  } else {
    head.textContent = data.package
      ? `Versions of the package ${data.file}: a package is saved whole.`
      : `Versions of ${data.file}.`;
  }
  const parts = [head];
  if (data.history === "package" && data.sealed) {
    // R14.5: the history is encrypted with its own passphrase
    parts.push(note("The history is encrypted with its own passphrase. The document itself is not.", "note privacy"));
    if (data.history_locked) parts.push(historyKeyForm(path, null));
  } else if (data.history === "package" && !data.encrypted && data.versions.length) {
    parts.push(note("Anyone who unzips the package can read this history, deleted text included.", "note privacy"));
  }
  if (data.history === "package" && data.current) {
    parts.push(shareButton(path, data.package_file));
    if (!data.encrypted && !data.sealed && data.versions.length) parts.push(encryptButton(path, data.current.sha256));
  }
  if (data.problem && !data.history_locked) parts.push(note(data.problem, "note bad"));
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
  const folder = data.folder || [];
  if (folder.length) {
    // R14.2: whole-package versions the project folder kept (before the package kept its own history)
    const title = document.createElement("h3");
    title.className = "versions-folder";
    title.textContent = "Saved in the project folder";
    const older = document.createElement("ul");
    older.className = "versions folder";
    for (const v of folder) {
      const details = [when(v.at), size(v.size), v.note].filter(Boolean).join(" · ");
      older.append(row(v.id, v.label, details, viewing === v.id));
    }
    parts.push(title, older);
  }
  if (data.versions.length || folder.length) {
    const compare = document.createElement("button");
    compare.type = "button";
    compare.className = "compare-picked";
    compare.textContent = "Compare";
    compare.title = "Tick two versions, then compare them";
    compare.disabled = true;
    compare.addEventListener("click", () => {
      const ids = picked();
      if (ids.length === 2) hooks.onCompare(ids[1], ids[0]); // the list is newest first: older one first
    });
    parts.push(compare);
  }
  if (!data.versions.length && !data.problem) {
    parts.push(note(data.history === "package"
      ? "No versions yet. The first save keeps the original inside the package, and every save after that."
      : "No older versions yet. The reader keeps the original the first time this file changes, "
        + "and every save after that."));
  }
  panel.replaceChildren(...parts);
  panel.dataset.file = data.file;
  listed = data;
}

function picked() {
  return [...panel.querySelectorAll("input.pick:checked")].map((box) => box.value);
}

function updateCompare() {
  const button = panel.querySelector("button.compare-picked");
  if (button) button.disabled = picked().length !== 2;
}

/** R12.4: show what changed from version `a` to `b` of document `path` in `body`; `title` and `note` say which. */
export async function showCompare({ body, title, note: noteEl }, path, a, b) {
  title.textContent = "Comparing…";
  noteEl.textContent = "";
  body.replaceChildren();
  let data;
  try {
    data = await compareVersions(path, a, b);
  } catch (err) {
    title.textContent = "Cannot compare";
    noteEl.textContent = err.message;
    return;
  }
  title.textContent = `${data.file}: ${data.a.label} → ${data.b.label}`;
  noteEl.textContent = data.identical ? "identical" : data.truncated ? "too many changes: only the first ones are shown" : "";
  if (data.identical) {
    body.append(note(`${data.a.label} and ${data.b.label} are identical.`));
    return;
  }
  for (const file of data.files) {
    if (data.files.length > 1 || file.name !== data.file) {
      const h = document.createElement("h3");
      h.className = `diff-file ${file.status}`;
      h.textContent = `${file.name} (${file.status === "binary" ? "changed, not text" : file.status})`;
      body.append(h);
    }
    if (!file.lines.length) continue;
    const pre = document.createElement("pre");
    pre.className = "diff";
    const fragment = document.createDocumentFragment();
    for (const line of file.lines) {
      const span = document.createElement("span");
      span.className = { "+": "add", "-": "del", "@": "hunk", " ": "same" }[line.op] || "same";
      span.textContent = (line.op === "@" ? "" : `${line.op} `) + line.text;
      fragment.append(span);
    }
    pre.append(fragment);
    body.append(pre);
  }
}

// --- R14.3 share without history: a clean copy beside the package ------------------------------------------

function shareButton(path, packageFile) {
  const button = document.createElement("button");
  button.type = "button";
  button.className = "share";
  button.textContent = "Share without history";
  button.title = `Save a copy of ${packageFile} without its history, beside it (nothing is overwritten)`;
  button.addEventListener("click", async () => {
    button.disabled = true;
    panel.querySelector("p.shared")?.remove();
    let message;
    try {
      const result = await sharePackage(path);
      message = note(`Saved a copy without history: ${result.path}`, "note shared");
      hooks.onShared(result.path);
    } catch (err) {
      message = note(`No copy made: ${err.message}`, "note bad shared");
    }
    button.disabled = false;
    button.after(message);
  });
  return button;
}

// --- R14.5 an encrypted history: its own passphrase, asked in the panel (no browser dialog) -------------------

function passwordInput(label, cls) {
  const input = document.createElement("input");
  input.type = "password";
  input.className = cls;
  input.autocomplete = "off";
  input.setAttribute("aria-label", label);
  input.placeholder = label;
  return input;
}

/** A form for the history's passphrase: to unlock it (`base` null) or to encrypt it (typed twice). */
function historyKeyForm(path, base) {
  const form = document.createElement("form");
  form.className = "history-key";
  const first = passwordInput(base ? "New history passphrase" : "History passphrase", "passphrase");
  const again = base ? passwordInput("Same passphrase again", "again") : null;
  const submit = document.createElement("button");
  submit.type = "submit";
  submit.textContent = base ? "Encrypt history" : "Unlock history";
  const out = document.createElement("p");
  out.className = "note history-key-note";
  out.setAttribute("role", "status");
  if (base) out.textContent = "If you lose this passphrase, the history is lost. The document is not.";
  form.append(...[first, again, submit, out].filter(Boolean));
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const passphrase = first.value;
    first.value = "";
    if (again) {
      const repeated = again.value;
      again.value = "";
      if (!passphrase || passphrase !== repeated) {
        out.textContent = "The two passphrases are not the same.";
        return;
      }
    }
    submit.disabled = true;
    try {
      if (base) await encryptHistory(path, passphrase, base);
      else await unlockHistory(path, passphrase);
      await showVersions(path);
      if (base) panel.prepend(note("History encrypted.", "note"));
    } catch (err) {
      submit.disabled = false;
      out.textContent = base ? `Not encrypted: ${err.message}` : `Not unlocked: ${err.message}`;
    }
  });
  setTimeout(() => first.focus());
  return form;
}

function encryptButton(path, base) {
  const button = document.createElement("button");
  button.type = "button";
  button.className = "encrypt-history";
  button.textContent = "Encrypt history…";
  button.title = "Encrypt this package's history with its own passphrase (the document stays readable)";
  button.addEventListener("click", () => button.replaceWith(historyKeyForm(path, base)));
  return button;
}

// --- R12.5 restore: an older version written back as a new one, after a confirmation -------------------------

function restoreButton(id, label) {
  const button = document.createElement("button");
  button.type = "button";
  button.className = "restore";
  button.textContent = "Restore";
  button.title = `Write ${label} back as a new version (nothing is deleted)`;
  button.addEventListener("click", () => askRestore(button.closest("li"), id, label));
  return button;
}

/** Ask in the row itself (no browser dialog): "Restore Version 2 as a new version?" [Restore] [Cancel]. */
export function askRestore(li, id, label) {
  if (!li || li.querySelector(".confirm")) return;
  const box = document.createElement("div");
  box.className = "confirm";
  box.setAttribute("role", "group");
  const text = document.createElement("span");
  text.textContent = `Restore ${label} as a new version? The current text stays in the history.`;
  const yes = document.createElement("button");
  yes.type = "button";
  yes.className = "yes";
  yes.textContent = "Restore";
  const no = document.createElement("button");
  no.type = "button";
  no.className = "no";
  no.textContent = "Cancel";
  no.addEventListener("click", () => box.remove());
  yes.addEventListener("click", () => doRestore(box, id));
  box.append(text, yes, no);
  li.append(box);
  yes.focus();
}

async function doRestore(box, id) {
  if (!listed || !listed.current) return;
  for (const b of box.querySelectorAll("button")) b.disabled = true;
  try {
    const result = await restoreVersion(shownPath, id, listed.current.sha256);
    hooks.onRestored(result.version);
  } catch (err) {
    const why = err.status === 409 && err.code === "MDQ_READER_CHANGED_ON_DISK"
      ? "The file changed on disk since this list was shown. The list is up to date now: try again."
      : `Not restored: ${err.message}`;
    await showVersions(shownPath);
    panel.prepend(note(why, "note bad"));
  }
}

/** Restore the version shown in the banner (from main.js): opens the confirmation in its row. */
export function restoreShown(id) {
  const li = panel && panel.querySelector(`li[data-version="${CSS.escape(id)}"]`);
  const label = li ? li.querySelector("b").textContent : id;
  askRestore(li, id, label);
}

/** The document whose versions are listed (null: none). */
export function listedPath() {
  return shownPath;
}

export function initVersions(element, { onView, onCompare, onRestored, onShared = () => {} }) {
  panel = element;
  hooks = { onView, onCompare, onRestored, onShared };
}
