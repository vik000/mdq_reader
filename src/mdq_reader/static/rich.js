// Rich content that needs the browser (R3): maths (KaTeX) and diagrams (Mermaid), both bundled in /static/vendor/,
// so nothing is fetched from the network. The server sends their source as text only; this module typesets it.
//
// The source is the document's, so it is untrusted. Neither library ever runs it as code:
// - KaTeX parses TeX itself (no TeX engine, no shell); `trust: false` refuses \href, \url, \includegraphics,
//   \htmlClass and friends; `maxSize`/`maxExpand` stop macro bombs. A bad formula shows as KaTeX's error text.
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

/** Typeset the rich content inside `root` (the document element), after its HTML was inserted. Resolves when
 *  done; the page marks the document `data-rich="done"` then (tests wait for it). */
export async function enhance(root) {
  root.dataset.rich = "pending";
  const results = await Promise.allSettled([typesetMaths(root)]);
  for (const r of results) if (r.status === "rejected") console.warn("mdq-reader: rich content:", r.reason);
  root.dataset.rich = "done";
}
