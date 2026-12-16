// R14.9 The "Files it reads" section of the Data tab: the files the document imports, embeds and reads data from
// (what mdq really read while compiling it), each shown or edited with one click. Text only: paths are never
// parsed as HTML.
import { el, section } from "./data.js";

const KINDS = [ // the first match names the kind
  [/\.(md|mdq|markdown)$/i, "document"],
  [/\.meta\.ya?ml$/i, "metadata"], // a document's metadata beside it
  [/(^|\/)\.mdq\.ya?ml$/i, "settings"], // a folder's MDQ settings
  [/\.(ya?ml|json|csv|tsv|toml)$/i, "data"],
  [/\.(svg|png|jpe?g|gif|webp|avif)$/i, "picture"],
];

function kindOf(path) {
  const found = KINDS.find(([pattern]) => pattern.test(path));
  return found ? found[1] : "file";
}

const ORDER = ["document", "data", "picture", "file", "metadata", "settings"];

/** The section for a render answer, or null when the document reads no other file.
 *  `onShow(path)`: show the file (its source, or the editor while editing); `onEdit(path)`: edit it;
 *  `canEdit(path)`: whether it can be edited here. */
export function usesSection(result, { onShow, onEdit, canEdit }) {
  const uses = result.uses || [];
  if (!uses.length) return null;
  // named from the document's folder (in a package: from the package), the whole path in the tooltip
  const doc = result.path || "";
  const base = doc.includes("/") ? doc.slice(0, doc.lastIndexOf("/") + 1) : "";
  const ul = el("ul", "mdqr-uses");
  ul.setAttribute("aria-label", "Files this document reads");
  const sorted = uses.map((path) => [path, kindOf(path)]) // documents first, settings last; else as mdq read them
    .sort((a, b) => ORDER.indexOf(a[1]) - ORDER.indexOf(b[1]));
  for (const [path, kind] of sorted) {
    const li = el("li", `use-${kind}`);
    const name = el("button", "use", base && path.startsWith(base) ? path.slice(base.length) : path);
    name.type = "button";
    name.title = `Show ${path}`;
    name.addEventListener("click", () => onShow(path));
    li.append(name, el("span", "kind", kind));
    if (canEdit(path)) {
      const edit = el("button", "use-edit", "Edit");
      edit.type = "button";
      edit.title = `Edit ${path}`;
      edit.setAttribute("aria-label", `Edit ${path}`);
      edit.addEventListener("click", () => onEdit(path));
      li.append(edit);
    }
    ul.append(li);
  }
  return section("Files it reads", ul);
}
