// Encrypted packages (R6.4): the Package section asks for the key of a locked `.mdq.age` and can forget it again.
// The key goes to the local server once and is kept there in memory only; this page keeps no copy (the fields are
// emptied after each try) and never puts it in storage. Text only: nothing here is parsed as HTML.
import { lockPackage, unlockPackage } from "./api.js";
import { el } from "./data.js";
import { addPackageControls } from "./package.js";

let changed = () => {};

/** `onChanged()`: render the open document again after a package was unlocked or locked. */
export function initUnlock({ onChanged }) {
  changed = onChanged;
}

function unlockForm(pkg) {
  const form = el("form", "mdqr-unlock");
  form.noValidate = true;
  form.autocomplete = "off";
  const intro = el("p", "", "This package is encrypted. Give its passphrase, or paste an age identity "
    + "(AGE-SECRET-KEY-1…). The key stays in this reader's memory until you lock the package or stop the reader.");
  const passLabel = el("label", "", "Passphrase");
  const pass = el("input");
  pass.type = "password";
  pass.name = "passphrase";
  pass.autocomplete = "off";
  pass.className = "passphrase";
  passLabel.append(pass);
  const idLabel = el("label", "", "or age identity");
  const identity = el("textarea");
  identity.name = "identity";
  identity.rows = 2;
  identity.spellcheck = false;
  identity.autocomplete = "off";
  identity.className = "identity";
  idLabel.append(identity);
  const note = el("p", "note mdqr-unlock-note");
  note.setAttribute("role", "status");
  const submit = el("button", "", "Unlock");
  submit.type = "submit";
  form.append(intro, passLabel, idLabel, submit, note);
  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    const key = pass.value !== "" ? { passphrase: pass.value } : { identity: identity.value };
    pass.value = "";
    identity.value = "";
    if (key.identity === "") {
      note.textContent = "Type the passphrase or paste an identity first.";
      return;
    }
    note.textContent = "Unlocking…";
    submit.disabled = true;
    try {
      const r = await unlockPackage(pkg.path, key);
      if (r.unlocked) {
        await changed();
        return;
      }
      const d = r.diagnostics[0];
      note.textContent = d ? `Not unlocked: ${d.message}${d.hint ? ` ${d.hint}` : ""}` : "Not unlocked.";
    } catch (err) {
      note.textContent = `Not unlocked: ${err.message}`;
    }
    submit.disabled = false;
  });
  return form;
}

function lockBox(pkg) {
  const box = el("div", "mdqr-lock");
  const how = pkg.key === "identity" ? "an age identity" : "a passphrase";
  const b = el("button", "", "Lock");
  b.type = "button";
  b.title = "Forget the key and the decrypted contents";
  b.addEventListener("click", async () => {
    b.disabled = true;
    try {
      await lockPackage(pkg.path);
    } finally {
      await changed();
    }
  });
  box.append(el("p", "note", `Unlocked with ${how} for this session.`), b);
  return box;
}

addPackageControls((pkg, parts) => {
  if (pkg.state === "locked") parts.push(unlockForm(pkg));
  else if (pkg.state === "open" && pkg.encrypted && pkg.key) parts.push(lockBox(pkg));
});
