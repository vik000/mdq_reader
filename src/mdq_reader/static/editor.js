// R13.1 Edit mode: the document's source in an editor, beside the preview. The editor itself is CodeMirror 6,
// bundled into vendor/codemirror/editor.js (scripts/build_editor.py) and loaded the first time it is needed.
import { source } from "./api.js";

let bundle = null;
function loadBundle() {
  bundle ??= import("./vendor/codemirror/editor.js");
  return bundle;
}

/** How the text separates lines: "\n", "\r\n", or null when it mixes them (or uses a lone "\r"). The editor
 *  joins lines with one separator, so a file that mixes them could not be saved byte for byte. */
export function lineEndings(text) {
  const crlf = (text.match(/\r\n/g) || []).length;
  const cr = (text.match(/\r/g) || []).length;
  const lf = (text.match(/\n/g) || []).length;
  if (cr === 0) return "\n";
  if (crlf === cr && crlf === lf) return "\r\n";
  return null;
}

/**
 * The editor in `section`: `{bar: {path, note}, host}` elements. `onChange()` runs after each edit.
 * One file at a time; `open(path)` replaces it.
 */
export function initEditor({ path: pathEl, note: noteEl, host }, { onChange = () => {}, onSave = () => {} } = {}) {
  // The editor lives in a shadow root with its own stylesheet (editor.css): CodeMirror then puts its styles in a
  // constructable stylesheet there instead of a <style> element, which the page's CSP refuses.
  const shadow = host.attachShadow({ mode: "open" });
  const link = document.createElement("link");
  link.rel = "stylesheet";
  link.href = "/static/editor.css";
  const frame = document.createElement("div");
  frame.id = "frame";
  shadow.append(link, frame);
  let handle = null;
  let file = null; // {path, sha256, text, separator, editable}
  let request = 0;

  function dirty() {
    return Boolean(handle && file && file.editable && handle.text() !== file.text);
  }

  async function open(path) {
    const mine = ++request;
    noteEl.textContent = "Loading…";
    pathEl.textContent = path;
    const [answer, cm] = await Promise.all([source(path), loadBundle()]);
    if (mine !== request) return null;
    handle?.destroy();
    handle = null;
    frame.replaceChildren();
    if (answer.text === null) {
      file = null;
      const d = answer.diagnostics[0] || { message: "cannot open this file" };
      noteEl.textContent = `Cannot edit it: ${d.message}`;
      return null;
    }
    const separator = lineEndings(answer.text);
    let reason = answer.editable ? null : answer.read_only_reason;
    if (!reason && separator === null) reason = "the file mixes line endings: saving would change them";
    file = { path: answer.path, sha256: answer.sha256, text: answer.text, separator: separator || "\n",
      editable: reason === null };
    pathEl.textContent = answer.path;
    // R14.4: saving an encrypted package re-encrypts it; with an identity, to that identity only
    noteEl.textContent = reason ? `Read-only: ${reason}` : (answer.save_warning || "");
    frame.classList.toggle("readonly", reason !== null);
    handle = cm.createEditor(frame, {
      root: shadow, text: answer.text, lineSeparator: file.separator, readOnly: reason !== null, label: `Source of ${answer.path}`,
      onChange: () => onChange(), onSave: () => onSave(),
    });
    return file;
  }

  return {
    open,
    /** The file shown ({path, sha256, text, separator, editable}) or null. */
    file: () => file,
    /** The text in the editor now (lines joined as in the file). */
    text: () => (handle ? handle.text() : null),
    dirty,
    /** R13.3: replace the text in the editor (a draft brought back); it is then unsaved. */
    setText: (text) => handle?.setText(text),
    /** R13.3: `text` was saved and the file's hash is now `sha256`: it is the new unchanged state. */
    saved(text, sha256) {
      if (file) file = { ...file, text, sha256 };
    },
    /** R13.4: the file on disk is now `sha256` (changed by another program) and the user keeps their edits: the
     *  next save goes over it (the version store keeps theirs first). */
    rebase(sha256) {
      if (file) file = { ...file, sha256 };
    },
    /** R15.2: lines of the text (1-based) and block edits, one undo step each (false: read-only or no file). */
    lineCount: () => (handle ? handle.lineCount() : 0),
    line: (n) => (handle ? handle.line(n) : ""),
    replaceLines: (from, to, lines, options = {}) => Boolean(handle && file?.editable
      && handle.replaceLines(from, to, lines, options)),
    /** R15.3: may the text be changed (a file is open and can be saved)? */
    editable: () => Boolean(handle && file?.editable),
    undo: () => Boolean(handle?.undo()),
    redo: () => Boolean(handle?.redo()),
    focus: () => handle?.focus(),
    goTo: (line, column) => handle?.goTo(line, column),
    setProblems: (problems) => handle?.setProblems(problems),
    close() {
      request++;
      handle?.destroy();
      handle = null;
      file = null;
      frame.replaceChildren();
    },
  };
}
