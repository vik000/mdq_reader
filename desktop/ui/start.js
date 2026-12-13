// The start window (R7.3). This is the ONLY page allowed to call the app's commands (capabilities/start.json);
// the document windows show the reader's own page, which never calls the app.
const invoke = window.__TAURI__.core.invoke;
document.getElementById("open-file").addEventListener("click", () => invoke("open_file"));
document.getElementById("open-folder").addEventListener("click", () => invoke("open_folder"));
