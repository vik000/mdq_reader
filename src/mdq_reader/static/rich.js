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
  theme: "neutral",
  fontFamily: "system-ui, -apple-system, 'Segoe UI', sans-serif",
  // keys a diagram's own `%%{init: ...}%%` directive may not change (Mermaid's defaults plus styling: no CSS
  // from the document, not even inside the image)
  secure: ["secure", "securityLevel", "startOnLoad", "maxTextSize", "suppressErrorRendering", "maxEdges",
    "htmlLabels", "flowchart", "theme", "themeCSS", "themeVariables", "fontFamily", "deterministicIds"],
});

/** Mermaid's SVG says width="100%": as an image it would fill the column. Give it its natural size (from the
 *  viewBox), so small diagrams stay small; CSS still shrinks wide ones. DOMParser documents never run anything. */
function sized(svg) {
  const doc = new DOMParser().parseFromString(svg, "image/svg+xml");
  const root = doc.documentElement;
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
    script.onload = () => {
      globalThis.mermaid.initialize({ ...MERMAID_CONFIG });
      resolve(globalThis.mermaid);
    };
    script.onerror = () => reject(new Error("could not load Mermaid"));
    document.head.append(script);
  });
  return mermaidLoading;
}

let diagramCount = 0;
let diagramUrls = []; // blob: URLs of the shown diagrams, released when the next document replaces them
let mermaidQueue = Promise.resolve(); // Mermaid renders one diagram at a time

/** Draw every `pre.mdq-mermaid` (diagram source as text) under `root` as an image. A diagram that does not parse
 *  keeps its source and says why. */
export async function drawDiagrams(root) {
  for (const url of diagramUrls) URL.revokeObjectURL(url);
  diagramUrls = [];
  const nodes = [...root.querySelectorAll("pre.mdq-mermaid")].slice(0, MAX_DIAGRAMS);
  if (nodes.length === 0) return;
  const mermaid = await loadMermaid();
  for (const pre of nodes) {
    const source = pre.textContent;
    if (source.length > MAX_DIAGRAM) {
      pre.title = "Diagram too long to draw";
      continue;
    }
    const id = `mdqr-mermaid-${++diagramCount}`;
    const job = mermaidQueue.then(() => mermaid.render(id, source));
    mermaidQueue = job.catch(() => {});
    try {
      const { svg } = await job;
      const img = document.createElement("img");
      img.className = "mdq-diagram";
      img.alt = "Diagram: " + source.slice(0, 200);
      img.src = URL.createObjectURL(new Blob([sized(svg)], { type: "image/svg+xml" }));
      diagramUrls.push(img.src);
      const figure = document.createElement("figure");
      figure.className = "mdq-mermaid-figure";
      figure.append(img);
      pre.replaceWith(figure);
    } catch (err) {
      pre.classList.add("mdq-mermaid-error");
      pre.title = `Mermaid: ${String((err && err.message) || err).split("\n")[0]}`;
    } finally {
      document.getElementById(id)?.remove(); // Mermaid's scratch element, left behind on errors
      document.getElementById("d" + id)?.remove();
    }
  }
}

/** Typeset the rich content inside `root` (the document element), after its HTML was inserted. Resolves when
 *  done; the page marks the document `data-rich="done"` then (tests wait for it). */
export async function enhance(root) {
  root.dataset.rich = "pending";
  const results = await Promise.allSettled([typesetMaths(root), drawDiagrams(root)]);
  for (const r of results) if (r.status === "rejected") console.warn("mdq-reader: rich content:", r.reason);
  root.dataset.rich = "done";
}
