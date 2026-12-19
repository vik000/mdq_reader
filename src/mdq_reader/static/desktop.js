import { projects } from "./api.js";

// Asking the desktop app for something (R9.3, R10.4). The page has no native API (R7): it navigates to
// `/_desktop/...` on its own server, and the app takes that navigation before it loads, so the page stays where it
// is. Only call this when the server said the page runs in the app; in a plain browser it would leave the page.
export function askDesktop(request, params = {}) {
  const query = new URLSearchParams(params).toString();
  window.location.assign(`/_desktop/${request}${query ? `?${query}` : ""}`);
}


let inApp = null;

/** R20.7: true if the page runs in the desktop app (asked once; the server knows). */
export function inDesktopApp() {
  inApp ??= projects().then((r) => r.can_switch === true, () => false);
  return inApp;
}
