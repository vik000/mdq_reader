// R9.3, R11.3 Projects view: like an Open menu for projects (a project = a folder of documents at any depth, like
// an Obsidian vault). New project… and Open folder… at the top, then the recent projects, the shown one first.
// In the desktop app a click shows the project in THIS window; Cmd/Ctrl+click, a middle click, or the right-click
// menu's "Open in new window" opens a new window. A project already open in another window is brought forward.
//
// The page has no native API (R7). It asks the app by navigating to `/_desktop/...` on its own server: the app
// takes these navigations before they load and the page stays where it is (or, when this window switches project,
// the app loads the new project's page into it). The server says whether the page runs in the app
// (`can_switch`); in a plain browser the list is shown for information only.
import { projects } from "./api.js";
import { onViewShown } from "./activity.js";
import { askDesktop } from "./desktop.js";

const list = document.getElementById("mdqr-projects");
const note = document.getElementById("mdqr-projects-note");
const actions = document.getElementById("mdqr-project-actions");
let menu = null; // the open right-click menu, if any

function closeMenu() {
  menu?.remove();
  menu = null;
}

/** Ask the app to show `project` here (this window) or in a new window. */
function show(project, newWindow) {
  closeMenu();
  askDesktop("open-project", newWindow ? { path: project.path, in: "new" } : { path: project.path });
}

/** R11.3: the right-click menu of a project: open here or in a new window. */
function openMenu(project, x, y) {
  closeMenu();
  menu = document.createElement("div");
  menu.className = "mdqr-menu";
  menu.setAttribute("role", "menu");
  for (const [label, newWindow] of [["Open", false], ["Open in new window", true]]) {
    const item = document.createElement("button");
    item.type = "button";
    item.setAttribute("role", "menuitem");
    item.textContent = label;
    item.addEventListener("click", () => show(project, newWindow));
    menu.append(item);
  }
  menu.style.left = `${x}px`; // CSSOM, which the CSP allows (no inline style attribute is parsed)
  menu.style.top = `${y}px`;
  document.body.append(menu);
  menu.querySelector("button").focus();
}

document.addEventListener("click", (e) => {
  if (menu && !menu.contains(e.target)) closeMenu();
});
document.addEventListener("keydown", (e) => {
  if (menu && e.key === "Escape") closeMenu();
});
window.addEventListener("blur", closeMenu);

function row(project, canSwitch) {
  const li = document.createElement("li");
  li.className = [project.current ? "current" : "", project.missing ? "missing" : ""].join(" ").trim();
  const button = document.createElement("button");
  button.type = "button";
  button.className = "project";
  button.title = project.missing ? `${project.path} (not found)`
    : canSwitch && !project.current ? `${project.path}\nClick: open here · Cmd/Ctrl+click: new window` : project.path;
  button.disabled = project.missing || !canSwitch || project.current;
  if (project.current) button.setAttribute("aria-current", "true");
  const name = document.createElement("span");
  name.className = "name";
  name.textContent = project.name;
  const where = document.createElement("span");
  where.className = "where";
  where.textContent = project.current ? "this window" : project.missing ? `${project.where} · not found` : project.where;
  button.append(name, where);
  button.addEventListener("click", (e) => show(project, e.metaKey || e.ctrlKey || e.shiftKey));
  button.addEventListener("auxclick", (e) => {
    if (e.button === 1) show(project, true);
  });
  button.addEventListener("contextmenu", (e) => {
    if (button.disabled) return;
    e.preventDefault();
    openMenu(project, e.clientX, e.clientY);
  });
  li.append(button);
  return li;
}

async function refresh() {
  try {
    const result = await projects();
    list.replaceChildren(...result.projects.map((p) => row(p, result.can_switch)));
    actions.hidden = !result.can_switch;
    note.textContent = result.can_switch ? ""
      : "Switching projects works in the desktop app. Here, start the reader on another folder.";
  } catch (err) {
    note.textContent = `Could not list the projects: ${err.message}`;
  }
}

// --- R20.2 project switcher -----------------------------------------------------------------------------------
// The project's name heads the Files pane. A click opens a menu: the recent projects (this one marked), then
// New project… and Open folder…. A pick shows that project in this window; Cmd/Ctrl+click opens a new window.
const switcher = document.getElementById("mdqr-root");

function menuButton(label, onPick, { current = false, disabled = false, title = "" } = {}) {
  const item = document.createElement("button");
  item.type = "button";
  item.setAttribute("role", "menuitem");
  item.textContent = label;
  item.disabled = disabled;
  if (title) item.title = title;
  if (current) item.setAttribute("aria-current", "true");
  item.addEventListener("click", (e) => {
    closeMenu();
    onPick(e.metaKey || e.ctrlKey || e.shiftKey);
  });
  return item;
}

async function openSwitcher() {
  closeMenu();
  let result = { projects: [], can_switch: false };
  try {
    result = await projects();
  } catch {
    // the menu still offers what it can
  }
  menu = document.createElement("div");
  menu.className = "mdqr-menu";
  menu.setAttribute("role", "menu");
  menu.setAttribute("aria-label", "Projects");
  const label = document.createElement("div");
  label.className = "menu-label";
  label.textContent = result.can_switch ? "Projects" : "Projects (switching works in the desktop app)";
  menu.append(label);
  for (const p of result.projects) {
    menu.append(menuButton(p.current ? `${p.name} ✓` : p.name, (newWindow) => show(p, newWindow), {
      current: p.current, disabled: p.missing || !result.can_switch || p.current,
      title: p.missing ? `${p.path} (not found)` : p.path,
    }));
  }
  if (result.can_switch) {
    menu.append(document.createElement("hr"));
    menu.append(menuButton("New project…", () => askDesktop("new-project")));
    menu.append(menuButton("Open folder…", () => askDesktop("open-folder")));
  }
  const box = switcher.getBoundingClientRect();
  menu.style.left = `${box.left}px`;
  menu.style.top = `${box.bottom + 2}px`;
  document.body.append(menu);
  switcher.setAttribute("aria-expanded", "true");
  const watch = new MutationObserver(() => {
    if (!menu || !menu.isConnected) {
      switcher.setAttribute("aria-expanded", "false");
      watch.disconnect();
    }
  });
  watch.observe(document.body, { childList: true });
  (menu.querySelector("button:not([disabled])") || switcher).focus();
}

switcher.addEventListener("click", (e) => {
  e.stopPropagation(); // the document's click handler would close the menu at once
  if (menu) closeMenu();
  else openSwitcher();
});
// Arrow keys move through the open menu, as in a native menu.
document.addEventListener("keydown", (e) => {
  if (!menu || (e.key !== "ArrowDown" && e.key !== "ArrowUp")) return;
  const items = [...menu.querySelectorAll("button:not([disabled])")];
  if (!items.length) return;
  e.preventDefault();
  const at = items.indexOf(document.activeElement);
  items[(at + (e.key === "ArrowDown" ? 1 : items.length - 1)) % items.length].focus();
});

document.getElementById("mdqr-new-project").addEventListener("click", () => askDesktop("new-project"));
document.getElementById("mdqr-open-folder").addEventListener("click", () => askDesktop("open-folder"));
onViewShown("projects", refresh);
