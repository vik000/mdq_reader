// The audit log in the Settings view (R5.5): every policy change and every use of the network, newest first.
// Text only: nothing here is parsed as HTML.
import { auditLog } from "./api.js";
import { el } from "./data.js";
import { addSettingsSection } from "./settings.js";

function details(r) {
  switch (r.event) {
    case "settings":
      return `network ${r.network}; trusted hosts: ${(r.trusted_hosts || []).join(", ") || "none"}; `
        + `limits ${r.timeout} s, ${r.max_bytes} bytes`;
    case "approve":
      return `approved for ${(r.hosts || []).join(", ")}`;
    case "withdraw":
      return "approval withdrawn";
    case "refused":
      return `refresh refused (${r.state}); nothing fetched`;
    case "refresh": {
      const values = (r.values || []).map((v) => `${v.name} from ${v.host || "?"}: ${v.ok ? "ok" : v.code}`);
      return `${r.recorded ? `recorded in ${r.snapshot}` : "nothing recorded"}; ${values.join("; ")}`;
    }
    case "test": // R18.4: a value fetched to show it, never recorded
      return `test of ${r.name} from ${r.host || "?"}: ${r.ok ? "ok" : r.code}; nothing recorded`;
    case "test-refused":
      return `test of ${r.name} refused (${r.state || "nothing to fetch"}); nothing fetched`;
    default:
      return "";
  }
}

addSettingsSection(async () => {
  const box = document.getElementById("mdqr-audit");
  const title = el("h3", "", "Audit log");
  let answer;
  try {
    answer = await auditLog(200);
  } catch (err) {
    box.replaceChildren(title, el("p", "note bad", `Cannot read the audit log: ${err.message}`));
    return;
  }
  if (!answer.records.length) {
    box.replaceChildren(title, el("p", "note", "Nothing yet: settings, approvals and every use of the network are "
      + "recorded here."));
    return;
  }
  const table = el("table", "mdqr-audit-log");
  const body = el("tbody");
  for (const r of answer.records) {
    const tr = el("tr", `event-${r.event}`);
    tr.append(el("td", "", r.at), el("td", "", r.event), el("td", "", r.document || ""), el("td", "", details(r)));
    body.append(tr);
  }
  table.append(body);
  box.replaceChildren(title, table);
});
