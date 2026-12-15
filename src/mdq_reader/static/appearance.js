// R10.2: the Appearance choice in Settings (Light, Dark or System). A change applies at once and is saved; other
// windows (each has its own page) pick it up when they are focused. In the desktop app, the app's own parts
// (title bars, menus, the start window) follow too (R10.4).
import { appearance, saveAppearance } from "./api.js";
import { askDesktop } from "./desktop.js";
import { addSettingsSection } from "./settings.js";

const form = document.getElementById("mdqr-appearance");
const note = document.getElementById("mdqr-appearance-note");
const root = document.documentElement;

function show(theme) {
  root.dataset.themeChoice = theme; // theme.js turns it into light or dark
  for (const radio of form.elements.namedItem("theme")) radio.checked = radio.value === theme;
}

async function refresh() {
  try {
    show((await appearance()).theme);
  } catch {
    // keep what the page has; the Settings view shows problems when opened
  }
}

form.addEventListener("change", async (e) => {
  if (e.target.name !== "theme") return;
  const theme = e.target.value;
  show(theme);
  try {
    const answer = await saveAppearance(theme);
    note.textContent = answer.stored ? "" : "Kept for this session only (no settings folder).";
    if (answer.desktop) askDesktop("appearance"); // R10.4: title bars, menus and the start window follow
  } catch (err) {
    note.textContent = `Cannot save the appearance: ${err.message}`;
  }
});
form.addEventListener("submit", (e) => e.preventDefault());

addSettingsSection(refresh);
window.addEventListener("focus", refresh); // another window may have changed it
show(root.dataset.themeChoice || "system");
