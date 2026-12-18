// R18 Properties and sources: the right pane's Properties tab. It edits what lives in the front matter rather than in
// the page: document properties (R18.2) and sourced variables (R18.3), and tests a source (R18.4).
// The page never writes YAML: every change is ONE key set, removed or renamed by mdq's front-matter editor on the
// server (R18.1), and the new text goes into the source editor as one change (one undo step, drafts, Cmd+S,
// versions). Everything shown is text (textContent): nothing from the document is parsed as HTML here.
import { ApiError, metadata, renameVariable, sourceUse, testSource, units, variableUses } from "./api.js";
import { el, section } from "./data.js";

/** The properties with their own field. `list`: written as a list when it already is one, or when commas are typed
 *  (several authors, several bibliography files). */
export const FIELDS = [
  { key: "title", label: "Title", placeholder: "The document's title" },
  { key: "author", label: "Author", placeholder: "Name, or several separated by commas", list: true },
  { key: "date", label: "Date", placeholder: "YYYY-MM-DD" },
  { key: "lang", label: "Language", placeholder: "en, fr-CA…" },
  { key: "bibliography", label: "Bibliography", placeholder: "refs.bib, or several separated by commas", list: true },
];
const OWN = new Set([...FIELDS.map((f) => f.key), "variables", "sources"]);

export const TYPES = ["number", "string", "boolean", "date"];
export const FORMATS = ["json", "text", "csv"];
// A variable name as the source form accepts it (mdq checks it again when the document compiles)
const NAME = /^[A-Za-z_][A-Za-z0-9_]*$/;

/** What a field shows for a value: text as it is, a list as "a, b", anything else is not a field's (null). */
export function fieldText(value, list) {
  if (value === undefined || value === null) return "";
  if (typeof value === "string") return value;
  if (list && Array.isArray(value) && value.every((v) => typeof v === "string")) return value.join(", ");
  return null;
}

/** The value a field writes: null = remove the key. A list field writes a list when the key held one, or when the
 *  text has commas; otherwise text. */
export function fieldValue(text, list, before) {
  const t = text.trim();
  if (t === "") return null;
  if (list && (Array.isArray(before) || t.includes(","))) {
    const items = t.split(",").map((x) => x.trim()).filter(Boolean);
    return items.length === 1 && !Array.isArray(before) ? items[0] : items;
  }
  return t;
}

/** A short one-line view of any value (the read-only "Other keys"). */
export function summary(value) {
  if (value === null || value === undefined) return "null";
  if (typeof value === "string") return value;
  if (typeof value !== "object") return String(value);
  const text = JSON.stringify(value);
  return text.length > 120 ? `${text.slice(0, 117)}…` : text;
}

/** The changes the source form makes, as [op, key, value] for mdq, in order. `before`: the source as listed (null
 *  for a new one); `form`: {name, type, unit, url, format, select}. A named source (`sources:`) keeps its name: its
 *  fields are edited where it is defined. */
export function sourceChanges(before, form) {
  const name = form.name.trim();
  const unit = form.unit.trim();
  const select = form.select.trim();
  if (!before) {
    const source = { kind: "http", url: form.url.trim(), format: form.format };
    if (select) source.select = select;
    const variable = { type: form.type };
    if (unit) variable.unit = unit;
    variable.source = source;
    return [["set", ["variables", name], variable]];
  }
  const ops = [];
  const at = ["variables", before.name];
  if (form.type !== before.type) ops.push(["set", [...at, "type"], form.type]);
  if (unit !== (before.unit || "")) ops.push(unit ? ["set", [...at, "unit"], unit] : ["remove", [...at, "unit"]]);
  const src = before.named ? ["sources", before.named] : [...at, "source"];
  if (form.url.trim() !== (before.url || "")) ops.push(["set", [...src, "url"], form.url.trim()]);
  if (form.format !== (before.format || "")) ops.push(["set", [...src, "format"], form.format]);
  if (select !== (before.select || "")) {
    ops.push(select ? ["set", [...src, "select"], select] : ["remove", [...src, "select"]]);
  }
  if (name !== before.name) ops.push(["rename", at, name]);
  return ops;
}

/** Why the source form cannot be saved, or null. `names`: the document's other variable names. */
export function formProblem(form, names) {
  const name = form.name.trim();
  if (!NAME.test(name)) return "The name is letters, digits and _ (not starting with a digit)";
  if (names.includes(name)) return `There is already a variable named ${name}`;
  if (!TYPES.includes(form.type)) return "Pick a type";
  if (!form.url.trim().toLowerCase().startsWith("https:" + "/".repeat(2))) return "The URL starts with https:// (sources only use HTTPS)";
  if (!FORMATS.includes(form.format)) return "Pick a format";
  if (form.select.trim() && !form.select.trim().startsWith("/")) {
    return "Select is a JSON Pointer: it starts with / (like /price)";
  }
  return null;
}

// R18.9: a property's name as "Add property" accepts it (a YAML key that needs no quotes)
const KEY = /^[A-Za-z_][A-Za-z0-9_-]*$/;

/** Why a new property cannot be added (null: it can). `taken`: the keys the front matter has. */
export function keyProblem(key, taken) {
  const k = key.trim();
  if (!KEY.test(k)) return "The name is letters, digits, _ and - (not starting with a digit)";
  if (taken.includes(k) || OWN.has(k)) return `${k} is already a property: change it above`;
  return null;
}

/** Why a new variable cannot be added (null: it can). `names`: the variables declared. */
export function variableProblem(form, names) {
  const name = form.name.trim();
  if (!NAME.test(name)) return "The name is letters, digits and _ (not starting with a digit)";
  if (names.includes(name)) return `There is already a variable named ${name}`;
  if (!TYPES.includes(form.type)) return "Pick a type";
  return null;
}

// R19.1: a decimal number as typed (mdq keeps it exact: it is sent as text and written as a YAML number)
const DECIMAL = /^[+-]?(\d{1,30}(\.\d{0,30})?|\.\d{1,30})$/;
const DATE = /^\d{4}-\d{2}-\d{2}$/;

/** R19.1: what a variable's value field writes. `before`: the value the front matter has now. Answers {value,
 *  number} (number: `value` is decimal text written as a YAML number), or {problem}. true/false stay booleans when
 *  the value was one; numbers become YAML numbers (sent as decimal text); anything else (like `0.43 kW` or `120 EUR`) is text, which mdq reads
 *  as a quantity or money when it is one. */
export function literalValue(text, before) {
  const t = text.trim();
  if (t === "") return { problem: "Type a value (or remove the variable)" };
  if (typeof before === "boolean") {
    if (t === "true" || t === "false") return { value: t === "true", number: false };
    return { problem: "This variable is true or false" };
  }
  // Numbers go as decimal text and the server writes them as YAML numbers: no JS number ever holds a value.
  if (DECIMAL.test(t)) return { value: t, number: true };
  if (t.length > 10000) return { problem: "The value is too long" };
  return { value: t, number: false };
}

/** R19.1: what "Add variable" writes. With a value: the value itself, typed by `form.type` (a number with a unit is
 *  written as `120 EUR`); without one: a declaration whose value is asked for under Data (variableDeclaration).
 *  Answers {value, number} or {problem}. */
export function variableWrite(form) {
  const value = (form.value || "").trim();
  const unit = form.unit.trim();
  if (!value) return { value: variableDeclaration(form), number: false };
  if (form.type === "number") {
    if (!DECIMAL.test(value)) return { problem: "A number is like 12 or 187.25 (the unit goes in Unit)" };
    if (unit) return { value: `${value} ${unit}`, number: false };
    return literalValue(value, undefined);
  }
  if (unit) return { problem: "Only numbers have a unit" };
  if (form.type === "boolean") {
    if (value !== "true" && value !== "false") return { problem: "Type true or false" };
    return { value: value === "true", number: false };
  }
  if (form.type === "date" && !DATE.test(value)) return { problem: "A date is like 2026-12-31" };
  return { value, number: false };
}

/** R19.1: how the Variables panel shows a variable declared in the front matter: `kind` "input" (a type: its value
 *  is typed under Data), "file" (a data file: its values are `name.key`), "value" (written here: a number, a quantity
 *  or money, text, true or false) or "other" (a list or a mapping: Edit as YAML). `rows`: the render's variables. */
export function variableKind(name, spec, rows = []) {
  if (spec && typeof spec === "object" && !Array.isArray(spec)) return "type" in spec ? "input" : "other";
  if (Array.isArray(spec)) return "other";
  if (typeof spec === "string" && (rows.some((r) => r.name.startsWith(`${name}.`) || r.name.startsWith(`${name}[`))
    || /\.(ya?ml|json)$/i.test(spec.trim()))) { // before a render, by its name (only for the label)
    return "file";
  }
  return "value";
}

/** R19.3: the uses (from mdq) that name the document variable `name`: `{{name}}` and `{{name.key}}` in text and
 *  attributes, :::if/:::for, and bare names in calc (not calc results, which are `calc.x`). */
export function usesOf(uses, name) {
  const kinds = ["text", "attribute", "condition", "calc"];
  return uses.filter((u) => kinds.includes(u.kind) && (u.name === name || u.name.startsWith(`${name}.`)));
}

/** R19.3: why `newName` cannot replace `name` (null: it can). `names`: the variables declared here. */
export function renameProblem(name, newName, names) {
  const n = newName.trim();
  if (n === name) return "Type a new name";
  if (!NAME.test(n)) return "The name is letters, digits and _ (not starting with a digit)";
  if (n === "document" || n === "calc") return `${n} is reserved by MDQ`;
  if (names.includes(n)) return `There is already a variable named ${n}`;
  return null;
}

/** R19.1: a short name for what a written value is. */
export function valueLabel(value) {
  if (typeof value === "boolean") return "true or false";
  if (typeof value === "number") return "number";
  if (value === null || value === undefined) return "empty";
  const t = String(value).trim();
  const m = /^[+-]?(\d[\d.]*)\s+(\S.*)$/.exec(t);
  if (DECIMAL.test(t)) return "number";
  if (m) return `number · ${m[2]}`;
  return "text";
}

/** The declaration "Add variable" writes: a variable without a source, whose value the reader asks for (Data). */
export function variableDeclaration(form) {
  const v = { type: form.type };
  if (form.unit.trim()) v.unit = form.unit.trim();
  return v;
}

/**
 * The Properties tab in `panel`. `hooks`:
 *  path() the document shown; text() its text in the editor (null when not editing it); canEdit() may it change;
 *  apply(text) put new text in the editor as one change (false: refused); unlock() start editing;
 *  editYaml(shape, {onDone, check}) open the side editor; inputs() the document's inputs; onNote(text) a status;
 *  values() the last render's data (R19.1: variables and declared values as mdq computed them), or null.
 */
export function initProperties(panel, hooks) {
  let answer = null; // the last /api/metadata answer
  let request = 0;
  let form = null; // the source form open: {before, values} (kept across redraws)
  let confirming = null; // the variable whose Remove waits for a second click: {name, message}
  let adding = null; // R18.9: "property" or "variable" while its small form is open: {kind, values}
  let renaming = null; // R19.3: {name, newName, uses (null until found), problem}
  const tests = new Map(); // source name -> its last Test answer (or {pending: true})

  async function refresh() {
    const path = hooks.path();
    const mine = ++request;
    if (!path) {
      answer = null;
      panel.replaceChildren();
      return;
    }
    try {
      const got = await metadata(path, hooks.text());
      if (mine !== request) return;
      if (answer && answer.path !== got.path) {
        tests.clear();
        form = null;
        confirming = null;
        renaming = null;
      }
      answer = got;
    } catch (err) {
      if (mine !== request) return;
      answer = null;
      panel.replaceChildren(el("p", "note bad", `Cannot read the properties: ${err.message}`));
      return;
    }
    draw();
  }

  /** Run mdq's changes ([op, key, value] each) on the editor's text, then put the result in as ONE change. Changes
   *  run one after the other, each on the text the one before left (two fields changed quickly never race). */
  let queue = Promise.resolve();
  function change(ops, done) {
    const run = queue.then(() => changeNow(ops, done));
    queue = run.catch(() => false);
    return run;
  }

  async function changeNow(ops, done) {
    if (!hooks.canEdit()) {
      hooks.onNote("Unlock the document (E) to change its properties");
      return false;
    }
    const path = hooks.path();
    let text = hooks.text();
    for (const [op, key, value, options = {}] of ops) {
      let got;
      try {
        got = await metadata(path, text, op, key, op === "rename" ? { newName: value }
          : { value, number: options.number === true }); // R19.1: a decimal typed as text
      } catch (err) {
        hooks.onNote(`Not changed: ${err instanceof ApiError ? err.message : err}`);
        return false;
      }
      if (got.problem && !got.changed) {
        hooks.onNote(`Not changed: ${got.problem.message}`);
        answer = { ...answer, refused: got.problem };
        draw();
        return false;
      }
      text = got.text;
    }
    if (text === hooks.text()) return true;
    if (!hooks.apply(text)) {
      hooks.onNote("Not changed: the editor is read-only");
      return false;
    }
    if (done) hooks.onNote(done);
    await refresh();
    return true;
  }

  /** R19.3: put a whole new text (made by the server through mdq) in the editor as ONE change, in the queue. */
  function changeText(make, done) {
    const run = queue.then(async () => {
      if (!hooks.canEdit()) {
        hooks.onNote("Unlock the document (E) to change its variables");
        return false;
      }
      let got;
      try {
        got = await make(hooks.text());
      } catch (err) {
        hooks.onNote(`Not changed: ${err instanceof ApiError ? err.message : err}`);
        return false;
      }
      if (got.problem || !got.changed) {
        hooks.onNote(`Not changed: ${got.problem ? got.problem.message : "nothing to change"}`);
        return false;
      }
      if (!hooks.apply(got.text)) {
        hooks.onNote("Not changed: the editor is read-only");
        return false;
      }
      hooks.onNote(done);
      await refresh();
      return true;
    });
    queue = run.catch(() => false);
    return run;
  }

  // --- R18.2 Properties -------------------------------------------------------------------------------------

  function field(f, meta, editable) {
    const value = meta ? meta[f.key] : undefined;
    const shown = fieldText(value, f.list);
    const label = el("label", "prop-field");
    label.append(el("span", "prop-label", f.label));
    const input = el("input");
    input.type = "text";
    input.name = f.key;
    input.placeholder = f.placeholder;
    input.spellcheck = false;
    input.autocomplete = "off";
    input.value = shown ?? summary(value);
    input.readOnly = !editable || shown === null;
    if (shown === null) input.title = "Not text: change it with Edit as YAML";
    const commit = () => {
      if (input.readOnly) return;
      const next = fieldValue(input.value, f.list, value);
      const same = next === null ? value === undefined : JSON.stringify(next) === JSON.stringify(value);
      if (same) return;
      if (next === null) change([["remove", [f.key]]], `${f.label} removed`);
      else change([["set", [f.key], next]], `${f.label} changed`);
    };
    input.addEventListener("change", commit);
    input.addEventListener("keydown", (e) => {
      if (e.key === "Enter") {
        e.preventDefault();
        input.blur(); // `change` writes it
      } else if (e.key === "Escape") {
        input.value = shown ?? summary(value);
        input.blur();
      }
    });
    label.append(input);
    return label;
  }

  function yamlLines() {
    const text = hooks.text() ?? answer.text ?? "";
    const lines = text.split(/\r?\n/);
    const fm = answer.front_matter;
    return fm ? lines.slice(fm.start_line, fm.end_line - 1) : [];
  }

  /** Raw YAML: the whole front matter in the side editor; mdq must read it before Done writes it (one change). */
  function editYaml() {
    if (!hooks.canEdit()) return;
    const fm = answer.front_matter;
    const text = hooks.text();
    const separator = text.includes("\r\n") ? "\r\n" : "\n";
    const lines = text.split(separator);
    const compose = (yaml) => {
      if (fm) return [...lines.slice(0, fm.start_line), ...yaml, ...lines.slice(fm.end_line - 1)];
      return yaml.length ? ["---", ...yaml, "---", ...lines] : lines;
    };
    hooks.editYaml({ kind: "yaml", info: "", body: yamlLines().join("\n") }, {
      check: async (body) => {
        const yaml = body.replace(/\r\n?/g, "\n").replace(/\n+$/, "");
        try {
          const got = await metadata(hooks.path(), compose(yaml === "" ? [] : yaml.split("\n")).join(separator));
          return got.problem ? got.problem.message : null;
        } catch (err) {
          return err.message;
        }
      },
      onDone: (yaml) => {
        const next = compose(yaml).join(separator);
        if (next === text) return null;
        if (!hooks.apply(next)) return "The editor is read-only";
        hooks.onNote("Front matter changed");
        refresh();
        return null;
      },
    });
  }

  function propertiesSection(editable) {
    const parts = [];
    const meta = answer.metadata;
    if (answer.problem && meta === null) {
      const box = el("div", "prop-problem");
      box.append(el("p", "bad", `The front matter cannot be read: ${answer.problem.message}`));
      parts.push(box);
    } else if (answer.refused) {
      parts.push(el("p", "note bad prop-refused", `Not changed: ${answer.refused.message}`));
    }
    const fields = el("div", "prop-fields");
    for (const f of FIELDS) fields.append(field(f, meta, editable && meta !== null));
    parts.push(fields);
    const others = meta ? Object.keys(meta).filter((k) => !OWN.has(k)) : [];
    if (others.length) {
      const table = el("table", "mdqr-rows prop-others");
      table.setAttribute("aria-label", "Other keys");
      const body = el("tbody");
      for (const k of others) {
        const tr = el("tr");
        const th = el("th", "", k);
        th.scope = "row";
        th.title = k;
        const td = el("td", "", summary(meta[k]));
        if (editable) {
          const remove = el("button", "prop-remove", "×");
          remove.type = "button";
          remove.title = `Remove ${k}`;
          remove.setAttribute("aria-label", `Remove ${k}`);
          remove.addEventListener("click", () => change([["remove", [k]]], `${k} removed`));
          td.append(" ", remove);
        }
        tr.append(th, td);
        body.append(tr);
      }
      table.append(body);
      parts.push(el("h3", "prop-sub", "Other keys"), table);
    }
    if (editable && meta !== null) parts.push(adding?.kind === "property" ? propertyForm(meta) : addButton("property"));
    if (editable && answer.kind === "markdown") {
      const raw = el("button", "prop-raw", "Edit as YAML…");
      raw.type = "button";
      raw.title = "Edit the whole front matter as YAML, checked by mdq before it is written";
      raw.addEventListener("click", editYaml);
      parts.push(raw);
    }
    return section("Properties", ...parts);
  }

  // --- R18.9 Add property, Variables -------------------------------------------------------------------------

  function addButton(kind) {
    const button = el("button", "prop-add", kind === "property" ? "Add property…" : "Add variable…");
    button.type = "button";
    button.addEventListener("click", () => {
      adding = kind === "property" ? { kind, values: { key: "", value: "" } }
        : { kind, values: { name: "", type: "number", unit: "", value: "" } };
      draw();
      panel.querySelector(`.prop-${kind}-form input`)?.focus();
    });
    return button;
  }

  /** A small form: `fields` [[name, label, placeholder | options]], `submit(values, problem)` writes it. */
  function smallForm(kind, label, fields, submitLabel, submit) {
    const f = el("form", `prop-source-form prop-${kind}-form`);
    f.setAttribute("aria-label", label);
    const v = adding.values;
    for (const [name, text, extra] of fields) {
      const l = el("label");
      l.append(el("span", "prop-label", text));
      let input;
      if (Array.isArray(extra)) {
        input = el("select");
        for (const o of extra) {
          const opt = el("option", "", o);
          opt.value = o;
          opt.selected = o === v[name];
          input.append(opt);
        }
        input.addEventListener("change", () => { v[name] = input.value; });
      } else {
        input = el("input");
        input.type = "text";
        input.value = v[name];
        input.placeholder = extra || "";
        input.spellcheck = false;
        input.autocomplete = "off";
        if (name === "unit") input.setAttribute("list", "mdqr-units"); // R19.5: units from mdq's catalogue
        input.addEventListener("input", () => { v[name] = input.value; });
      }
      input.name = name;
      l.append(input);
      f.append(l);
    }
    const problem = el("p", "note bad prop-form-problem");
    problem.setAttribute("role", "status");
    const cancel = el("button", "", "Cancel");
    cancel.type = "button";
    cancel.addEventListener("click", () => { adding = null; draw(); });
    const save = el("button", "primary", submitLabel);
    save.type = "submit";
    const buttons = el("div", "prop-form-buttons");
    buttons.append(cancel, save);
    f.append(problem, buttons);
    f.addEventListener("submit", async (e) => {
      e.preventDefault();
      const why = await submit(v);
      if (why) problem.textContent = why;
    });
    return f;
  }

  function propertyForm(meta) {
    return smallForm("property", "New property", [["key", "Name", "status"], ["value", "Value", "draft"]],
      "Add property", async (v) => {
        const why = keyProblem(v.key, Object.keys(meta));
        if (why) return why;
        const was = adding;
        adding = null;
        if (!(await change([["set", [v.key.trim()], v.value.trim()]], `${v.key.trim()} added`))) {
          adding = was;
          draw();
        }
        return null;
      });
  }

  // --- R19.1 Variables panel ---------------------------------------------------------------------------------

  /** The render's view of the variables (mdq's values), or empty lists before the first render. */
  function computed() {
    const data = hooks.values?.() || null;
    return { rows: data?.variables || [], declared: data?.declared || [] };
  }

  /** What mdq shows for `name` now: its interpolated text, a typed input's value, or null. */
  function currentValue(name, { rows, declared }) {
    const row = rows.find((r) => r.name === name);
    if (row) return row.text;
    const d = declared.find((x) => x.name === name);
    if (d) return `${d.value}${d.unit ? ` ${d.unit}` : ""}`;
    const typed = hooks.inputs?.()?.[name];
    return typed ? typed : null;
  }

  /** A value field: Enter or leaving it writes the value (one change); Esc puts it back. */
  function valueField(name, spec, editable) {
    const input = el("input", "prop-var-value");
    input.type = "text";
    input.name = `value:${name}`;
    input.value = summary(spec);
    input.spellcheck = false;
    input.autocomplete = "off";
    input.readOnly = !editable;
    input.setAttribute("aria-label", `Value of ${name}`);
    input.addEventListener("change", () => {
      if (input.readOnly || input.value.trim() === summary(spec).trim()) return;
      const got = literalValue(input.value, spec);
      if (got.problem) {
        hooks.onNote(`Not changed: ${got.problem}`);
        input.value = summary(spec);
        return;
      }
      change([["set", ["variables", name], got.value, { number: got.number }]], `${name} changed`);
    });
    input.addEventListener("keydown", (e) => {
      if (e.key === "Enter") {
        e.preventDefault();
        input.blur();
      } else if (e.key === "Escape") {
        input.value = summary(spec);
        input.blur();
      }
    });
    return input;
  }

  /** A typed input's type and unit, each written when it changes. */
  function inputFields(name, spec, editable) {
    const box = el("div", "prop-var-fields");
    const type = el("select");
    type.name = `type:${name}`;
    type.setAttribute("aria-label", `Type of ${name}`);
    for (const t of TYPES) {
      const o = el("option", "", t);
      o.value = t;
      o.selected = t === spec.type;
      type.append(o);
    }
    if (!TYPES.includes(spec.type)) {
      const o = el("option", "", String(spec.type));
      o.value = String(spec.type);
      o.selected = true;
      type.append(o);
    }
    type.disabled = !editable;
    type.addEventListener("change", () => change([["set", ["variables", name, "type"], type.value]],
      `${name} is now a ${type.value}`));
    const unit = el("input", "prop-var-unit");
    unit.type = "text";
    unit.name = `unit:${name}`;
    unit.value = spec.unit ? String(spec.unit) : "";
    unit.placeholder = "unit";
    unit.spellcheck = false;
    unit.autocomplete = "off";
    unit.setAttribute("list", "mdqr-units");
    unit.setAttribute("aria-label", `Unit of ${name}`);
    unit.readOnly = !editable;
    unit.addEventListener("change", () => {
      const u = unit.value.trim();
      if (u === (spec.unit ? String(spec.unit) : "")) return;
      change([u ? ["set", ["variables", name, "unit"], u] : ["remove", ["variables", name, "unit"]]],
        u ? `${name} is in ${u}` : `${name} has no unit`);
    });
    unit.addEventListener("keydown", (e) => {
      if (e.key === "Enter") {
        e.preventDefault();
        unit.blur();
      }
    });
    box.append(type, unit);
    return box;
  }

  function variableRow(name, spec, editable, now) {
    const row = el("li", "prop-source prop-variable");
    row.dataset.name = name;
    const kind = variableKind(name, spec, now.rows);
    row.dataset.kind = kind;
    const head = el("div", "prop-source-head");
    const label = kind === "input" ? `${spec.type || "?"}${spec.unit ? ` · ${spec.unit}` : ""} · asked for under Data`
      : kind === "file" ? `data from ${summary(spec)}`
        : kind === "value" ? valueLabel(spec) : "list or mapping: Edit as YAML";
    head.append(el("code", "prop-source-name", name), el("span", "prop-source-type", label));
    row.append(head);
    if (kind === "value" || kind === "file") row.append(valueField(name, spec, editable));
    else if (kind === "input") row.append(inputFields(name, spec, editable));
    const value = kind === "file" ? null : currentValue(name, now);
    if (kind === "input" || (value !== null && value !== summary(spec))) {
      row.append(el("div", "prop-var-now", value === null ? "No value yet: type it under Data (Inputs)"
        : `Now: ${value}`));
    }
    if (editable) {
      const tools = el("div", "prop-source-tools");
      const rename = el("button", "", "Rename…");
      rename.type = "button";
      rename.title = `Rename ${name}, and every place the document uses it`;
      rename.addEventListener("click", () => {
        renaming = { name, newName: name, uses: null, problem: null };
        draw();
        const field = panel.querySelector(".prop-rename-form input");
        field?.focus();
        field?.select();
      });
      const remove = el("button", "danger", confirming?.name === name ? "Remove anyway" : "Remove");
      remove.type = "button";
      remove.addEventListener("click", () => askRemove({ name }, "Variable"));
      tools.append(rename, remove);
      row.append(tools);
    }
    if (renaming?.name === name) row.append(renameForm(name, Object.keys(answer.metadata?.variables || {})));
    if (confirming?.name === name) row.append(confirmBox(name));
    return row;
  }

  /** The "used, remove anyway?" box, with the lines that use it (R19.3) when mdq listed them. */
  function confirmBox(name) {
    const ask = el("div", "prop-confirm", confirming.used
      ? `${name} is used by the document: removing it breaks it (${confirming.message}).`
      : `mdq could not tell whether ${name} is used${confirming.message ? ` (${confirming.message})` : ""}.`);
    if (confirming.lines?.length) {
      ask.append(el("div", "prop-used-lines", `Used on line${confirming.lines.length > 1 ? "s" : ""} `
        + `${confirming.lines.join(", ")}.`));
    }
    const keep = el("button", "", "Keep it");
    keep.type = "button";
    keep.addEventListener("click", () => { confirming = null; draw(); });
    ask.append(" ", keep);
    return ask;
  }

  /** R19.3 Rename: a new name, then every use mdq finds, then everywhere (one undo step) or the declaration only. */
  function renameForm(name, names) {
    const f = el("form", "prop-source-form prop-rename-form");
    f.setAttribute("aria-label", `Rename ${name}`);
    const label = el("label");
    label.append(el("span", "prop-label", "New name"));
    const input = el("input");
    input.type = "text";
    input.name = `rename:${name}`;
    input.value = renaming.newName;
    input.spellcheck = false;
    input.autocomplete = "off";
    input.addEventListener("input", () => {
      renaming.newName = input.value;
      if (renaming.uses) {
        renaming.uses = null; // the name changed: find again
        draw();
      }
    });
    label.append(input);
    f.append(label);
    const problem = el("p", "note bad prop-form-problem", renaming.problem || "");
    problem.setAttribute("role", "status");
    f.append(problem);
    const buttons = el("div", "prop-form-buttons");
    const cancel = el("button", "", "Cancel");
    cancel.type = "button";
    cancel.addEventListener("click", () => { renaming = null; draw(); });
    buttons.append(cancel);
    if (renaming.uses === null) {
      const find = el("button", "primary", "Find uses");
      find.type = "submit";
      buttons.append(find);
      f.addEventListener("submit", async (e) => {
        e.preventDefault();
        const why = renameProblem(name, renaming.newName, names);
        if (why) {
          renaming.problem = why;
          draw();
          return;
        }
        try {
          const got = await variableUses(hooks.path(), hooks.text());
          if (got.problem) throw new Error(`mdq cannot read the document: ${got.problem.message}`);
          renaming.uses = usesOf(got.uses, name);
          renaming.problem = null;
        } catch (err) {
          renaming.problem = err.message;
        }
        draw();
        panel.querySelector(".prop-rename-form button.primary")?.focus();
      });
    } else {
      const lines = (hooks.text() || "").split(/\r\n|\r|\n/);
      const n = renaming.uses.length;
      f.append(el("p", "note", n ? `${name} is used ${n === 1 ? "once" : `${n} times`} in this document:`
        : `${name} is not used in this document.`));
      if (n) {
        const list = el("ul", "prop-uses");
        list.setAttribute("aria-label", `Uses of ${name}`);
        for (const u of renaming.uses) {
          const text = (lines[u.line - 1] || "").trim();
          list.append(el("li", "", `Line ${u.line}: ${text.length > 80 ? `${text.slice(0, 79)}…` : text}`));
        }
        f.append(list);
      }
      const to = renaming.newName.trim();
      const all = el("button", "primary", n ? `Rename everywhere (${n + 1} changes)` : "Rename");
      all.type = "button";
      all.addEventListener("click", () => doRename(name, to, true));
      buttons.append(all);
      if (n) {
        const only = el("button", "", "Rename the declaration only");
        only.type = "button";
        only.title = "The uses keep the old name and become problems to fix";
        only.addEventListener("click", () => doRename(name, to, false));
        buttons.append(only);
      }
    }
    f.append(buttons);
    return f;
  }

  async function doRename(name, to, everywhere) {
    const was = renaming;
    renaming = null;
    const ok = await changeText((text) => renameVariable(hooks.path(), text, name, to, everywhere),
      everywhere ? `${name} renamed to ${to} everywhere` : `${name} renamed to ${to} (its uses still say ${name})`);
    if (!ok) {
      renaming = { ...was, uses: null };
      draw();
    }
  }

  /** Variables the document gets from another metadata file (a sidecar, a folder's .mdq.yaml): shown, not edited. */
  function inheritedList(vars, sourced, now) {
    const names = [];
    for (const r of now.rows) {
      const top = r.name.split(/[.[]/)[0];
      if (!(top in vars) && !sourced.has(top) && !names.includes(top)) names.push(top);
    }
    if (!names.length) return null;
    const list = el("ul", "prop-sources prop-inherited");
    list.setAttribute("aria-label", "Variables from other files");
    for (const name of names) {
      const row = el("li", "prop-source inherited");
      row.dataset.name = name;
      const head = el("div", "prop-source-head");
      const value = currentValue(name, now);
      head.append(el("code", "prop-source-name", name),
        el("span", "prop-source-type", value === null ? "data" : value));
      row.append(head, el("div", "note", "Declared in another metadata file: edit it there"));
      list.append(row);
    }
    return list;
  }

  /** The unit list the unit fields offer (R19.5), filled once from mdq's catalogue. */
  function unitList() {
    const list = el("datalist");
    list.id = "mdqr-units";
    units().then((got) => {
      for (const u of got.units) {
        const o = el("option");
        o.value = u.symbol;
        o.label = `${u.name} (${u.category})`;
        list.append(o);
      }
    }).catch(() => {});
    return list;
  }
  let datalist = null;

  function variablesSection(editable) {
    const parts = [];
    const vars = (answer.metadata && answer.metadata.variables) || {};
    const now = computed();
    const isMap = typeof vars === "object" && !Array.isArray(vars);
    const own = isMap ? Object.entries(vars).filter(([, spec]) => !(spec && typeof spec === "object" && "source" in spec))
      : [];
    const sourced = new Set((answer.sources || []).map((x) => x.name));
    if (own.length) {
      const list = el("ul", "prop-sources prop-variables");
      list.setAttribute("aria-label", "Variables");
      for (const [name, spec] of own) list.append(variableRow(name, spec, editable, now));
      parts.push(list);
    } else {
      parts.push(el("p", "note", "No variables of your own. Add one below: a value written here, or one asked for "
        + "under Data (Inputs). Values also come from a source below or a calc block."));
    }
    const inherited = inheritedList(isMap ? vars : {}, sourced, now);
    if (inherited) parts.push(el("h3", "prop-sub", "From other files"), inherited);
    if (editable && answer.metadata !== null) {
      const names = [...Object.keys(isMap && vars ? vars : {}), ...sourced];
      parts.push(adding?.kind === "variable"
        ? smallForm("variable", "New variable", [["name", "Name", "rooms"], ["type", "Type", TYPES],
          ["unit", "Unit", "EUR (optional)"], ["value", "Value", "empty: asked for under Data"]], "Add variable",
        async (v) => {
          const why = variableProblem(v, names);
          if (why) return why;
          const got = variableWrite(v);
          if (got.problem) return got.problem;
          const was = adding;
          adding = null;
          if (!(await change([["set", ["variables", v.name.trim()], got.value, { number: got.number }]],
            `Variable ${v.name.trim()} added`))) {
            adding = was;
            draw();
          }
          return null;
        })
        : addButton("variable"));
    }
    datalist ??= unitList();
    parts.push(datalist);
    return section("Variables", ...parts);
  }

  /** R19.2: open "Add variable" with `name` filled in (the {{ picker's New variable). */
  function newVariable(name = "") {
    adding = { kind: "variable", values: { name, type: "number", unit: "", value: "" } };
    draw();
    panel.querySelector(".prop-variable-form input[name=value]")?.focus();
  }

  // --- R18.3 Sources and R18.4 Test ---------------------------------------------------------------------------

  function testLine(s) {
    const t = tests.get(s.name);
    if (!t) return null;
    if (t.pending) return el("div", "source-test pending", "Testing…");
    if (t.ok) {
      return el("div", "source-test ok", `Test: ${t.value}${t.unit ? ` ${t.unit}` : ""} (${t.type}) · `
        + `${t.retrieved_at} · not recorded`);
    }
    const box = el("div", `source-test bad${t.refused ? " refused" : ""}`,
      `Test ${t.refused ? "refused" : "failed"}: ${t.diagnostic ? t.diagnostic.message : "no answer"}`);
    if (t.diagnostic?.hint) box.append(el("div", "hint", t.diagnostic.hint));
    return box;
  }

  async function runTest(s) {
    tests.set(s.name, { pending: true });
    draw();
    try {
      tests.set(s.name, await testSource(hooks.path(), s.name, hooks.text()));
    } catch (err) {
      tests.set(s.name, { ok: false, diagnostic: { message: err.message } });
    }
    draw();
  }

  async function askRemove(s, what = "Source") {
    if (confirming?.name === s.name) {
      confirming = null;
      await change([["remove", ["variables", s.name]]], `${what} ${s.name} removed`);
      return;
    }
    let use = { used: null, message: null };
    try {
      use = await sourceUse(hooks.path(), s.name, hooks.text(), hooks.inputs());
    } catch {
      // cannot tell: ask anyway
    }
    if (use.used === false) {
      await change([["remove", ["variables", s.name]]], `${what} ${s.name} removed (it was not used)`);
      return;
    }
    confirming = { name: s.name, used: use.used, message: use.message, lines: [] };
    try { // R19.3: where it is used, from mdq
      const got = await variableUses(hooks.path(), hooks.text());
      if (!got.problem) confirming.lines = [...new Set(usesOf(got.uses, s.name).map((u) => u.line))];
    } catch {
      // the box says it is used without the lines
    }
    draw();
  }

  function sourceRow(s, editable) {
    const row = el("li", `prop-source${s.here ? "" : " inherited"}`);
    row.dataset.name = s.name;
    const head = el("div", "prop-source-head");
    head.append(el("code", "prop-source-name", s.name),
      el("span", "prop-source-type", `${s.type}${s.unit ? ` · ${s.unit}` : ""}`));
    const where = el("div", "prop-source-where",
      s.kind === "http" ? `${s.format || "?"} from ${s.host || "?"}${s.select ? ` · ${s.select}` : ""}`
        : `${s.kind} (not supported by this reader)`);
    if (s.resolved_url) where.title = s.resolved_url;
    row.append(head, where);
    if (s.named) row.append(el("div", "note", `Uses the named source ${s.named}`));
    if (!s.here) row.append(el("div", "note", "Declared in another metadata file: edit it there"));
    const tools = el("div", "prop-source-tools");
    const test = el("button", "", "Test");
    test.type = "button";
    test.title = "Fetch this value now to see it (nothing is recorded; needs the network and the host allowed)";
    test.disabled = s.kind !== "http" || tests.get(s.name)?.pending;
    test.addEventListener("click", () => runTest(s));
    tools.append(test);
    if (editable && s.here) {
      const edit = el("button", "", "Edit");
      edit.type = "button";
      edit.addEventListener("click", () => {
        form = { before: s, values: { name: s.name, type: s.type, unit: s.unit || "", url: s.url || "",
          format: s.format || "json", select: s.select || "" } };
        draw();
      });
      const remove = el("button", "danger", confirming?.name === s.name ? "Remove anyway" : "Remove");
      remove.type = "button";
      remove.addEventListener("click", () => askRemove(s));
      tools.append(edit, remove);
    }
    row.append(tools);
    if (confirming?.name === s.name) row.append(confirmBox(s.name));
    const t = testLine(s);
    if (t) row.append(t);
    return row;
  }

  function sourceForm(names) {
    const f = el("form", "prop-source-form");
    f.setAttribute("aria-label", form.before ? `Edit source ${form.before.name}` : "New source");
    const v = form.values;
    const input = (name, label, placeholder = "") => {
      const l = el("label");
      l.append(el("span", "prop-label", label));
      const i = el("input");
      i.name = name;
      i.type = "text";
      i.value = v[name];
      i.placeholder = placeholder;
      i.spellcheck = false;
      i.autocomplete = "off";
      i.addEventListener("input", () => { v[name] = i.value; });
      l.append(i);
      return l;
    };
    const select = (name, label, options) => {
      const l = el("label");
      l.append(el("span", "prop-label", label));
      const s = el("select");
      s.name = name;
      for (const o of options) {
        const opt = el("option", "", o);
        opt.value = o;
        opt.selected = o === v[name];
        s.append(opt);
      }
      s.addEventListener("change", () => { v[name] = s.value; });
      l.append(s);
      return l;
    };
    const problem = el("p", "note bad prop-form-problem");
    problem.setAttribute("role", "status");
    const save = el("button", "primary", form.before ? "Save source" : "Add source");
    save.type = "submit";
    const cancel = el("button", "", "Cancel");
    cancel.type = "button";
    cancel.addEventListener("click", () => { form = null; draw(); });
    const named = form.before?.named;
    f.append(input("name", "Name", "price"), select("type", "Type", TYPES), input("unit", "Unit", "USD (optional)"),
      input("url", named ? `URL (named source ${named})` : "URL", "https://…"), select("format", "Format", FORMATS),
      input("select", "Select", "/price (JSON Pointer, optional)"), problem);
    const buttons = el("div", "prop-form-buttons");
    buttons.append(cancel, save);
    f.append(buttons);
    f.addEventListener("submit", async (e) => {
      e.preventDefault();
      const others = names.filter((n) => n !== form.before?.name);
      const why = formProblem(v, others);
      if (why) {
        problem.textContent = why;
        return;
      }
      const ops = sourceChanges(form.before, v);
      const was = form;
      form = null;
      if (!(await change(ops, was.before ? `Source ${v.name.trim()} changed` : `Source ${v.name.trim()} added`))) {
        form = was;
        draw();
      }
    });
    return f;
  }

  function sourcesSection(editable) {
    const parts = [];
    const sources = answer.sources || [];
    if (answer.sources_problem) parts.push(el("p", "note bad", answer.sources_problem.message));
    if (!sources.length && !answer.sources_problem) {
      parts.push(el("p", "note", "No values from the network. Add a source to get one (fetched only by Refresh "
        + "or Test, never on opening)."));
    }
    if (answer.sources_saved_only) {
      parts.push(el("p", "note", "In a package, sources are listed and tested as saved."));
    }
    if (sources.length) {
      const list = el("ul", "prop-sources");
      list.setAttribute("aria-label", "Sources");
      for (const s of sources) list.append(sourceRow(s, editable));
      parts.push(list);
    }
    const names = Object.keys((answer.metadata && answer.metadata.variables) || {});
    if (form) parts.push(sourceForm(names));
    else if (editable && answer.kind === "markdown" && answer.metadata !== null) {
      const add = el("button", "prop-add", "Add source…");
      add.type = "button";
      add.addEventListener("click", () => {
        form = { before: null, values: { name: "", type: "number", unit: "", url: "", format: "json", select: "" } };
        draw();
      });
      parts.push(add);
    }
    return section("Sources", ...parts);
  }

  function draw() {
    if (!answer) return;
    const editable = hooks.canEdit();
    const parts = [];
    if (!editable) {
      const lock = el("p", "note prop-locked", "Locked: unlock to change the properties. ");
      const button = el("button", "", "Unlock (E)");
      button.type = "button";
      button.addEventListener("click", () => hooks.unlock());
      lock.append(button);
      parts.push(lock);
    }
    parts.push(propertiesSection(editable));
    if (answer.kind === "markdown") parts.push(variablesSection(editable), sourcesSection(editable));
    // keep the focus where it was across a redraw (the same field, if it is still there)
    const focused = document.activeElement && panel.contains(document.activeElement) ? document.activeElement.name : null;
    panel.replaceChildren(...parts);
    if (focused) panel.querySelector(`[name="${CSS.escape(focused)}"]`)?.focus();
  }

  /** R19.6: bring the variable `name` into view (its row in Variables, Sources or From other files). */
  function reveal(name) {
    const row = panel.querySelector(`li[data-name="${CSS.escape(name)}"]`);
    if (!row) {
      hooks.onNote(`${name} is not declared in this document's metadata`);
      return false;
    }
    for (const old of panel.querySelectorAll(".prop-revealed")) old.classList.remove("prop-revealed");
    row.classList.add("prop-revealed");
    row.scrollIntoView({ block: "nearest" });
    return true;
  }

  return { refresh, draw, newVariable, reveal };
}
