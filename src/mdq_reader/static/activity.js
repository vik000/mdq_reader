// R9.1 Activity bar: big icon buttons on the far left that switch what the side pane shows, like VS Code's.
// - Explorer: the project's files (and this page's outline under them).
// - Projects: the user's project folders (R9.3 fills it).
// - (R13.6's Files view, for new documents, became the Files pane's + menu in R20.4.)
// - Settings (gear, at the bottom): the Settings view (since R11.2 the only Settings button).
// Clicking the view that is already shown hides the side pane; clicking any view shows it again. The `b` key
// does the same (VS Code uses Cmd+B, which the browser keeps for itself). The choice is remembered per browser
// (localStorage). Plain web code: nothing here knows whether it runs in the desktop app.

const KEY = "mdq-reader-view";
const VIEWS = ["explorer", "projects"]; // R20.4: the Files pane's + menu replaced R13.6's Files view

const bar = document.getElementById("mdqr-activity");
const sidebar = document.getElementById("mdqr-sidebar");
const buttons = [...bar.querySelectorAll("button[data-view]")];
const listeners = new Map(); // view -> functions to call when it is shown

let current = "explorer";
let open = true;

function stored() {
  try {
    const saved = JSON.parse(localStorage.getItem(KEY) || "null");
    if (saved && VIEWS.includes(saved.view)) return { view: saved.view, open: saved.open !== false };
  } catch {
    // a damaged value: use the default
  }
  return { view: "explorer", open: true };
}

function apply() {
  sidebar.hidden = !open;
  for (const button of buttons) {
    const shown = open && button.dataset.view === current;
    button.setAttribute("aria-pressed", String(shown));
    document.getElementById(button.getAttribute("aria-controls")).hidden = button.dataset.view !== current;
  }
  try {
    localStorage.setItem(KEY, JSON.stringify({ view: current, open }));
  } catch {
    // storage full or off: the choice is just not remembered
  }
  if (open) for (const fn of listeners.get(current) || []) fn();
}

/** Show `view` in the side pane; showing the view that is already shown hides the pane. */
export function showView(view, { toggle = true } = {}) {
  if (!VIEWS.includes(view)) return;
  if (toggle && open && view === current) open = false;
  else {
    current = view;
    open = true;
  }
  apply();
}

/** Hide or show the side pane, keeping its view. */
export function toggleSidePane() {
  open = !open;
  apply();
}

/** Call `fn` each time `view` is shown (to refresh its content). */
export function onViewShown(view, fn) {
  if (!listeners.has(view)) listeners.set(view, []);
  listeners.get(view).push(fn);
  if (open && current === view) fn();
}

export function currentView() {
  return open ? current : null;
}

for (const button of buttons) button.addEventListener("click", () => showView(button.dataset.view));
// The gear (Settings) at the bottom is handled by main.js, which owns the Settings view (R11.2).

({ view: current, open } = stored());
apply();
