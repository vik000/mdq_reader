// The Package section of the data panel (R6.3): for a document inside a `.mdq` package, its manifest (R6.6: its
// files are in the files list on the left).
// Text only: names and values from the package are never parsed as HTML.
import { el, section } from "./data.js";

const extras = []; // functions (pkg, parts) => void adding controls (R6.4: unlock and lock)

/** Register a function that adds controls to the Package section. */
export function addPackageControls(fn) {
  extras.push(fn);
}

/** A member's size, whole units only (sizes are integers from the server; no decimals are made here). */
export function size(bytes) {
  if (bytes < 10 * 1024) return `${bytes} B`;
  if (bytes < 10 * 1024 * 1024) return `${Math.round(bytes / 1024)} KB`;
  return `${Math.round(bytes / 1024 / 1024)} MB`;
}

function text(value) {
  if (value === null || value === undefined) return "";
  if (Array.isArray(value)) return value.map(text).join(", ");
  if (typeof value === "object") return Object.entries(value).map(([k, v]) => `${k}: ${text(v)}`).join("; ");
  return String(value);
}

function manifestTable(pkg) {
  const table = el("table", "mdqr-rows mdqr-manifest");
  table.setAttribute("aria-label", "Manifest");
  const body = el("tbody");
  const rows = [
    ["format", pkg.manifest.format],
    ["version", pkg.manifest.version],
    ["entrypoint", pkg.manifest.entrypoint],
    ["features", pkg.manifest.features],
    ["encrypted", pkg.encrypted ? "yes (age)" : "no"],
  ];
  const req = pkg.requests || {};
  if (req.requirements && req.requirements.network) rows.push(["network", `${req.requirements.network} (a request)`]);
  if (req.requirements && req.requirements.hosts) rows.push(["hosts", req.requirements.hosts]);
  for (const [name, value] of rows) {
    const tr = el("tr");
    const th = el("th", "", name);
    th.scope = "row";
    const td = el("td", "", text(value));
    td.title = td.textContent;
    tr.append(th, td);
    body.append(tr);
  }
  table.append(body);
  return table;
}

/** The Package section for a render answer, or null when the document is not in a package. */
export function packageSection(result) {
  const pkg = result.package;
  if (!pkg) return null;
  const parts = [el("p", "mdqr-package-path", pkg.path)];
  if (pkg.state === "open") {
    parts.push(manifestTable(pkg));
    // R6.6: the files themselves are in the files list on the left (the package expands like a folder)
    parts.push(el("p", "note", `${pkg.files.length} file${pkg.files.length === 1 ? "" : "s"}: see the files list.`));
  } else if (pkg.state === "broken") {
    parts.push(el("p", "note", "The package cannot be opened: see the problems. Nothing in it was read."));
  }
  for (const add of extras) add(pkg, parts);
  return section("Package", ...parts);
}
