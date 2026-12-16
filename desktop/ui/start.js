// The start window (R7.3). This is the ONLY page allowed to call the app's commands (capabilities/start.json);
// the document windows show the reader's own page, which never calls the app.
const invoke = window.__TAURI__.core.invoke;
document.getElementById("open-file").addEventListener("click", () => invoke("open_file"));
document.getElementById("open-folder").addEventListener("click", () => invoke("open_folder"));
document.getElementById("new-project").addEventListener("click", () => invoke("start_new_project")); // R12.9
document.getElementById("new-document").addEventListener("click", () => invoke("start_new_document")); // R13.6

// R8.2: the recent files list. A path that no longer exists is greyed, with Remove. Built with DOM calls only
// (textContent only, never parsed as HTML): file names are not trusted.
const KIND = { file: "Document", folder: "Folder", package: "Package" };

function row(entry) {
  const li = document.createElement("li");
  li.className = entry.missing ? "missing" : "";
  const open = document.createElement("button");
  open.type = "button";
  open.className = "entry";
  open.disabled = entry.missing;
  open.title = entry.missing ? `${entry.path} (not found)` : entry.path;
  const name = document.createElement("span");
  name.className = "name";
  name.textContent = entry.name;
  const where = document.createElement("span");
  where.className = "where";
  where.textContent = `${KIND[entry.kind] || ""} · ${entry.folder}${entry.missing ? " · not found" : ""}`;
  open.append(name, where);
  open.addEventListener("click", () => invoke("open_recent", { path: entry.path }));
  li.append(open);
  if (entry.missing) {
    const remove = document.createElement("button");
    remove.type = "button";
    remove.className = "remove";
    remove.textContent = "Remove";
    remove.addEventListener("click", async () => {
      await invoke("forget_recent", { path: entry.path });
      showRecent();
    });
    li.append(remove);
  }
  return li;
}

async function showRecent() {
  const entries = await invoke("recent_list");
  const list = document.getElementById("recent-list");
  list.replaceChildren(...entries.map(row));
  document.getElementById("recent").hidden = entries.length === 0;
}

showRecent();

// R10.4: the Appearance chosen in the reader's Settings. The app tells this page when it changes.
async function showAppearance() {
  const theme = await invoke("appearance");
  if (theme === "light" || theme === "dark") document.documentElement.dataset.theme = theme;
  else delete document.documentElement.dataset.theme; // System: the computer's (color-scheme: light dark)
}
window.addEventListener("mdqr-appearance", showAppearance);
showAppearance();
