// The Settings view (R5.1): the user's network policy. Text only: nothing here is parsed as HTML.
import { saveSettings, settings } from "./api.js";

const form = document.getElementById("mdqr-settings-form");
const note = document.getElementById("mdqr-settings-note");
const hostsField = document.getElementById("mdqr-trusted-hosts");

let afterSave = () => {};
const extras = []; // functions that fill the other sections of the view (approvals R5.3, audit log R5.5)

/** Register a function `(answer) => void` called each time the view is shown. */
export function addSettingsSection(fill) {
  extras.push(fill);
}

/** `fn()` runs after settings are saved (the open document is rendered again: its permission may change). */
export function onSettingsSaved(fn) {
  afterSave = fn;
}

function say(text, bad = false) {
  note.textContent = text;
  note.classList.toggle("bad", bad);
}

function fill(answer) {
  for (const radio of form.elements.namedItem("network")) radio.checked = radio.value === answer.network;
  hostsField.value = answer.trusted_hosts.join("\n");
  form.elements.namedItem("timeout").value = String(answer.timeout);
  form.elements.namedItem("max_bytes").value = String(answer.max_bytes);
  const parts = [];
  if (!answer.stored) parts.push("Settings are kept for this session only (no settings folder).");
  if (answer.limits && (answer.limits.timeout !== answer.timeout || answer.limits.max_bytes !== answer.max_bytes)) {
    parts.push(`mdq caps the limits at ${answer.limits.timeout} s and ${answer.limits.max_bytes} bytes.`);
  }
  const problem = answer.diagnostics[0];
  if (problem) parts.unshift(problem.message + (problem.hint ? ` ${problem.hint}` : ""));
  say(parts.join(" "), Boolean(problem));
}

/** Load the settings into the view. */
/** The form cannot be changed while the saved settings load: they would overwrite what was just chosen (and
 *  a quick Save would then send the old values). */
function setBusy(busy) {
  for (const element of form.elements) element.disabled = busy;
  form.setAttribute("aria-busy", String(busy));
}

export async function showSettings() {
  say("Loading…");
  setBusy(true);
  try {
    const answer = await settings();
    fill(answer);
    for (const f of extras) await f(answer);
  } catch (err) {
    say(`Cannot load the settings: ${err.message}`, true);
  } finally {
    setBusy(false);
  }
}

function whole(name) {
  const text = form.elements.namedItem(name).value.trim();
  return /^[0-9]{1,10}$/.test(text) ? parseInt(text, 10) : null;
}

form.addEventListener("submit", async (e) => {
  e.preventDefault();
  const network = [...form.elements.namedItem("network")].find((r) => r.checked)?.value || "off";
  const timeout = whole("timeout");
  const maxBytes = whole("max_bytes");
  if (timeout === null || maxBytes === null || timeout < 1 || maxBytes < 1) {
    say("The limits must be whole numbers above zero. Nothing was saved.", true);
    return;
  }
  const hosts = hostsField.value.split(/\s+/).filter(Boolean);
  try {
    const answer = await saveSettings({ network, trusted_hosts: hosts, timeout, max_bytes: maxBytes });
    fill(answer);
    if (answer.saved) {
      say(`Saved. ${note.textContent}`.trim());
      afterSave();
    }
  } catch (err) {
    say(`Not saved: ${err.message}`, true);
  }
});

