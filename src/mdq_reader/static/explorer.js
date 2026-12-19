// R9.2 Explorer helpers: file icons and which folders are folded. The tree itself is built in main.js.
//
// Icons are small inline SVGs made with DOM calls (no HTML strings, nothing loaded). Folded folders are
// remembered per project in localStorage, as a list of folder paths; every other folder is open.

// The SVG namespace, read from the page's own activity-bar icons (index.html always has them): the page keeps no
// web address in its code at all (R1.4's "nothing from the network" check), not even a namespace name.
const SVG = document.querySelector("#mdqr-activity svg").namespaceURI;

// One 24x24 outline drawing per kind (stroke only, so they take the text colour).
const PATHS = {
  dir: "M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z",
  doc: "M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8zM14 3v5h5M9 13h6M9 17h4",
  mdq: "M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8zM14 3v5h5M10 12l-2 2.5 2 2.5M14 12l2 2.5-2 2.5",
  package: "M21 8l-9-5-9 5v8l9 5 9-5zM3 8l9 5 9-5M12 13v8",
  data: "M4 5h16v14H4zM4 10h16M4 15h16M10 5v14",
  image: "M4 5h16v14H4zM4 16l5-5 4 4 2-2 5 5M15.5 9.5h.01",
  other: "M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8zM14 3v5h5",
};

/** An icon for a tree entry: `kind` from /api/tree?all=true; `.mdq` documents get their own icon. */
export function icon(kind, name = "") {
  const key = kind === "doc" && name.toLowerCase().endsWith(".mdq") ? "mdq" : kind in PATHS ? kind : "other";
  const svg = document.createElementNS(SVG, "svg");
  svg.setAttribute("viewBox", "0 0 24 24");
  svg.setAttribute("aria-hidden", "true");
  svg.setAttribute("class", `icon icon-${key}`);
  const path = document.createElementNS(SVG, "path");
  path.setAttribute("d", PATHS[key]);
  svg.append(path);
  return svg;
}

const key = (root) => `mdq-reader-folded:${root}`;

/** The folder paths the user folded in project `root` (a Set). */
export function foldedFolders(root) {
  try {
    const list = JSON.parse(localStorage.getItem(key(root)) || "[]");
    return new Set(Array.isArray(list) ? list.filter((p) => typeof p === "string") : []);
  } catch {
    return new Set();
  }
}

export function saveFolded(root, folded) {
  try {
    localStorage.setItem(key(root), JSON.stringify([...folded].slice(0, 2000)));
  } catch {
    // storage full or off: not remembered
  }
}

// R20.3: kinds of file the desktop app opens in their own app (the same list as SAFE_TO_OPEN in the shell's
// lib.rs, which decides): none of them can run anything. Other files are only listed (Reveal in Finder shows them).
export const OPENS_IN_APP = new Set([
  "pdf", "png", "jpg", "jpeg", "gif", "webp", "avif", "heic", "tif", "tiff", "bmp",
  "mp3", "m4a", "wav", "aiff", "flac", "ogg", "mp4", "mov", "m4v", "webm",
  "txt", "csv", "tsv", "rtf", "docx", "xlsx", "pptx", "odt", "ods", "odp", "pages", "numbers", "key", "epub",
]);

/** True if the desktop app opens `name` in its own app (R20.3). */
export function opensInApp(name) {
  const dot = name.lastIndexOf(".");
  return dot > 0 && OPENS_IN_APP.has(name.slice(dot + 1).toLowerCase());
}
