// R13.4 Watch files: every INTERVAL ms, ask for the hashes of the files the shown document was compiled from (and
// the file in the editor), and report the ones that changed on disk since the last answer. Polling keeps it simple
// and the same in a browser and in the desktop app: no file-system events, no extra connection.
import { fingerprints } from "./api.js";

const INTERVAL = 1500; // ms
const MAX_PATHS = 200; // as many as the server answers at once

/** `onChange({path: sha256 | null})` gets the files that changed (null: gone). Returns {watch(paths), expect(path,
 *  sha256), check(), hold()}: `watch({path: sha256})` sets the files to follow, `expect` records a change the page made itself (a save), so
 *  it is not reported, `check` asks now. */
export function initWatch({ onChange, interval = INTERVAL }) {
  let paths = [];
  let known = new Map(); // path -> the hash last seen (null: missing)
  let busy = false;
  let held = 0; // R14.7: > 0 while the page itself writes (a save): changes seen then are its own
  let era = 0; // bumped when a hold starts: an answer asked for before it is not trusted

  /** Follow the files in `files` ({path: sha256 | null | undefined}); a given hash is the file as the page
   *  showed it (a change after it is reported), undefined: whatever the next answer says. */
  function watch(files) {
    paths = Object.keys(files).slice(0, MAX_PATHS);
    known = new Map([...known].filter(([p]) => paths.includes(p)));
    for (const p of paths) if (files[p] !== undefined) known.set(p, files[p]);
  }

  async function check() {
    if (busy || held || document.hidden || !paths.length) return;
    busy = true;
    const asked = paths;
    const started = era;
    try {
      const { fingerprints: now } = await fingerprints(asked);
      if (held || started !== era) return; // a save started meanwhile: this answer may show it half done
      const changed = {};
      for (const p of asked) {
        const sha = now[p] ?? null;
        if (known.has(p) && known.get(p) !== sha) changed[p] = sha;
        if (paths.includes(p)) known.set(p, sha); // not if the page moved on meanwhile
      }
      if (Object.keys(changed).length) onChange(changed);
    } catch {
      // the server is busy or gone: ask again next time
    } finally {
      busy = false;
    }
  }

  setInterval(check, interval);
  document.addEventListener("visibilitychange", check);
  return {
    watch,
    expect: (path, sha256) => { if (paths.includes(path)) known.set(path, sha256); },
    check,
    /** R14.7: stop reporting changes until the returned function is called (around the page's own save, which
     *  can take seconds for an encrypted package); then `expect` records the result. */
    hold() {
      held += 1;
      era += 1;
      let done = false;
      return () => { if (!done) { done = true; held -= 1; } };
    },
  };
}
