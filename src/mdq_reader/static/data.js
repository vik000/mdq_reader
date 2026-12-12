// The data panel (R4): valuation time, the document's inputs, variables, declared values and calc results. Text only: nothing in here is ever
// parsed as HTML, and numbers stay the exact decimal text the server sent (no parseFloat, no arithmetic).

/** Create an element with a class and text content. */
export function el(tag, className = "", text = "") {
  const e = document.createElement(tag);
  if (className) e.className = className;
  if (text) e.textContent = text;
  return e;
}

/** A two-column table of rows [{name, kind, text}] (variables and document metadata). */
function rowsTable(rows, label) {
  const table = el("table", "mdqr-rows");
  table.setAttribute("aria-label", label);
  const body = el("tbody");
  for (const r of rows) {
    const depth = Math.min((r.name.match(/[.[]/g) || []).length, 6); // nested names are indented
    const tr = el("tr", `kind-${r.kind} depth-${depth}`);
    const name = el("th", "", r.name);
    name.scope = "row";
    name.title = name.textContent; // long names are cut with an ellipsis
    const value = el("td", "", r.kind === "null" ? "null" : r.text);
    value.title = r.kind; // number, string, boolean, null, list or map
    tr.append(name, value);
    body.append(tr);
  }
  table.append(body);
  return table;
}

/** Declared values (F16): from a snapshot (with where and when) or typed by the user. */
function declaredTable(declared) {
  const table = el("table", "mdqr-rows mdqr-declared");
  table.setAttribute("aria-label", "Declared values");
  const body = el("tbody");
  for (const d of declared) {
    const tr = el("tr", `kind-${d.type}`);
    const name = el("th", "", d.name);
    name.scope = "row";
    name.title = name.textContent; // long names are cut with an ellipsis
    const value = el("td", "", d.unit ? `${d.text} ${d.unit}` : d.text);
    const origin = d.source ? `${d.source}, retrieved ${d.retrieved_at}` : "typed in Inputs";
    value.title = `${d.type} · ${origin}`;
    const note = el("div", "origin", d.source ? `snapshot ${d.retrieved_at}` : "input");
    value.append(note);
    tr.append(name, value);
    body.append(tr);
  }
  table.append(body);
  return table;
}

/** The form for host-supplied variables. `values`: what the user typed so far ({name: text}).
 *  `onApply(values)` is called with every field's text when the form is submitted. */
function inputsForm(inputs, values, onApply, missing = []) {
  const form = el("form", "mdqr-inputs");
  form.noValidate = true; // the server checks the values and reports problems in the problems list
  for (const spec of inputs) {
    const id = `mdqr-input-${spec.name}`;
    const label = el("label", "", spec.name);
    label.htmlFor = id;
    const hint = el("span", "type", spec.unit ? `${spec.type}, ${spec.unit}` : spec.type);
    label.append(" ", hint);
    let field;
    if (spec.type === "boolean") {
      field = el("select");
      for (const [v, t] of [["", "(not set)"], ["true", "true"], ["false", "false"]]) {
        const o = el("option", "", t);
        o.value = v;
        field.append(o);
      }
    } else {
      field = el("input");
      field.type = spec.type === "date" ? "date" : "text";
      if (spec.type === "number") {
        field.inputMode = "decimal";
        field.placeholder = "e.g. 12.5";
      }
      field.autocomplete = "off";
      field.spellcheck = false;
    }
    field.id = id;
    field.name = spec.name;
    field.value = values[spec.name] ?? spec.value ?? "";
    if (missing.includes(spec.name)) {
      field.classList.add("missing"); // R4.8: the document waits for this one
      field.setAttribute("aria-invalid", "true");
      label.classList.add("missing");
    }
    form.append(label, field);
  }
  const apply = el("button", "", "Apply");
  apply.type = "submit";
  form.append(apply);
  form.addEventListener("submit", (e) => {
    e.preventDefault();
    const next = {};
    for (const spec of inputs) next[spec.name] = form.elements.namedItem(spec.name).value;
    onApply(next);
  });
  return form;
}

/** "rate 1.0912 EUR→USD · ECB reference · observed 2026-12-11T16:00:00+01:00 · ecb-2026-12-11" */
function provenance(o) {
  const parts = [`rate ${o.rate} ${o.from_currency}→${o.to_currency}`, [o.provider, o.market].filter(Boolean).join(" "),
    `observed ${o.observed_at}`];
  if (o.id) parts.push(o.id);
  return el("div", "fx", parts.join(" · "));
}

/** One calc result: name, exact value and unit (with its catalogue name), FX provenance if it converted money. */
function resultRow(r, catalogue) {
  const tr = el("tr", `calc-${r.type}`);
  const name = el("th", "", r.name);
  name.scope = "row";
  name.title = r.name;
  const value = el("td");
  const symbol = r.unit || r.currency;
  if (symbol && r.display === `${r.value} ${symbol}`) {
    value.append(el("span", "num", r.value), " ");
    const unit = el("abbr", "unit", symbol);
    unit.title = r.unit
      ? `${r.unit_name || r.unit} (MDQ unit catalogue ${catalogue})`
      : `${r.currency} (ISO 4217 currency)`;
    value.append(unit);
  } else {
    value.append(el("span", "num", r.display)); // mdq's own rendering when it is not "value unit"
  }
  if (r.unit_name) value.append(el("div", "unit-name", r.unit_name));
  for (const o of r.observations) value.append(provenance(o));
  value.title = r.type === "decimal" ? "number" : r.type;
  tr.append(name, value);
  return tr;
}

/** Calc blocks (F11-F15) with their results, and the unit catalogue version mdq evaluated with. */
function calcBlocks(blocks, catalogue, onOpenSource) {
  const parts = blocks.map((b) => {
    const box = el("div", "mdqr-calc-block");
    const where = el("button", "where", `${b.path}:${b.line}`);
    where.type = "button";
    where.title = "Show this calc block in the source";
    where.addEventListener("click", () => onOpenSource(b.path, b.line));
    const table = el("table", "mdqr-rows mdqr-calc");
    table.setAttribute("aria-label", `Calc block at ${b.path} line ${b.line}`);
    const body = el("tbody");
    for (const r of b.results) body.append(resultRow(r, catalogue));
    table.append(body);
    box.append(where, table);
    return box;
  });
  const version = el("p", "mdqr-catalogue", `Units: MDQ unit catalogue ${catalogue}`);
  return [...parts, version];
}

/** The valuation-time picker (R4.4). Currency conversions use the latest exchange-rate observation at or before
 *  this time. `onValuation(time | null)`: null = back to the default (the latest observation). */
function valuationPicker(v, onValuation) {
  const box = el("div", "mdqr-valuation");
  const select = el("select");
  select.setAttribute("aria-label", "Valuation time");
  const latest = el("option", "", v.choices.length ? `Latest observation (${v.choices[v.choices.length - 1]})`
    : "Latest observation (none)");
  latest.value = "";
  select.append(latest);
  for (const t of [...v.choices].reverse()) {
    const o = el("option", "", t);
    o.value = t;
    select.append(o);
  }
  const custom = !v.default && !v.choices.includes(v.value);
  if (custom) {
    const o = el("option", "", `${v.value} (typed)`);
    o.value = v.value;
    select.append(o);
  }
  select.value = v.default ? "" : v.value;
  select.addEventListener("change", () => onValuation(select.value || null));

  const form = el("form", "mdqr-valuation-other");
  const label = el("label", "", "Other time");
  label.htmlFor = "mdqr-valuation-time";
  const field = el("input");
  field.id = "mdqr-valuation-time";
  field.type = "text";
  field.placeholder = "2026-12-01T16:00:00Z";
  field.autocomplete = "off";
  field.spellcheck = false;
  if (custom) field.value = v.value;
  const go = el("button", "", "Use");
  go.type = "submit";
  form.append(label, field, go);
  form.addEventListener("submit", (e) => {
    e.preventDefault();
    onValuation(field.value.trim() || null);
  });

  const used = el("p", "note", v.value
    ? `Converting at ${v.value}${v.default ? " (latest observation)" : ""}.`
    : "No exchange rates: currency conversions cannot be resolved.");
  const count = el("p", "note", `${v.observations} exchange-rate observation${v.observations === 1 ? "" : "s"} `
    + "in .mdq-reader/rates.json");
  box.append(select, form, used, count);
  return box;
}

export function section(title, ...children) {
  const s = el("section", "mdqr-data-section");
  s.append(el("h2", "", title), ...children);
  return s;
}

/** Fill `panel` from a render answer. Returns true if there is anything to show.
 *  `inputValues`: what the user typed for this document; `onApply(values)`: re-render with new inputs. */
export function showData(panel, result, {
  inputValues = {}, onApply = () => {}, onOpenSource = () => {}, onValuation = () => {}, extra = [],
} = {}) {
  const sections = [];
  // `extra`: functions (result) => section | null placed first (R5: the Sources section)
  for (const make of extra) {
    const s = make(result);
    if (s) sections.push(s);
  }
  const v = result.valuation;
  const needsRates = (result.diagnostics || []).some((d) => d.code === "MDQ_SOURCE_UNRESOLVED"
    && d.hint && d.hint.includes("valuation time"));
  const inputs = result.inputs || [];
  if (inputs.length) sections.push(section("Inputs", inputsForm(inputs, inputValues, onApply, result.needs_inputs || [])));
  if (v && (v.observations > 0 || needsRates)) sections.push(section("Valuation", valuationPicker(v, onValuation)));
  const data = result.data;
  if (data) {
    const rows = [...data.document.map((r) => ({ ...r, name: `document.${r.name}` })), ...data.variables];
    if (rows.length) {
      const parts = [rowsTable(rows, "Variables")];
      if (data.truncated) parts.push(el("p", "note", "Too many values: only the first ones are listed."));
      sections.push(section("Variables", ...parts));
    }
    if (data.declared.length) sections.push(section("Declared values", declaredTable(data.declared)));
    if (data.calc.length) {
      sections.push(section("Calculations", ...calcBlocks(data.calc, data.unit_catalogue, onOpenSource)));
    }
  }
  panel.replaceChildren(...sections);
  return sections.length > 0;
}
