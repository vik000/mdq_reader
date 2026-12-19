// R20.5 The Files tree's own menu (right-click a file or folder): Rename (F2) and Duplicate; later features add
// Move, Trash and Reveal. R22 turns this into the app-wide context menu. Package members are not in it: a package
// is renamed or moved whole, and its files are managed in the Data pane (R6.9).
//
// Rename happens in place: the row's name becomes a text box with the name selected (without its suffix, as in
// Finder); Enter renames, Escape cancels. The server moves the file's versions and draft with it.
import { duplicateEntry, renameEntry } from "./api.js";

const tree = document.getElementById("mdqr-tree");
const note = document.getElementById("mdqr-new-note");

let hooks = {
  canChange: () => true, // (path) -> true, or a reason it cannot change now (unsaved edits)
  onRenamed: async () => {}, // (oldPath, newPath, kind)
  onDuplicated: async () => {}, // (newPath)
  extraItems: () => [], // (row) -> [[label, action, keys]] added by later features
};
let menu = null;

function say(text) {
  note.hidden = !text;
  note.textContent = text;
}

/** The tree row (li) a click or key went to, if it is a file or folder of the project (not a package member). */
export function rowOf(element) {
  const row = element?.closest?.("#mdqr-tree li[data-path]");
  if (!row || row.classList.contains("new-entry") || element.closest(".members")) return null;
  return row;
}

function closeMenu() {
  menu?.remove();
  menu = null;
}

function item(label, action, keys = "") {
  const button = document.createElement("button");
  button.type = "button";
  button.setAttribute("role", "menuitem");
  button.textContent = label;
  if (keys) {
    const k = document.createElement("span");
    k.className = "keys";
    k.textContent = keys;
    button.append(k);
  }
  button.addEventListener("click", () => {
    closeMenu();
    action();
  });
  return button;
}

function openMenu(row, x, y) {
  closeMenu();
  menu = document.createElement("div");
  menu.className = "mdqr-menu";
  menu.setAttribute("role", "menu");
  menu.setAttribute("aria-label", row.dataset.path);
  menu.append(item("Rename", () => startRename(row), "F2"), item("Duplicate", () => duplicate(row)));
  for (const [label, action, keys] of hooks.extraItems(row)) menu.append(item(label, action, keys));
  menu.style.left = `${x}px`;
  menu.style.top = `${y}px`;
  document.body.append(menu);
  menu.querySelector("button").focus();
}

/** The element showing the row's name: a file's button or span, a folder's <summary>. */
function label(row) {
  return row.classList.contains("dir")
    ? row.querySelector(":scope > details > summary")
    : row.querySelector(":scope > .row > .file, :scope > .file, :scope > .data-file, :scope > .other-file");
}

function blocked(path) {
  const reason = hooks.canChange(path);
  if (reason === true) return false;
  say(reason);
  return true;
}

/** Rename `row` in place. */
export function startRename(row) {
  const path = row.dataset.path;
  if (blocked(path)) return;
  const shown = label(row);
  if (!shown) return;
  const name = path.slice(path.lastIndexOf("/") + 1);
  const input = document.createElement("input");
  input.type = "text";
  input.className = "rename";
  input.value = name;
  input.maxLength = 255;
  input.spellcheck = false;
  input.autocomplete = "off";
  input.setAttribute("aria-label", `Rename ${name}`);
  shown.hidden = true;
  shown.after(input);
  input.focus();
  const dot = row.classList.contains("dir") ? -1 : name.lastIndexOf(".");
  input.setSelectionRange(0, dot > 0 ? dot : name.length);
  let done = false;
  const finish = () => {
    done = true;
    input.remove();
    shown.hidden = false;
  };
  input.addEventListener("click", (e) => e.stopPropagation()); // a click in the box must not open the file
  input.addEventListener("keydown", async (e) => {
    e.stopPropagation(); // typed letters are not the page's shortcuts
    if (e.key === "Escape") {
      e.preventDefault();
      finish();
    } else if (e.key === "Enter") {
      e.preventDefault();
      const typed = input.value.trim();
      if (!typed || typed === name) {
        finish();
        return;
      }
      try {
        const moved = await renameEntry(path, typed);
        finish();
        say(moved.history_kept ? "" : `Renamed; the old history of ${typed} was left where it was.`);
        await hooks.onRenamed(path, moved.path, moved.kind);
      } catch (err) {
        say(`Not renamed: ${err.message}`);
        input.focus();
      }
    }
  });
  input.addEventListener("blur", () => setTimeout(() => {
    if (!done && document.activeElement !== input) finish();
  }, 150));
}

async function duplicate(row) {
  try {
    const made = await duplicateEntry(row.dataset.path);
    say(`Made ${made.path}`);
    await hooks.onDuplicated(made.path);
  } catch (err) {
    say(`Not duplicated: ${err.message}`);
  }
}

/** `canChange(path)`: true or why not; `onRenamed(old, new, kind)`, `onDuplicated(path)`: refresh after a change;
 *  `extraItems(row)`: more menu items ([label, action, keys]). */
export function initTreeMenu(given) {
  hooks = { ...hooks, ...given };
  tree.addEventListener("contextmenu", (e) => {
    const row = rowOf(e.target);
    if (!row) return;
    e.preventDefault();
    openMenu(row, e.clientX, e.clientY);
  });
  tree.addEventListener("keydown", (e) => {
    if (e.key !== "F2") return;
    const row = rowOf(e.target);
    if (!row) return;
    e.preventDefault();
    startRename(row);
  });
  document.addEventListener("click", (e) => {
    if (menu && !menu.contains(e.target)) closeMenu();
  });
  document.addEventListener("keydown", (e) => {
    if (menu && e.key === "Escape") closeMenu();
  });
  window.addEventListener("blur", closeMenu);
}
