// Rich content that needs the browser (R3): maths (KaTeX) and diagrams (Mermaid), both bundled in /static/vendor/,
// so nothing is fetched from the network. The server sends their source as text only; this module typesets it.
//
// The source is the document's, so it is untrusted. Neither library ever runs it as code:
// - KaTeX parses TeX itself (no TeX engine, no shell); `trust: false` refuses \href, \url, \includegraphics,
//   \htmlClass and friends; `maxSize`/`maxExpand` stop macro bombs. A bad formula shows as KaTeX's error text.
// - Mermaid runs with `securityLevel: "strict"` (no click handlers, labels sanitised) and its SVG is shown as an
//   <img> (from a blob: URL): an image never runs scripts or loads anything, whatever the SVG holds. While it
//   draws, Mermaid briefly puts the SVG in the page to measure text; the page's CSP refuses the SVG's <style>
//   there (the browser logs "Applying inline style violates..."), so its CSS only ever applies inside the image.
// - The page's CSP forbids inline scripts, event handlers and eval, so even markup a library let through could
//   not run.

const MAX_TEX = 10000; // characters per formula; longer ones stay as text
const MAX_FORMULAS = 2000; // per document; beyond that, the rest stay as text

const KATEX_OPTIONS = Object.freeze({
  throwOnError: false, // a bad formula shows its error in place, in red
  errorColor: "var(--bad)", // R10.3: the theme's red (KaTeX sets it as a style property, which the CSP allows)
  trust: false,
  strict: "ignore",
  maxSize: 20, // em
  maxExpand: 500, // macro expansions per formula
  output: "htmlAndMathml", // MathML for screen readers
});

let katexLoading = null;

function loadKatex() {
  // A classic (UMD) bundle: importing it runs it, and it sets `self.katex`.
  katexLoading ??= import("./vendor/katex/katex.min.js").then(() => globalThis.katex);
  return katexLoading;
}

/** Typeset every `.mdq-math` element (TeX as text) under `root`. */
export async function typesetMaths(root) {
  const nodes = [...root.querySelectorAll(".mdq-math")].slice(0, MAX_FORMULAS);
  if (nodes.length === 0) return;
  const katex = await loadKatex();
  for (const el of nodes) {
    const tex = el.textContent;
    if (tex.length > MAX_TEX) {
      el.title = "Formula too long to typeset";
      continue;
    }
    try {
      katex.render(tex, el, { ...KATEX_OPTIONS, displayMode: el.classList.contains("mdq-math-display") });
      el.dataset.tex = tex; // keeps the source, e.g. for copying
    } catch (err) {
      el.textContent = tex; // only reached for limits (throwOnError is off): show the source
      el.title = String(err.message || err);
    }
  }
}

const MAX_DIAGRAM = 20000; // characters of Mermaid source per diagram
const MAX_DIAGRAMS = 50; // per document

const MERMAID_CONFIG = Object.freeze({
  startOnLoad: false,
  securityLevel: "strict",
  suppressErrorRendering: true, // a broken diagram keeps its source; no error picture added to the page
  htmlLabels: false, // SVG text labels: HTML labels (foreignObject) do not show inside an <img>
  flowchart: { htmlLabels: false },
  maxTextSize: MAX_DIAGRAM,
  maxEdges: 500,
  deterministicIds: true,
  theme: "neutral", // the light page's diagrams; the dark page uses Mermaid's "dark" (R10.3, `mermaidTheme`)
  fontFamily: "system-ui, -apple-system, 'Segoe UI', sans-serif",
  // keys a diagram's own `%%{init: ...}%%` directive may not change (Mermaid's defaults plus styling: no CSS
  // from the document, not even inside the image)
  secure: ["secure", "securityLevel", "startOnLoad", "maxTextSize", "suppressErrorRendering", "maxEdges",
    "htmlLabels", "flowchart", "theme", "themeCSS", "themeVariables", "fontFamily", "deterministicIds"],
});

// Mermaid puts each diagram in the page for a moment to measure its text, with the diagram's CSS in a <style>
// element. The page's CSP (no 'unsafe-inline' styles) refuses that <style>: Chromium and WebKit log it as an error
// ("Applying inline style violates..." / "Refused to apply a stylesheet..."), and WebKit fails the page's tests on it.
// Instead of weakening the CSP, while Mermaid renders, `document.createElement("style")` gives an inert element of
// our own that no browser applies or checks. Mermaid's sanitiser then drops that unknown element and leaves its CSS
// as bare text in the SVG; `sized()` puts that exact CSS back into a real SVG <style> inside the image, where it
// applies to the image only (R4.9).
const INERT_STYLE = "mdqr-inert-style";

/** Run `run()` with <style> creation made inert. Returns its result and the CSS Mermaid wrote into those
 *  elements. */
async function withInertStyles(run) {
  const create = document.createElement;
  const made = [];
  document.createElement = function createElement(name, options) {
    if (String(name).toLowerCase() !== "style") return create.call(this, name, options);
    const inert = create.call(this, INERT_STYLE, options);
    made.push(inert);
    return inert;
  };
  try {
    const result = await run();
    return { result, css: made.map((el) => el.textContent).filter((css) => css.trim() !== "") };
  } finally {
    document.createElement = create; // only Mermaid runs meanwhile: diagrams are drawn one at a time
  }
}

/** Mermaid's SVG says width="100%": as an image it would fill the column. Give it its natural size (from the
 *  viewBox), so small diagrams stay small; CSS still shrinks wide ones. Also turns the diagram's CSS back into an
 *  SVG <style> (see `withInertStyles`). DOMParser documents never run anything. */
function sized(svg, css = []) {
  const doc = new DOMParser().parseFromString(svg, "image/svg+xml");
  const root = doc.documentElement;
  const wanted = new Set(css.map((text) => text.trim()));
  for (const node of [...root.childNodes]) {
    const isText = node.nodeType === Node.TEXT_NODE;
    if (isText && wanted.has(node.data.trim())) node.remove(); // the CSS left as bare text
    else if (node.nodeType === Node.ELEMENT_NODE && node.localName === INERT_STYLE) node.remove();
  }
  for (const text of [...wanted].reverse()) {
    const style = doc.createElementNS(root.namespaceURI, "style"); // the SVG namespace
    style.textContent = text;
    root.prepend(style);
  }
  const box = (root.getAttribute("viewBox") || "").trim().split(/[\s,]+/).map(Number);
  if (root.localName === "svg" && box.length === 4 && box[2] > 0 && box[3] > 0) {
    root.setAttribute("width", String(Math.ceil(box[2])));
    root.setAttribute("height", String(Math.ceil(box[3])));
    root.style.removeProperty("max-width");
  }
  return new XMLSerializer().serializeToString(doc);
}

let mermaidLoading = null;

function loadMermaid() {
  // A classic bundle that sets `globalThis.mermaid`; as a module its top-level `var` would stay private, so it is
  // loaded with a <script> element (allowed by the CSP: same origin).
  mermaidLoading ??= new Promise((resolve, reject) => {
    const script = document.createElement("script");
    script.src = "/static/vendor/mermaid/mermaid.min.js";
    script.onload = () => resolve(globalThis.mermaid);
    script.onerror = () => reject(new Error("could not load Mermaid"));
    document.head.append(script);
  });
  return mermaidLoading;
}

/** R10.3: Mermaid's theme for the page's current colours (data-theme on <html>, set by theme.js). */
function mermaidTheme() {
  return document.documentElement.dataset.theme === "dark" ? "dark" : MERMAID_CONFIG.theme;
}

let diagramCount = 0;
let enhancing = 0; // documents being typeset right now (`enhance`)
let diagramUrls = []; // blob: URLs of the shown diagrams, released when the next document replaces them
let diagrams = []; // { img, source, theme } of the shown diagrams, redrawn when the page's theme changes (R10.3)
let mermaidQueue = Promise.resolve(); // Mermaid renders one diagram at a time

/** One diagram as an SVG image (blob: URL) in `theme`. Mermaid is set up again before each picture: the theme is
 *  the only thing that differs, and a diagram's own `%%{init}%%` cannot change it (`secure`). */
function drawOne(mermaid, source, theme, { kept = true } = {}) {
  const id = `mdqr-mermaid-${++diagramCount}`;
  const job = mermaidQueue.then(() => {
    mermaid.initialize({ ...MERMAID_CONFIG, theme });
    return withInertStyles(() => mermaid.render(id, source));
  });
  mermaidQueue = job.catch(() => {});
  return job.then(({ result: { svg }, css }) => {
    const url = URL.createObjectURL(new Blob([sized(svg, css)], { type: "image/svg+xml" }));
    if (kept) diagramUrls.push(url); // R17.1: a preview's picture is released by the preview
    return url;
  }).finally(() => {
    document.getElementById(id)?.remove(); // Mermaid's scratch element, left behind on errors
    document.getElementById("d" + id)?.remove();
  });
}

/** Draw every `pre.mdq-mermaid` (diagram source as text) under `root` as an image. A diagram that does not parse
 *  keeps its source and says why. */
export async function drawDiagrams(root) {
  for (const url of diagramUrls) URL.revokeObjectURL(url);
  diagramUrls = [];
  diagrams = [];
  const nodes = [...root.querySelectorAll("pre.mdq-mermaid")].slice(0, MAX_DIAGRAMS);
  if (nodes.length === 0) return;
  const mermaid = await loadMermaid();
  for (const pre of nodes) {
    const source = pre.textContent;
    if (source.length > MAX_DIAGRAM) {
      pre.title = "Diagram too long to draw";
      continue;
    }
    const theme = mermaidTheme();
    try {
      const img = document.createElement("img");
      img.className = "mdq-diagram";
      img.alt = "Diagram: " + source.slice(0, 200);
      img.src = await drawOne(mermaid, source, theme);
      img.dataset.theme = theme;
      const figure = document.createElement("figure");
      figure.className = "mdq-mermaid-figure";
      figure.append(img);
      pre.replaceWith(figure);
      diagrams.push({ img, source });
    } catch (err) {
      pre.classList.add("mdq-mermaid-error");
      pre.title = `Mermaid: ${String((err && err.message) || err).split("\n")[0]}`;
    }
  }
}

/** R10.3: when the page switches between light and dark, draw the shown diagrams again in Mermaid's theme for it.
 *  The page says `data-rich="pending"` meanwhile, like while it typesets a new document. */
async function redrawDiagrams() {
  const theme = mermaidTheme();
  const stale = diagrams.filter((d) => d.img.isConnected && d.img.dataset.theme !== theme);
  if (stale.length === 0) return;
  const holder = stale[0].img.closest("[data-rich]");
  if (holder) holder.dataset.rich = "pending";
  const mermaid = await loadMermaid();
  for (const d of stale) {
    try {
      const old = d.img.src;
      d.img.src = await drawOne(mermaid, d.source, theme);
      d.img.dataset.theme = theme;
      URL.revokeObjectURL(old);
      diagramUrls = diagramUrls.filter((url) => url !== old);
    } catch (err) {
      console.warn("mdq-reader: diagram not redrawn:", err); // keeps the picture it had
    }
  }
  if (holder && enhancing === 0 && mermaidTheme() === theme) holder.dataset.rich = "done";
}

document.documentElement.addEventListener("mdqr-theme", () => { redrawDiagrams(); });

/** Typeset the rich content inside `root` (the document element), after its HTML was inserted. Resolves when
 *  done; the page marks the document `data-rich="done"` then (tests wait for it). */
export async function enhance(root) {
  root.dataset.rich = "pending";
  enhancing += 1;
  const results = await Promise.allSettled([typesetMaths(root), drawDiagrams(root)]);
  enhancing -= 1;
  for (const r of results) if (r.status === "rejected") console.warn("mdq-reader: rich content:", r.reason);
  root.dataset.rich = "done";
}

// --- R17.1 previews for the side editor ------------------------------------------------------------------------

/** Typeset `tex` into `el` (display maths). Returns null, or KaTeX's message when the formula is wrong: the
 *  formula is then still shown, with its error in red, as in the document. Same options and limits as the page. */
export async function previewMaths(tex, el, { display = true } = {}) {
  el.replaceChildren();
  if (tex.length > MAX_TEX) {
    el.textContent = tex;
    return `Formula too long to typeset (more than ${MAX_TEX} characters)`;
  }
  const katex = await loadKatex();
  const options = { ...KATEX_OPTIONS, displayMode: display };
  try {
    katex.render(tex, el, { ...options, throwOnError: true });
    return null;
  } catch (err) {
    try {
      katex.render(tex, el, options); // shown with the error in place
    } catch {
      el.textContent = tex;
    }
    return String((err && err.message) || err);
  }
}

/** One diagram drawn for a preview: a blob: URL of its picture (an SVG shown as an <img>, as in the document). The
 *  caller releases it with URL.revokeObjectURL. Throws an Error with Mermaid's message when it does not parse. */
export async function previewDiagram(source) {
  if (source.length > MAX_DIAGRAM) throw new Error(`Diagram too long to draw (more than ${MAX_DIAGRAM} characters)`);
  const mermaid = await loadMermaid();
  try {
    return await drawOne(mermaid, source, mermaidTheme(), { kept: false });
  } catch (err) {
    throw new Error(String((err && err.message) || err).split("\n").filter((l) => l.trim()).slice(0, 4).join("\n"));
  }
}
