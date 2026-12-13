// Per-document permission (R5.3): the Sources section says what the document asks for and lets the user approve or
// withdraw it; the Settings view lists every approval. Text only: nothing here is parsed as HTML.
import { refresh, revoke, setPermission } from "./api.js";
import { el } from "./data.js";
import { addSettingsSection, showSettings } from "./settings.js";
import { addSourceControls } from "./sources.js";

let changed = () => {}; // re-render the open document after a change
let openSettings = () => {};
let lastRefresh = null; // {path, text, bad}: the outcome of the last Refresh, shown after the document re-renders

/** `onChanged()`: the open document must be rendered again; `onOpenSettings()`: show the Settings view. */
export function initPermission({ onChanged, onOpenSettings }) {
  changed = onChanged;
  openSettings = onOpenSettings;
}

function button(text, title, onClick) {
  const b = el("button", "", text);
  b.type = "button";
  if (title) b.title = title;
  b.addEventListener("click", onClick);
  return b;
}

async function permit(path, allow, note) {
  note.textContent = allow ? "Approving…" : "Withdrawing…";
  try {
    await setPermission(path, allow);
    await changed();
  } catch (err) {
    note.textContent = `Not changed: ${err.message}`;
  }
}

async function doRefresh(path, note, buttons) {
  note.textContent = "Fetching…";
  for (const b of buttons) b.disabled = true;
  try {
    const r = await refresh(path);
    if (r.refreshed) {
      lastRefresh = { path, text: `Fetched ${r.fetched.length} value${r.fetched.length === 1 ? "" : "s"} and `
        + `recorded them in ${r.snapshot}.`, bad: false };
    } else {
      const failed = r.fetched.filter((f) => !f.ok).map((f) => `${f.name} (${f.code})`);
      const first = r.diagnostics[0];
      lastRefresh = { path, bad: true, text: (failed.length ? `Not recorded: ${failed.join(", ")} failed. `
        : "") + (first ? first.message : "Nothing was fetched.") + " The snapshot was left as it was." };
    }
    await changed();
  } catch (err) {
    lastRefresh = { path, text: `Refresh failed: ${err.message}`, bad: true };
    await changed();
  }
}

function requestText(p) {
  const r = p.requested;
  if (!r || !r.files.length) return "The document's files make no network request of their own (requirements: none written).";
  const parts = r.files.map((f) => {
    const hosts = f.hosts ? `, hosts ${f.hosts.join(", ") || "(none)"}` : "";
    const sec = f.security_network === "none" ? ", security.network: none" : "";
    return `${f.file}: network ${f.network}${hosts}${sec}`;
  });
  return `Requested in ${parts.join("; ")}.`;
}

addSourceControls((result, box) => {
  const p = result.permission;
  if (!p) return;
  const wrap = el("div", `mdqr-permission state-${p.state}`);
  wrap.dataset.state = p.state;
  wrap.append(el("p", "message", p.message));
  const details = el("p", "note request", requestText(p));
  if (p.trusted.length) details.append(` Trusted for every document: ${p.trusted.join(", ")}.`);
  if (p.grant) details.append(` You approved it ${p.grant.granted_at} for ${p.grant.hosts.join(", ") || "no host"}.`);
  wrap.append(details);
  const note = el("p", "note refresh-note");
  if (lastRefresh && lastRefresh.path === result.path) {
    note.textContent = lastRefresh.text;
    note.classList.toggle("bad", lastRefresh.bad);
  }
  const actions = el("div", "actions");
  if (p.state === "approved") {
    const b = button("Refresh", "Fetch these values now and record them in the project's snapshot", () => doRefresh(
      result.path, note, actions.querySelectorAll("button")));
    b.classList.add("mdqr-refresh");
    actions.append(b);
  }
  if (p.state === "needs_approval") {
    actions.append(button("Allow for this document", `Approve fetching from ${p.hosts.join(", ")} for this document`,
      () => permit(result.path, true, note)));
  }
  if (p.state === "network_off") {
    actions.append(button("Open settings", "The network is off: turn it on in Settings", () => openSettings()));
  }
  if (p.grant) {
    actions.append(button("Withdraw approval", "Withdraw your approval of this document",
      () => permit(result.path, false, note)));
  }
  wrap.append(actions, note);
  box.append(wrap);
});

addSettingsSection((answer) => {
  const box = document.getElementById("mdqr-grants");
  const title = el("h3", "", "Approved documents");
  if (!answer.grants.length) {
    box.replaceChildren(title, el("p", "note", "None. A document is approved from its Sources section."));
    return;
  }
  const table = el("table");
  const body = el("tbody");
  for (const g of answer.grants) {
    const tr = el("tr");
    const doc = el("td", "", g.document);
    doc.title = g.key;
    const withdraw = button("Withdraw", "Withdraw this approval", async () => {
      await revoke(g.key);
      await showSettings();
      await changed();
    });
    const act = el("td");
    act.append(withdraw);
    tr.append(doc, el("td", "", g.hosts.join(", ")), el("td", "", g.granted_at), act);
    body.append(tr);
  }
  table.append(body);
  box.replaceChildren(title, table);
});
