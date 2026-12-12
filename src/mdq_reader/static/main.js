// The page: shows one document and its problems. All backend access goes through api.js.
import { renderDocument } from "./api.js";

// Look up our own elements once, before any document HTML is inserted, so ids inside a document can never
// shadow them.
const ui = {
  path: document.getElementById("mdqr-path"),
  status: document.getElementById("mdqr-status"),
  reload: document.getElementById("mdqr-reload"),
  problems: document.getElementById("mdqr-problems"),
  problemCount: document.getElementById("mdqr-problem-count"),
  problemList: document.getElementById("mdqr-problem-list"),
  doc: document.getElementById("mdqr-document"),
};

let currentPath = null; // null = the launch document
let busy = false;

function where(d) {
  return [d.path, d.line, d.column].filter((x) => x !== null && x !== undefined).join(":");
}

function showProblems(diagnostics) {
  ui.problemList.replaceChildren(
    ...diagnostics.map((d) => {
      const li = document.createElement("li");
      const code = document.createElement("code");
      code.textContent = d.code;
      const loc = document.createElement("span");
      loc.className = "where";
      loc.textContent = where(d);
      li.append(code, " ", loc, loc.textContent ? " " : "", d.message); // text only: never parsed as HTML
      if (d.hint) {
        const hint = document.createElement("div");
        hint.className = "hint";
        hint.textContent = d.hint;
        li.append(hint);
      }
      return li;
    }),
  );
  ui.problemCount.textContent = `(${diagnostics.length})`;
  ui.problems.hidden = diagnostics.length === 0;
}

function showDocument(html) {
  if (html) {
    // `html` was sanitised by the server (nh3), and the page's CSP forbids inline scripts besides.
    ui.doc.innerHTML = html;
  } else {
    const p = document.createElement("p");
    p.className = "empty";
    p.textContent = "Nothing to show: see the problems above.";
    ui.doc.replaceChildren(p);
  }
}

async function load() {
  if (busy) return;
  busy = true;
  ui.status.textContent = "Rendering…";
  const scrollY = window.scrollY;
  try {
    const result = await renderDocument(currentPath);
    currentPath = result.path;
    ui.path.textContent = result.path;
    document.title = `${result.path} · mdq-reader`;
    showProblems(result.diagnostics);
    showDocument(result.html);
    window.scrollTo(0, scrollY); // keep the reading position across reloads
    ui.status.textContent = `Rendered ${new Date().toLocaleTimeString()}`;
  } catch (err) {
    showProblems([{ code: err.code || "MDQ_READER_ERROR", message: err.message, path: null, line: null, column: null }]);
    ui.status.textContent = "Failed";
  } finally {
    busy = false;
  }
}

ui.reload.addEventListener("click", load);
document.addEventListener("keydown", (e) => {
  const typing = e.target instanceof HTMLElement && e.target.closest("input, textarea, [contenteditable]");
  if (e.key === "r" && !e.metaKey && !e.ctrlKey && !e.altKey && !typing) {
    e.preventDefault();
    load();
  }
});

load();
