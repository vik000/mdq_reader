// The Sources section of the data panel (R5): the document's network-sourced values, where they come from and
// what the project's snapshot holds. Text only: nothing here is parsed as HTML, and values stay the exact text the
// server sent. Opening a document never fetches: values come from the snapshot until the user refreshes.
import { el, section } from "./data.js";

const controls = []; // functions (result, box) => void adding the permission and refresh controls (R5.3, R5.4)

/** Register a function that adds controls to the Sources section. */
export function addSourceControls(fn) {
  controls.push(fn);
}

function statusText(s) {
  if (s.status === "recorded") {
    return `${s.value}${s.unit ? ` ${s.unit}` : ""} · retrieved ${s.retrieved_at}`
      + (s.fetched_here ? " · fetched here" : " · came with the project");
  }
  if (s.status === "changed") return "declaration changed since it was recorded: refresh to record it again";
  return "not fetched yet";
}

function sourceRow(s) {
  const tr = el("tr", `source-${s.status}`);
  const name = el("th", "", s.name);
  name.scope = "row";
  name.title = s.name;
  const td = el("td");
  const value = el("div", "value", statusText(s));
  const from = el("div", "origin", s.host ? `from ${s.host}` : `from ${s.kind} (not supported by this reader)`);
  if (s.url) from.title = s.url;
  td.append(value, from);
  td.title = [s.type, s.named ? `source ${s.named}` : "", s.url || ""].filter(Boolean).join(" · ");
  tr.append(name, td);
  return tr;
}

/** The Sources section for a render answer, or null when the document declares no network source. */
export function sourcesSection(result) {
  const info = result.sources;
  if (!info || !info.declared.length) return null;
  const table = el("table", "mdqr-rows mdqr-sources");
  table.setAttribute("aria-label", "Sources");
  const body = el("tbody");
  for (const s of info.declared) body.append(sourceRow(s));
  table.append(body);
  const parts = [table];
  const snap = info.snapshot;
  parts.push(el("p", "note mdqr-snapshot", snap && snap.exists
    ? `Recorded in ${snap.path}${snap.refreshed_at ? `, refreshed ${snap.refreshed_at}` : ""}. Opening the document `
      + "replays it offline."
    : "Nothing recorded yet. Opening a document never uses the network."));
  if (info.unused.length) {
    parts.push(el("p", "note", `The snapshot also holds ${info.unused.join(", ")}, which the document no longer `
      + "declares (ignored)."));
  }
  const box = el("div", "mdqr-source-controls");
  for (const add of controls) add(result, box);
  if (box.childNodes.length) parts.push(box);
  return section("Sources", ...parts);
}
