// The ONLY module that talks to the backend. Under Tauri (R7) these functions call `invoke` instead of `fetch`;
// nothing else in the frontend changes.

const TOKEN_HEADER = "X-MDQ-Token";
const STORAGE_KEY = "mdq-reader-token";

// The launcher opens http://127.0.0.1:PORT/#t=TOKEN. A URL fragment is never sent to the server, so the token
// stays out of server logs. We keep it for this tab only and remove it from the address bar.
function readToken() {
  const match = /(?:^#|&)t=([A-Za-z0-9_-]+)/.exec(window.location.hash);
  if (match) {
    sessionStorage.setItem(STORAGE_KEY, match[1]);
    history.replaceState(null, "", window.location.pathname + window.location.search);
    return match[1];
  }
  return sessionStorage.getItem(STORAGE_KEY);
}

const token = readToken();

export class ApiError extends Error {
  constructor(status, code, message, current = null) {
    super(message);
    this.status = status;
    this.code = code;
    this.current = current; // R12.2: a 409 says which hash the file has now
  }
}

async function call(method, path, body) {
  if (!token) {
    throw new ApiError(401, "MDQ_READER_BAD_TOKEN", "No token: open the address printed by mdq-reader serve.");
  }
  const response = await fetch(path, {
    method,
    headers: { [TOKEN_HEADER]: token, "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
    cache: "no-store",
  });
  const data = await response.json().catch(() => null);
  if (!response.ok) {
    const err = (data && data.error) || {};
    throw new ApiError(response.status, err.code || "HTTP_" + response.status, err.message || response.statusText);
  }
  if (data === null && response.status !== 204) {
    // R16.8: the answer was cut off (WebKit stops reading it when the page reloads): an error, never a null answer
    throw new ApiError(response.status, "MDQ_READER_NO_ANSWER", "The answer was cut off: reload to try again.");
  }
  return data;
}

/** Compile and render a document. `path` is root-relative; null = the document the server was launched with
 *  (the response's path is null when a folder without an index document was opened). `mode`: "rich" (MDQ's rich
 *  constructs) or "plain" (mdq's plain-Markdown fallbacks).
 *  `options` (R4): `inputs` {name: text} for the document's host-supplied variables, `valuation` (a time like
 *  2026-12-01T16:00:00Z, or null for the latest exchange-rate observation), `showCalc` (keep calc blocks' source).
 *  Resolves to {path, html, diagnostics: [{code, message, path, line, column, severity, hint}], mode, rich_profile,
 *  data, inputs, valuation, unit_catalogue, show_calc}. Every number in `data` is decimal text. */
export function renderDocument(path = null, mode = "rich", { inputs = {}, valuation = null, showCalc = false,
  version = null, drafts = null } = {}) {
  const body = { mode, inputs, show_calc: showCalc };
  if (path !== null) body.path = path;
  if (valuation !== null) body.valuation = valuation;
  if (version !== null) body.version = version; // R12.3: an older version ("original", "v0001"), read-only
  if (drafts !== null) body.drafts = drafts; // R13.2: unsaved editor text {path: text}, compiled instead of the files
  return call("POST", "/api/render", body);
}

/** The text of a document or data file under the root, for the source view.
 *  Resolves to {path, text, truncated, diagnostics, sha256, editable, read_only_reason, save_warning}; `sha256` is the whole
 *  file's hash for saveFile (null if it cannot be saved on its own); `text` is null (and diagnostics say why) if it
 *  can't be shown; R13.1: `editable` is false (and `read_only_reason` says why) unless `text` is the file exactly. */
export function source(path) {
  return call("POST", "/api/source", { path });
}

/** R15.1: the block surface of `text` (the editor's text of the file `path`), rendered in `mode` ("rich" or "plain").
 *  Resolves to {path, blocks: [{id, kind, start_line, end_line, start, end, parent, name, attrs, source, html}],
 *  problem: diagnostic | null}. Lines are 1-based and inclusive; offsets count code points. */
export function blocks(path, text, mode = "rich") {
  return call("POST", "/api/blocks", { path, text, mode });
}

/** R17.5: the bibliography entries document `path` can cite (its unsaved `text` counts when given). Resolves to
 *  {path, entries: [{key, type, authors: [[family, given]], et_al, year, title, container, label}], problem}. */
/** R18.1/R18.2: the document's front matter, read by mdq, or (with `op` "set", "remove" or "rename") changed ONE key
 *  at a time by mdq's front-matter editor. `text`: the editor's text (null = the file on disk; changes need it).
 *  `key`: the path of mapping keys (["variables", "price", "unit"]). Nothing is written. Resolves to {path, kind,
 *  text, changed, metadata, problem, sources: [{name, type, unit, kind, url, format, select, named, arguments,
 *  resolved_url, host, here}], sources_problem, sources_saved_only}. */
export function metadata(path, text = null, op = "read", key = [], { value = null, newName = null, number = false } = {}) {
  const body = { path, op, key };
  if (text !== null) body.text = text;
  if (op === "set") body.value = value;
  if (number) body.number = true; // R19.1: `value` is decimal text ("2.5") written as a YAML number
  if (newName !== null) body.new_name = newName;
  return call("POST", "/api/metadata", body);
}

/** R18.3: would removing the sourced variable `name` break the document? Resolves to {used: true|false|null,
 *  message} (null: mdq cannot tell). */
export function sourceUse(path, name, text, inputs = {}) {
  return call("POST", "/api/sources/use", { path, name, text, inputs });
}

/** R18.4: fetch one sourced value now, to show it (never recorded). Resolves to {ok, refused, value, type, unit,
 *  retrieved_at, host, diagnostic, saved_only}. */
export function testSource(path, name, text = null) {
  const body = { path, name };
  if (text !== null) body.text = text;
  return call("POST", "/api/sources/test", body);
}

/** R19.3: every use of a variable in `text` (the editor's text of document `path`), listed by mdq. Resolves to
 *  {path, uses: [{kind, name, start, end, line, column}], problem}. */
export function variableUses(path, text) {
  return call("POST", "/api/variables/uses", { path, text });
}

/** R19.3: `text` with the variable `name` renamed `newName` (with `everywhere`, every use too). Nothing is written.
 *  Resolves to {path, text, changed, problem}. */
export function renameVariable(path, text, name, newName, everywhere = true) {
  return call("POST", "/api/variables/rename", { path, text, name, new_name: newName, everywhere });
}

/** R19.5: mdq's unit catalogue: {version, units: [{symbol, name, category}]}. Asked once per page. */
let unitsAnswer = null;
export function units() {
  unitsAnswer ??= call("GET", "/api/units").catch((err) => {
    unitsAnswer = null; // asked again next time
    throw err;
  });
  return unitsAnswer;
}

export function bibliography(path, text = null) {
  return call("POST", "/api/bibliography", { path, text });
}

/** R17.6: the headings of document `path` and the exact text (and HTML) of the section under `heading` (null: the
 *  whole document). Resolves to {path, heading, headings: [{level, title, anchor, line}], text, html, problem}. */
export function embedded(path, heading = null, text = null) {
  return call("POST", "/api/embed", text === null ? { path, heading } : { path, heading, text }); // R17.13: draft
}

async function send(path, body, method = "POST") {
  if (!token) {
    throw new ApiError(401, "MDQ_READER_BAD_TOKEN", "No token: open the address printed by mdq-reader serve.");
  }
  const response = await fetch(path, {
    method,
    headers: { [TOKEN_HEADER]: token, "Content-Type": "application/octet-stream" },
    body,
    cache: "no-store",
  });
  const data = await response.json().catch(() => null);
  if (!response.ok) {
    const err = (data && data.error) || {};
    throw new ApiError(response.status, err.code || "HTTP_" + response.status, err.message || response.statusText,
      err.current || null);
  }
  return data;
}

/** R12.2: save `content` (text, a Blob or bytes) as the new content of root-relative `path`. `base` is the
 *  sha256 the page loaded (from source()); if the file changed on disk since, rejects with ApiError status 409
 *  and `current` (its hash now), and nothing is written. Resolves to {path, sha256, version: {id, label, at, size,
 *  sha256, note}}. Every save is a new version; the first one keeps the original. */
export function saveFile(path, content, base, note = "") {
  const q = `path=${encodeURIComponent(path)}&base=${encodeURIComponent(base)}&note=${encodeURIComponent(note)}`;
  return send(`/api/file?${q}`, content, "PUT");
}

/** R13.4: the SHA-256 of each root-relative path's file now (a package member: its package's), or null if it is
 *  missing. Resolves to {fingerprints: {path: sha256 | null}}. */
export function fingerprints(paths) {
  return call("POST", "/api/fingerprints", { paths });
}

/** R13.3: the editor's unsaved text kept for `path`: {path, draft: {base, at, text} | null}. */
export function getDraft(path) {
  return call("GET", `/api/draft?path=${encodeURIComponent(path)}`);
}

/** R13.3: keep `text` as the unsaved text of `path`, edited from the file whose hash is `base`. Never the file. */
export function putDraft(path, text, base) {
  return send(`/api/draft?path=${encodeURIComponent(path)}&base=${encodeURIComponent(base)}`, text, "PUT");
}

/** R13.3: forget the unsaved text of `path`. Resolves to {path, deleted}. */
export function deleteDraft(path) {
  return call("DELETE", `/api/draft?path=${encodeURIComponent(path)}`);
}

/** R12.3: the versions of the file the document `path` is saved in (itself, or its whole package):
 *  {path, file, package, current: {sha256, size} | null, changed_outside, problem, versions: [{id, label, at, size,
 *  sha256, note}]}, newest first, the Original last. */
export function versions(path) {
  return call("GET", `/api/versions?path=${encodeURIComponent(path)}`);
}

/** R12.4: what changed from version `a` to `b` ("current", "original", "v0001", ...) of the file `path` is saved
 *  in: {file, a: {id, label}, b: {id, label}, identical, truncated, files: [{name, status, lines: [{op, text}]}]},
 *  `op` " " (same), "-" (only in a), "+" (only in b) or "@" (a new part); status same | changed | added | removed
 *  | binary. */
export function compareVersions(path, a, b) {
  return call("POST", "/api/versions/compare", { path, a, b });
}

/** R14.5: encrypt the history of the package `path` is in with its own passphrase. `base`: the package's hash from
 *  versions() (409 if it changed). Resolves to {path, sha256, members}. */
export function encryptHistory(path, passphrase, base) {
  return call("POST", "/api/packages/history/encrypt", { path, passphrase, base });
}

/** R14.5: give the passphrase of the package's encrypted history (kept in the server's memory only). */
export function unlockHistory(path, passphrase) {
  return call("POST", "/api/packages/history/unlock", { path, passphrase });
}

/** R14.3: write a copy of the package `path` is in, without its history, beside it. Resolves to {path, renamed}. */
export function sharePackage(path) {
  return call("POST", "/api/packages/share", { path });
}

/** R12.5: write version `version` of the file `path` is saved in back as a NEW version. `base`: the file's sha256
 *  from versions() (409 with `current` if it changed since). Resolves to {path, file, sha256, version}. */
export function restoreVersion(path, version, base) {
  return call("POST", "/api/versions/restore", { path, version, base });
}

function query(folder, name) {
  return `folder=${encodeURIComponent(folder)}&name=${encodeURIComponent(name)}`;
}

/** Copy one dropped file (a File or Blob) into root-relative `folder` ("" = the project's top) as `name` (R9.5).
 *  Never overwrites: resolves to {path, renamed}, where `path` is where the copy really went ("notes 2.md"). */
export function copyFile(folder, name, file) {
  return send(`/api/files?${query(folder, name)}`, file);
}

/** Create a dropped folder `name` in `folder` (R9.5); resolves to {path, renamed}. Copy its files into `path`. */
export function copyFolder(folder, name) {
  return send(`/api/folders?${query(folder, name)}`, undefined);
}

/** The project's files and folders (R9.2, every file): {root, entries: [{path, kind}], truncated}, with kind
 *  "dir" | "doc" | "package" | "data" | "image" | "other". Entries are depth-first, so a folder comes right before
 *  its contents. */
export function tree() {
  return call("GET", "/api/tree?all=true");
}

/** The theme choice (R10.2): {theme: "system" | "light" | "dark", stored}. */
export function appearance() {
  return call("GET", "/api/appearance");
}

/** Save the theme choice; resolves like appearance(). */
export function saveAppearance(theme) {
  return call("PUT", "/api/appearance", { theme });
}

/** The user's network settings (R5.1): {network: "off" | "on", trusted_hosts: [...], timeout, max_bytes,
 *  limits: {timeout, max_bytes} (what mdq really applies), stored, saved, diagnostics}. */
export function settings() {
  return call("GET", "/api/settings");
}

/** Save the settings; resolves to the same shape as settings(), with `saved` false and a diagnostic if mdq
 *  refused a value (nothing is saved then). */
export function saveSettings({ network, trusted_hosts, timeout, max_bytes }) {
  return call("PUT", "/api/settings", { network, trusted_hosts, timeout, max_bytes });
}

/** Approve (`allow` true) or withdraw (false) a document's network request (R5.3). The server decides which hosts
 *  an approval covers (the ones the document's sources use). Resolves to {path, changed, permission}. */
export function setPermission(path, allow) {
  return call("POST", "/api/permission", { path, allow });
}

/** Fetch and record an approved document's network values (R5.4): the only call that uses the network.
 *  Resolves to {path, refreshed, snapshot, fetched: [{name, host, ok, code}], diagnostics, permission}. */
export function refresh(path) {
  return call("POST", "/api/refresh", { path });
}

/** The user's audit log, newest first (R5.5): {records: [{at, event, document?, ...}], stored}. */
export function auditLog(limit = 200) {
  return call("GET", `/api/audit?limit=${encodeURIComponent(String(limit))}`);
}

/** Withdraw an approval listed in the settings (`grants[].key`). Resolves to {changed, settings}. */
export function revoke(key) {
  return call("POST", "/api/revoke", { document: key });
}

/** Unlock an encrypted package (R6.4) with `{passphrase}` or `{identity}` (age identity text). `path` is the package
 *  or any document in it. The key stays in the server's memory only. Resolves to {path, unlocked, diagnostics}. */
export function unlockPackage(path, { passphrase = null, identity = null }) {
  const body = { path };
  if (passphrase !== null) body.passphrase = passphrase;
  if (identity !== null) body.identity = identity;
  return call("POST", "/api/unlock", body);
}

/** R6.8: the package `path` is (or is in): {path, package: {path, state, encrypted, manifest,
 *  files: [{name, kind, size}], ...} | null}. A locked or broken package lists no files. */
export function packageInfo(path) {
  return call("POST", "/api/package", { path });
}

/** R6.9: add the new file `name` to the package `path` (or the package it is in). Resolves to {path, package}: the
 *  new file's path and the package's new view; 409 if the name is taken. */
export function newMember(path, name) {
  return call("POST", "/api/packages/members", { path, name });
}

/** Forget an encrypted package's key and its decrypted contents. Resolves to {path, locked}. */
export function lockPackage(path) {
  return call("POST", "/api/lock", { path });
}

/** {ok, version, entry, rich_profile, unit_catalogue} */
export function health() {
  return call("GET", "/api/health");
}

/** R9.3: the user's project folders, the shown one first: {projects: [{name, path, where, current, missing}],
 *  can_switch} (can_switch: the page runs in the desktop app, which can open another project). */
/** R13.6: create document `name` (.mdq added when it has neither .mdq nor .md) in root-relative `folder` ("" = the
 *  project's top), with a title to start from. Never overwrites: a taken name is ApiError 409. Resolves to {path}. */
export function newDocument(folder, name, kind = "page") {
  // R20.4: kind "package" makes a new .mdq package (manifest.yaml + document.md) instead of a plain page
  return call("POST", `/api/documents?${query(folder, name)}${kind === "package" ? "&kind=package" : ""}`);
}

/** R20.5: rename the file or folder `path` to `name` (same folder); its versions and draft follow it. A taken name
 *  is ApiError 409. Resolves to {path, kind, history_kept}. */
export function renameEntry(path, name) {
  return call("POST", "/api/files/rename", { path, name });
}

/** R20.6: the links a move of `path` into `folder` would break: {links: [{document, written, target}], complete}. */
export function moveCheck(path, folder) {
  return call("POST", "/api/files/move-check", { path, folder });
}

/** R20.6: move the file or folder `path` into `folder` ("" = the top). A taken name is ApiError 409. {path, kind} */
export function moveEntry(path, folder) {
  return call("POST", "/api/files/move", { path, folder });
}

/** R20.7: move the file or folder `path` to the system Trash. Resolves to {path, kind}. */
export function trashEntry(path) {
  return call("POST", "/api/files/trash", { path });
}

/** R20.5: copy the file or folder `path` beside itself as "name copy". Resolves to {path, kind}. */
export function duplicateEntry(path) {
  return call("POST", "/api/files/duplicate", { path });
}

/** R20.4: New folder `name` in `folder`; a taken name is ApiError 409 (unlike a dropped folder). {path, renamed} */
export function newFolder(folder, name) {
  return call("POST", `/api/folders?${query(folder, name)}&exact=true`);
}

/** R13.6: the project's documents changed most recently: {documents: [{path, changed}]}, newest first. */
export function recentDocuments() {
  return call("GET", "/api/recent-documents");
}

export function projects() {
  return call("GET", "/api/projects");
}
