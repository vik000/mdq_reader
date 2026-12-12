// Rich content that needs the browser (R3): maths (KaTeX) and diagrams (Mermaid), both bundled in /static/vendor/,
// so nothing is fetched from the network. The server sends their source as text only; this module typesets it.
// Features add their renderers below (R3.5 maths, R3.6 Mermaid).

/** Typeset the rich content inside `root` (the document element), after its HTML was inserted. */
export function enhance(root) {
  void root;
}
