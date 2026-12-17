// R18 Properties and sources: the right pane's Properties tab. It edits what lives in the front matter rather than in
// the page: document properties (R18.2) and sourced variables (R18.3), and tests a source (R18.4).
// The page never writes YAML: every change is ONE key set, removed or renamed by mdq's front-matter editor on the
// server (R18.1), and the new text goes into the source editor as one change (one undo step, drafts, Cmd+S,
// versions). Everything shown is text (textContent): nothing from the document is parsed as HTML here.
import { ApiError, metadata, sourceUse, testSource } from "./api.js";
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
 *  editYaml(shape, {onDone, check}) open the side editor; inputs() the document's inputs; onNote(text) a status.
 */
export function initProperties(panel, hooks) {
  let answer = null; // the last /api/metadata answer
  let request = 0;
  let form = null; // the source form open: {before, values} (kept across redraws)
  let confirming = null; // the variable whose Remove waits for a second click: {name, message}
  let adding = null; // R18.9: "property" or "variable" while its small form is open: {kind, values}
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
    for (const [op, key, value] of ops) {
      let got;
      try {
        got = await metadata(path, text, op, key, op === "rename" ? { newName: value } : { value });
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
        : { kind, values: { name: "", type: "number", unit: "" } };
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

  function variablesSection(editable) {
    const parts = [];
    const vars = (answer.metadata && answer.metadata.variables) || {};
    const own = typeof vars === "object" && !Array.isArray(vars)
      ? Object.entries(vars).filter(([, spec]) => !(spec && typeof spec === "object" && "source" in spec)) : [];
    if (own.length) {
      const list = el("ul", "prop-sources prop-variables");
      list.setAttribute("aria-label", "Variables");
      for (const [name, spec] of own) {
        const row = el("li", "prop-source");
        row.dataset.name = name;
        const head = el("div", "prop-source-head");
        const kind = spec && typeof spec === "object"
          ? `${spec.type || "?"}${spec.unit ? ` · ${spec.unit}` : ""} · asked for under Data`
          : `from ${summary(spec)}`;
        head.append(el("code", "prop-source-name", name), el("span", "prop-source-type", kind));
        row.append(head);
        if (editable) {
          const tools = el("div", "prop-source-tools");
          const remove = el("button", "danger", confirming?.name === name ? "Remove anyway" : "Remove");
          remove.type = "button";
          remove.addEventListener("click", () => askRemove({ name }, "Variable"));
          tools.append(remove);
          row.append(tools);
        }
        if (confirming?.name === name) {
          const ask = el("div", "prop-confirm", confirming.used
            ? `${name} is used by the document: removing it breaks it (${confirming.message}).`
            : `mdq could not tell whether ${name} is used${confirming.message ? ` (${confirming.message})` : ""}.`);
          const keep = el("button", "", "Keep it");
          keep.type = "button";
          keep.addEventListener("click", () => { confirming = null; draw(); });
          ask.append(" ", keep);
          row.append(ask);
        }
        list.append(row);
      }
      parts.push(list);
    } else {
      parts.push(el("p", "note", "No variables of your own. A variable's value is typed under Data (Inputs), "
        + "or comes from a source below or a calc block."));
    }
    if (editable && answer.metadata !== null) {
      const names = Object.keys(typeof vars === "object" && vars ? vars : {});
      parts.push(adding?.kind === "variable"
        ? smallForm("variable", "New variable", [["name", "Name", "rooms"], ["type", "Type", TYPES],
          ["unit", "Unit", "EUR (optional)"]], "Add variable", async (v) => {
          const why = variableProblem(v, names);
          if (why) return why;
          const was = adding;
          adding = null;
          if (!(await change([["set", ["variables", v.name.trim()], variableDeclaration(v)]],
            `Variable ${v.name.trim()} added`))) {
            adding = was;
            draw();
          }
          return null;
        })
        : addButton("variable"));
    }
    return section("Variables", ...parts);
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
    confirming = { name: s.name, used: use.used, message: use.message };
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
    if (confirming?.name === s.name) {
      const ask = el("div", "prop-confirm", confirming.used
        ? `${s.name} is used by the document: removing it breaks it (${confirming.message}).`
        : `mdq could not tell whether ${s.name} is used${confirming.message ? ` (${confirming.message})` : ""}.`);
      const keep = el("button", "", "Keep it");
      keep.type = "button";
      keep.addEventListener("click", () => { confirming = null; draw(); });
      ask.append(" ", keep);
      row.append(ask);
    }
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

  return { refresh, draw };
}
