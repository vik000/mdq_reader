// R13.1: the source editor, bundled by scripts/build_editor.py into static/vendor/codemirror/editor.js.
// The page (static/editor.js) is the only user. It never sees CodeMirror's API: only `createEditor` below.
import { EditorState, Compartment, RangeSetBuilder } from "@codemirror/state";
import {
  EditorView, keymap, lineNumbers, highlightActiveLine, highlightActiveLineGutter, drawSelection,
  ViewPlugin, Decoration, MatchDecorator,
} from "@codemirror/view";
import { defaultKeymap, history, historyKeymap, indentWithTab, isolateHistory, undo, redo } from "@codemirror/commands";
import { markdown } from "@codemirror/lang-markdown";
import { syntaxHighlighting, bracketMatching, indentOnInput } from "@codemirror/language";
import { classHighlighter } from "@lezer/highlight";
import { search, searchKeymap, highlightSelectionMatches } from "@codemirror/search";
import { setDiagnostics, lintGutter } from "@codemirror/lint";

// MDQ's own marks, on top of Markdown: {{variables}}, ::: container fences and the front matter block.
const variables = new MatchDecorator({ regexp: /\{\{[^{}\n]*\}\}/g, decoration: Decoration.mark({ class: "cm-mdq-var" }) });
const variablePlugin = ViewPlugin.fromClass(class {
  constructor(view) { this.decorations = variables.createDeco(view); }
  update(u) { this.decorations = variables.updateDeco(u, this.decorations); }
}, { decorations: (v) => v.decorations });

const fence = Decoration.line({ class: "cm-mdq-fence" });
const front = Decoration.line({ class: "cm-mdq-front" });

function frontEnd(doc) {
  if (doc.lines < 2 || doc.line(1).text !== "---") return 0;
  for (let n = 2; n <= Math.min(doc.lines, 500); n++) {
    const t = doc.line(n).text;
    if (t === "---" || t === "...") return n;
  }
  return 0;
}
const blockPlugin = ViewPlugin.fromClass(class {
  constructor(view) { this.decorations = this.build(view); }
  update(u) { if (u.docChanged || u.viewportChanged) this.decorations = this.build(u.view); }
  build(view) {
    const end = frontEnd(view.state.doc);
    const b = new RangeSetBuilder();
    for (const { from, to } of view.visibleRanges) {
      for (let pos = from; pos <= to;) {
        const line = view.state.doc.lineAt(pos);
        if (end && line.number <= end) b.add(line.from, line.from, front);
        else if (/^\s*:::/.test(line.text)) b.add(line.from, line.from, fence);
        pos = line.to + 1;
      }
    }
    return b.finish();
  }
}, { decorations: (v) => v.decorations });

/**
 * Make an editor in `parent`.
 *   text: the file's text; lineSeparator: "\n" or "\r\n" (kept on save, so the bytes stay the same)
 *   root: the shadow root `parent` lives in (see static/editor.js)
 *   readOnly, onChange(), onSave(), label (for screen readers)
 * Returns a small handle; the page never touches CodeMirror itself.
 */
export function createEditor(parent, { root = undefined, text, lineSeparator = "\n", readOnly = false, onChange = () => {}, onSave = () => {}, label = "Source" }) {
  const editable = new Compartment();
  const view = new EditorView({
    parent,
    root, // a shadow root: CodeMirror's own styles then go into a constructable stylesheet, which the CSP allows
    state: EditorState.create({
      doc: text,
      extensions: [
        EditorState.lineSeparator.of(lineSeparator),
        lineNumbers(), highlightActiveLineGutter(), highlightActiveLine(), drawSelection(), history(),
        indentOnInput(), bracketMatching(), highlightSelectionMatches(), search({ top: true }), lintGutter(),
        markdown(), syntaxHighlighting(classHighlighter), variablePlugin, blockPlugin,
        EditorView.lineWrapping,
        EditorView.contentAttributes.of({ "aria-label": label, spellcheck: "false" }),
        keymap.of([
          { key: "Mod-s", preventDefault: true, run: () => { onSave(); return true; } },
          indentWithTab, ...defaultKeymap, ...historyKeymap, ...searchKeymap,
        ]),
        editable.of([EditorState.readOnly.of(readOnly), EditorView.editable.of(!readOnly)]),
        EditorView.updateListener.of((u) => { if (u.docChanged) onChange(); }),
      ],
    }),
  });
  return {
    text: () => view.state.sliceDoc(), // joined with lineSeparator, as loaded
    setText(next) {
      view.dispatch({ changes: { from: 0, to: view.state.doc.length, insert: next } });
    },
    setReadOnly(on) {
      view.dispatch({ effects: editable.reconfigure([EditorState.readOnly.of(on), EditorView.editable.of(!on)]) });
    },
    /** problems: [{line, column, message, severity}] (1-based lines and columns, in code points). */
    setProblems(problems) {
      const doc = view.state.doc;
      const list = [];
      for (const p of problems) {
        if (!p.line || p.line < 1 || p.line > doc.lines) continue;
        const line = doc.line(p.line);
        let from = line.from;
        if (p.column && p.column > 1) {
          const chars = Array.from(line.text).slice(0, p.column - 1).join("");
          from = Math.min(line.to, line.from + chars.length);
        }
        // underline the word the problem starts at (at least one character, at most 80)
        const word = /^\S{1,80}/.exec(view.state.sliceDoc(from, line.to));
        const to = word ? from + word[0].length : Math.min(line.to, from + 1);
        list.push({ from, to, message: p.message, severity: p.severity === "warning" ? "warning" : "error" });
      }
      view.dispatch(setDiagnostics(view.state, list));
    },
    goTo(lineNumber, column = 1) {
      const doc = view.state.doc;
      const line = doc.line(Math.max(1, Math.min(doc.lines, lineNumber)));
      const pos = Math.min(line.to, line.from + Array.from(line.text).slice(0, Math.max(0, column - 1)).join("").length);
      view.dispatch({ selection: { anchor: pos }, scrollIntoView: true });
      view.focus();
    },
    /** R15.2: the number of lines. */
    lineCount: () => view.state.doc.lines,
    /** R15.2: the text of line `n` (1-based). */
    line: (n) => view.state.doc.line(n).text,
    /**
     * R15.2: a block edit. Replace lines `from`..`to` (1-based, inclusive) with `lines` (an array of line texts,
     * joined with the file's separator). `to` = `from` - 1 inserts before line `from`; `from` = lines + 1 appends.
     * An empty `lines` removes the lines with their line break. One undo step; false if read-only or out of range.
     * R15.3: `typing` (text typed in a block) joins nearby changes into one undo step, as typing in the editor does.
     */
    replaceLines(from, to, lines, { typing = false } = {}) {
      const state = view.state;
      const doc = state.doc;
      if (state.readOnly || from < 1 || to < from - 1 || to > doc.lines || from > doc.lines + 1) return false;
      const br = state.lineBreak;
      let start; let end; let insert = lines.join(br);
      if (to === from - 1) { // an insertion
        if (from > doc.lines) { start = end = doc.length; insert = br + insert; }
        else { start = end = doc.line(from).from; insert += br; }
      } else if (lines.length) {
        start = doc.line(from).from; end = doc.line(to).to;
      } else if (to < doc.lines) { // removed with the line break after it
        start = doc.line(from).from; end = doc.line(to + 1).from;
      } else if (from > 1) { // the last lines: with the line break before them
        start = doc.line(from - 1).to; end = doc.line(to).to;
      } else {
        start = 0; end = doc.length;
      }
      view.dispatch(typing ? { changes: { from: start, to: end, insert }, userEvent: "input.type" }
        : { changes: { from: start, to: end, insert }, userEvent: "input.block", annotations: isolateHistory.of("full") });
      return true;
    },
    /** R15.2: undo and redo the editor's history (block edits and typing alike). */
    undo: () => undo(view),
    redo: () => redo(view),
    focus: () => view.focus(),
    destroy: () => view.destroy(),
  };
}
