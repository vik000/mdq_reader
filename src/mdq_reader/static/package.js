// The Package section of the data panel (R6.3): for a document inside a `.mdq` package, its manifest and members.
// Text only: names and values from the package are never parsed as HTML.
import { el, section } from "./data.js";
import { newFileItem, updateMembers } from "./members.js";

let actions = { onOpenDocument: () => {}, onOpenSource: () => {}, onConverted: () => {} };
const extras = []; // functions (pkg, parts) => void adding controls (R6.4: unlock and lock)

/** `onOpenDocument(path)` opens a member document, `onOpenSource(path)` shows a text member, `onConverted(path)`:
 *  a plain page became a package (R6.10; `path` is the new file in it). */
export function initPackage(callbacks) {
  actions = { ...actions, ...callbacks };
}

/** Register a function that adds controls to the Package section. */
export function addPackageControls(fn) {
  extras.push(fn);
}

/** A member's size, whole units only (sizes are integers from the server; no decimals are made here). */
function size(bytes) {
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

function memberList(pkg) {
  const ul = el("ul", "mdqr-members");
  ul.setAttribute("aria-label", "Files in the package");
  for (const f of pkg.files) {
    const li = el("li", `member-${f.kind}`);
    const path = `${pkg.path}/${f.name}`;
    let name;
    if (f.kind === "document" || f.kind === "text") {
      name = el("button", "member", f.name);
      name.type = "button";
      name.title = f.kind === "document" ? `Open ${f.name}` : `Show ${f.name}`;
      name.addEventListener("click", () => (f.kind === "document" ? actions.onOpenDocument(path)
        : actions.onOpenSource(path)));
      if (f.name === pkg.member) name.setAttribute("aria-current", "page");
    } else {
      name = el("span", "member", f.name);
    }
    if (f.name === pkg.manifest.entrypoint) li.classList.add("entrypoint");
    li.append(name, " ", el("span", "size", size(f.size)));
    ul.append(li);
  }
  return ul;
}

/** R6.10 (Victor, 2026-12-18): a plain `.mdq` page has a Package section too, with only "New file…": adding a
 *  file makes the page a package (the server adds the manifest and keeps the page as its first page). */
function plainPageSection(path) {
  const add = el("ul", "mdqr-add-member");
  add.append(newFileItem(path, (answer) => { if (answer.converted) actions.onConverted(answer.path); }));
  return section("Package",
    el("p", "note", "A single page. Add a file and it becomes a package: this page, a manifest and your file, "
      + "in the same file."), add);
}

/** The Package section for a render answer, or null when the document is not in a package. */
export function packageSection(result) {
  const pkg = result.package;
  if (!pkg) {
    const path = result.path || "";
    // R6.10: also while the page waits for values or has a problem (Victor's Mac run: it had none then)
    const plain = path.toLowerCase().endsWith(".mdq") && !result.version;
    return plain ? plainPageSection(path) : null;
  }
  const parts = [el("p", "mdqr-package-path", pkg.path)];
  if (pkg.state === "open") {
    parts.push(manifestTable(pkg));
    parts.push(el("h3", "", `Files (${pkg.files.length})`));
    parts.push(memberList(pkg));
    // R6.9 (Victor, 2026-12-18): create a file in the package from here; the Explorer's list follows
    if (!pkg.encrypted || pkg.key) {
      const add = el("ul", "mdqr-add-member");
      add.append(newFileItem(pkg.path, (answer) => updateMembers(answer.package)));
      parts.push(add);
    }
  } else if (pkg.state === "broken") {
    parts.push(el("p", "note", "The package cannot be opened: see the problems. Nothing in it was read."));
  }
  for (const add of extras) add(pkg, parts);
  return section("Package", ...parts);
}
