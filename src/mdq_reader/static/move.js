// R20.6 Move files and folders inside the project: drag a row of the Files tree onto a folder (or onto a file, to
// go beside it; or onto the empty part of the pane, to go to the top), or pick "Move to…" in the tree's menu.
//
// Before anything moves, the server lists the links that would break: links from other documents into what moves,
// and links of moved documents to the rest that no longer lead there from the new place. If there are any, a
// panel lists them and asks "Move anyway" or "Cancel"; nothing is rewritten in the documents (R20.6 only warns).
import { moveCheck, moveEntry } from "./api.js";
import { dropFolder } from "./drop.js";
import { rowOf } from "./treemenu.js";

const TYPE = "application/x-mdq-path"; // what a drag inside the tree carries: the row's path
const MAX_LISTED = 8;

const pane = document.getElementById("mdqr-files");
const tree = document.getElementById("mdqr-tree");
const note = document.getElementById("mdqr-new-note");

let hooks = {
  canChange: () => true, // (path) -> true or why not (unsaved edits)
  onMoved: async () => {}, // (oldPath, newPath, kind)
  rootName: () => "",
};
let dragged = null; // the path being dragged
let marked = null;
let panel = null;
let menu = null;

const parentOf = (path) => (path.includes("/") ? path.slice(0, path.lastIndexOf("/")) : "");
const nameOf = (path) => path.slice(path.lastIndexOf("/") + 1);

function say(text) {
  note.hidden = !text;
  note.textContent = text;
}

function mark(row) {
  if (marked && marked !== row) marked.classList.remove("move-target");
  marked = row;
  if (row) row.classList.add("move-target");
}

/** True if `folder` is `path` itself or inside it (a folder cannot go into itself). */
function intoItself(path, folder) {
  return folder === path || folder.startsWith(`${path}/`);
}

function closePanel() {
  panel?.remove();
  panel = null;
}

/** Ask, in the pane, whether to move although `links` would break. Resolves to true (move) or false. */
function confirmBreaks(path, folder, links, complete) {
  closePanel();
  return new Promise((resolve) => {
    panel = document.createElement("div");
    panel.className = "move-confirm";
    panel.setAttribute("role", "alertdialog");
    panel.setAttribute("aria-label", "Links would break");
    const head = document.createElement("p");
    const n = links.length;
    head.textContent = `Moving ${nameOf(path)} to ${folder || hooks.rootName() || "the top"} breaks ${n} link${n === 1 ? "" : "s"}:`;
    const list = document.createElement("ul");
    for (const link of links.slice(0, MAX_LISTED)) {
      const li = document.createElement("li");
      li.textContent = `${link.document}: ${link.written}`;
      li.title = `leads to ${link.target}`;
      list.append(li);
    }
    if (n > MAX_LISTED) {
      const more = document.createElement("li");
      more.textContent = `and ${n - MAX_LISTED} more`;
      list.append(more);
    }
    const tail = document.createElement("p");
    tail.className = "note";
    tail.textContent = complete ? "The links are not changed; fix them after the move, or cancel."
      : "Only the first documents of this large project were checked.";
    const yes = document.createElement("button");
    yes.type = "button";
    yes.textContent = "Move anyway";
    const no = document.createElement("button");
    no.type = "button";
    no.textContent = "Cancel";
    const done = (answer) => {
      closePanel();
      resolve(answer);
    };
    yes.addEventListener("click", () => done(true));
    no.addEventListener("click", () => done(false));
    panel.addEventListener("keydown", (e) => {
      if (e.key === "Escape") {
        e.preventDefault();
        done(false);
      }
    });
    const buttons = document.createElement("div");
    buttons.className = "buttons";
    buttons.append(yes, no);
    panel.append(head, list, tail, buttons);
    pane.querySelector(".pane-head").after(panel);
    no.focus();
  });
}

/** Move `path` into `folder` ("" = the top), after checking the links. */
export async function moveTo(path, folder) {
  if (parentOf(path) === folder) return;
  if (intoItself(path, folder)) {
    say("A folder cannot go inside itself.");
    return;
  }
  const reason = hooks.canChange(path);
  if (reason !== true) {
    say(reason);
    return;
  }
  say(`Checking links before moving ${nameOf(path)}…`);
  try {
    const { links, complete } = await moveCheck(path, folder);
    if (links.length && !(await confirmBreaks(path, folder, links, complete))) {
      say("");
      return;
    }
    const moved = await moveEntry(path, folder);
    say(`Moved to ${moved.path}`);
    await hooks.onMoved(path, moved.path, moved.kind);
  } catch (err) {
    say(`Not moved: ${err.message}`);
  }
}

function closeMenu() {
  menu?.remove();
  menu = null;
}

/** The "Move to…" menu: every folder of the project (and the top) except where `path` is and inside it. */
export function openMoveMenu(path, x, y) {
  // opened from another menu's click: wait until that click has finished bubbling (it would close this menu)
  setTimeout(() => showMoveMenu(path, x, y), 0);
}

function showMoveMenu(path, x, y) {
  closeMenu();
  menu = document.createElement("div");
  menu.className = "mdqr-menu move-menu";
  menu.setAttribute("role", "menu");
  menu.setAttribute("aria-label", `Move ${nameOf(path)} to`);
  const folders = ["", ...[...tree.querySelectorAll("li.dir[data-path]")].map((li) => li.dataset.path)];
  for (const folder of folders) {
    if (folder === parentOf(path) || intoItself(path, folder)) continue;
    const item = document.createElement("button");
    item.type = "button";
    item.setAttribute("role", "menuitem");
    item.textContent = folder || `${hooks.rootName() || "Project"} (top)`;
    item.addEventListener("click", () => {
      closeMenu();
      moveTo(path, folder);
    });
    menu.append(item);
  }
  if (menu.childElementCount === 0) {
    const none = document.createElement("div");
    none.className = "menu-label";
    none.textContent = "No other folder";
    menu.append(none);
  }
  menu.style.left = `${x}px`;
  menu.style.top = `${y}px`;
  document.body.append(menu);
  menu.querySelector("button")?.focus();
}

/** `canChange(path)`: true or why not; `onMoved(old, new, kind)`: refresh after a move; `rootName()`. */
export function initMove(given) {
  hooks = { ...hooks, ...given };
  tree.addEventListener("dragstart", (e) => {
    const row = rowOf(e.target);
    if (!row) return;
    dragged = row.dataset.path;
    e.dataTransfer.setData(TYPE, dragged);
    e.dataTransfer.effectAllowed = "move";
  });
  tree.addEventListener("dragend", () => {
    dragged = null;
    mark(null);
  });
  // The whole pane takes the drop: a row (its folder) or the empty part below the tree (the top).
  pane.addEventListener("dragover", (e) => {
    if (!dragged || !Array.from(e.dataTransfer.types).includes(TYPE)) return;
    const folder = dropFolder(e.target);
    const ok = folder !== parentOf(dragged) && !intoItself(dragged, folder);
    e.preventDefault();
    e.dataTransfer.dropEffect = ok ? "move" : "none";
    mark(ok ? tree.querySelector(`li.dir[data-path="${CSS.escape(folder)}"]`) : null);
  });
  pane.addEventListener("dragleave", (e) => {
    if (!pane.contains(e.relatedTarget)) mark(null);
  });
  pane.addEventListener("drop", (e) => {
    if (!dragged || !Array.from(e.dataTransfer.types).includes(TYPE)) return;
    e.preventDefault();
    e.stopPropagation();
    const path = dragged;
    const folder = dropFolder(e.target);
    dragged = null;
    mark(null);
    moveTo(path, folder);
  });
  document.addEventListener("click", (e) => {
    if (menu && !menu.contains(e.target)) closeMenu();
  });
  document.addEventListener("keydown", (e) => {
    if (menu && e.key === "Escape") closeMenu();
  });
  window.addEventListener("blur", closeMenu);
}
