// Per-document permission (R5.3): the Sources section says what the document asks for and lets the user approve or
// withdraw it; the Settings view lists every approval. Text only: nothing here is parsed as HTML.
import { revoke, setPermission } from "./api.js";
import { el } from "./data.js";
import { addSettingsSection, showSettings } from "./settings.js";
import { addSourceControls } from "./sources.js";

let changed = () => {}; // re-render the open document after a change
let openSettings = () => {};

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
  const note = el("p", "note");
  const actions = el("div", "actions");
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
