// R10.2: picks the page's colours before the first paint. A classic script (not a module) in <head>, so it runs
// before anything is drawn. The server writes the user's choice into <html data-theme-choice="...">; this file
// turns it into data-theme="light" | "dark" (theme.css) and keeps "system" in step with the computer.
(function () {
  const root = document.documentElement;
  const dark = window.matchMedia("(prefers-color-scheme: dark)");
  function apply() {
    const choice = root.dataset.themeChoice || "system";
    root.dataset.theme = choice === "light" || choice === "dark" ? choice : dark.matches ? "dark" : "light";
    root.dispatchEvent(new CustomEvent("mdqr-theme", { detail: root.dataset.theme }));
  }
  apply();
  dark.addEventListener("change", apply); // System: follows the computer live
  // Other code changes the choice by setting data-theme-choice; apply it then.
  new MutationObserver(apply).observe(root, { attributes: true, attributeFilter: ["data-theme-choice"] });
})();
