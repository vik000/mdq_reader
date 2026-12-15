// R9.3 Projects view: the user's project folders (a project = a folder of documents at any depth, like an Obsidian
// vault), the shown one first. In the desktop app, clicking one shows it (its window if it is open, else a new
// window) and "Open folder…" picks another.
//
// The page has no native API (R7). It asks the app by navigating to `/_desktop/...` on its own server: the app
// takes these navigations before they load and the page stays where it is. The server says whether the page runs
// in the app (`can_switch`); in a plain browser the list is shown for information only.
import { projects } from "./api.js";
import { onViewShown } from "./activity.js";

const list = document.getElementById("mdqr-projects");
const note = document.getElementById("mdqr-projects-note");

function askDesktop(request, params = {}) {
  const query = new URLSearchParams(params).toString();
  window.location.assign(`/_desktop/${request}${query ? `?${query}` : ""}`);
}

function row(project, canSwitch) {
  const li = document.createElement("li");
  li.className = [project.current ? "current" : "", project.missing ? "missing" : ""].join(" ").trim();
  const button = document.createElement("button");
  button.type = "button";
  button.className = "project";
  button.title = project.missing ? `${project.path} (not found)` : project.path;
  button.disabled = project.missing || !canSwitch || project.current;
  if (project.current) button.setAttribute("aria-current", "true");
  const name = document.createElement("span");
  name.className = "name";
  name.textContent = project.name;
  const where = document.createElement("span");
  where.className = "where";
  where.textContent = project.current ? "this window" : project.missing ? `${project.where} · not found` : project.where;
  button.append(name, where);
  button.addEventListener("click", () => askDesktop("open-project", { path: project.path }));
  li.append(button);
  return li;
}

async function refresh() {
  try {
    const result = await projects();
    list.replaceChildren(...result.projects.map((p) => row(p, result.can_switch)));
    note.replaceChildren();
    if (result.can_switch) {
      const open = document.createElement("button");
      open.type = "button";
      open.id = "mdqr-open-folder";
      open.textContent = "Open folder…";
      open.addEventListener("click", () => askDesktop("open-folder"));
      note.append(open);
    } else {
      note.textContent = "Switching projects works in the desktop app. Here, start the reader on another folder.";
    }
  } catch (err) {
    note.textContent = `Could not list the projects: ${err.message}`;
  }
}

onViewShown("projects", refresh);
