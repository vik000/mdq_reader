//! The MDQ Studio desktop app (R7.3; named MDQ Reader until R14.13): a thin native shell around the reader's web page.
//!
//! What the shell does, and nothing more:
//! - shows a small start window ("Open file…", "Open folder…"), or opens the path given on the command line;
//! - for each opened file or folder, starts one sidecar (the Python server, see `sidecar.rs`) and opens a window
//!   on the address it gives;
//! - stops that sidecar when its window closes, and every sidecar when the app quits.
//!
//! The document windows show the same page as the browser and get NO native API: no Tauri commands are allowed
//! from them (only the start window may call `open_file` / `open_folder`, see capabilities/start.json). The page
//! never knows it runs on the desktop, so the same page can later be served by a hosted web app.
//!
//! Rust notes for a Python developer:
//! - `#[tauri::command] fn open_file(...)` is a function the start page can call from JavaScript
//!   (`invoke("open_file")`), like a FastAPI route but in-process.
//! - `Mutex<HashMap<..>>` is a dict protected by a lock, because windows close on other threads.
//! - `move |...| { ... }` is a closure (a lambda) that takes ownership of what it uses.

mod appdir;
mod appearance;
mod links;
mod recent;
mod session;
mod sidecar;
mod store;

use std::collections::HashMap;
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicUsize, Ordering};
use std::sync::Mutex;
use std::time::{Duration, Instant};

use serde::Serialize;
use tauri::menu::{CheckMenuItem, Menu, MenuItem, PredefinedMenuItem, Submenu};
use tauri::webview::NewWindowResponse;
use tauri::{AppHandle, DragDropEvent, Manager, RunEvent, Url, WebviewUrl, WebviewWindowBuilder, WindowEvent, Wry};
use tauri_plugin_dialog::{DialogExt, MessageDialogKind};

pub use appdir::{app_dir, APP_ID};
pub use links::{classify, LinkAction};
pub use recent::{Entry, Kind, Recent};
pub use sidecar::{parse_line, Program, Ready, Sidecar, PROTOCOL, STARTUP_TIMEOUT};

const START: &str = "start";

/// One running sidecar per document window, keyed by the window's label ("doc-1", "doc-2", ...).
#[derive(Default)]
struct Sidecars(Mutex<HashMap<String, Sidecar>>);

/// R8.2: the recent files list, shared by the menu, the start window and every opened window.
struct RecentState(Mutex<Recent>);

/// R8.2: the File > Open Recent submenu, kept so it can be refilled when the list changes.
struct RecentMenu(Submenu<Wry>);

/// R8.5: what each document window opened (its label -> the real path), for session.json.
#[derive(Default)]
struct Opened(Mutex<HashMap<String, PathBuf>>);

/// R8.5: when session.json was last written because a window moved or was resized (to write at most once a second).
struct LastMove(Mutex<Instant>);

/// R11.3: each document window's server address (its label -> origin). A window that switches project (in this
/// window) gets a new server, so its origin changes; the navigation checks read it from here.
#[derive(Default)]
struct Origins(Mutex<HashMap<String, Url>>);

/// The address a window's pages come from (`None` once the window is gone).
fn origin_of(app: &AppHandle, label: &str) -> Option<Url> {
    app.state::<Origins>().0.lock().unwrap().get(label).cloned()
}

/// R10.4: the Appearance last given to the app (`None` before the first time).
#[derive(Default)]
struct Applied(Mutex<Option<appearance::Choice>>);

static NEXT_WINDOW: AtomicUsize = AtomicUsize::new(1);

/// Document extensions offered by the Open dialog (`.age` = encrypted packages, `report.mdq.age`).
const DOCUMENT_EXTENSIONS: &[&str] = &["mdq", "md", "markdown", "age"];

fn resource_dir(app: &AppHandle) -> Option<PathBuf> {
    app.path().resource_dir().ok()
}

/// Open a file or folder in a new window. Starting the sidecar takes a moment, so it runs on its own thread and
/// the window appears when the server is ready. Problems are shown in a native message box.
fn open_path(app: &AppHandle, path: PathBuf) {
    open_window(app, path, None);
}

/// `open_path`, or (R8.5) reopen a window from the last session: `restore` gives its size, position and document.
fn open_window(app: &AppHandle, path: PathBuf, restore: Option<session::Window>) {
    let app = app.clone();
    std::thread::spawn(move || {
        let started = Program::choose(resource_dir(&app).as_deref())
            .and_then(|program| Sidecar::start(&program, &path, STARTUP_TIMEOUT));
        match started {
            Ok(sidecar) => {
                if let Err(e) = show_document(&app, &path, sidecar, restore.as_ref()) {
                    error_box(&app, &format!("Cannot open a window for {}: {e}", path.display()));
                }
            }
            Err(e) => error_box(&app, &format!("Cannot open {}:\n\n{e}", path.display())),
        }
    });
}

fn show_document(app: &AppHandle, path: &Path, sidecar: Sidecar, restore: Option<&session::Window>) -> Result<(), String> {
    let label = format!("doc-{}", NEXT_WINDOW.fetch_add(1, Ordering::SeqCst));
    let ready: tauri::Url = sidecar.ready.url.parse().map_err(|e| format!("{e}"))?;
    // R8.5: a reopened window comes back on the document it was showing (`/?doc=`, R8.4).
    let url = session::address(&ready, restore.and_then(|w| w.document.as_deref()));
    let title = path.file_name().map(|n| n.to_string_lossy().into_owned()).unwrap_or_else(|| "MDQ Studio".into());
    // Keep the sidecar BEFORE the window exists, so closing the window always finds (and stops) it.
    app.state::<Sidecars>().0.lock().unwrap().insert(label.clone(), sidecar);
    let real = std::fs::canonicalize(path).unwrap_or_else(|_| path.to_path_buf());
    app.state::<Opened>().0.lock().unwrap().insert(label.clone(), real);
    app.state::<Origins>().0.lock().unwrap().insert(label.clone(), url.clone());
    let (label_for_nav, label_for_new) = (label.clone(), label.clone());
    let (app_for_nav, app_for_new) = (app.clone(), app.clone());
    let (width, height) = restore.map_or((session::DEFAULT_WIDTH, session::DEFAULT_HEIGHT), |w| (w.width, w.height));
    let mut builder = WebviewWindowBuilder::new(app, &label, WebviewUrl::External(url))
        .title(format!("{title} · MDQ Studio"))
        .inner_size(width, height)
        .min_inner_size(session::MIN_WIDTH, session::MIN_HEIGHT)
        // R9.5: files dropped on a document window go to the page (its Explorer copies them into the project),
        // not to the shell. Without this, Tauri takes the drop itself and the page never sees it. The start
        // window keeps the shell's handler (R9.4: a drop there opens the files).
        .disable_drag_drop_handler();
    if let Some((x, y)) = restore.and_then(|w| on_screen(app, w)) {
        builder = builder.position(x, y);
    }
    let built = builder
        // R7.4: the window only ever shows its own server's pages; web and mail links go to the system.
        .on_navigation(move |to| follow_link(&app_for_nav, &label_for_nav, to, true))
        .on_new_window(move |to, _features| {
            follow_link(&app_for_new, &label_for_new, &to, false);
            NewWindowResponse::Deny // never a second webview: same-origin pages stay in this window
        })
        // R7.4: the window title follows the page's (e.g. "guides/setup.md · MDQ Studio").
        .on_document_title_changed(|window, title| {
            let _ = window.set_title(&title);
            // R8.5: the title changes when the page shows another document: remember which.
            save_session(window.app_handle(), None);
        })
        .build();
    match built {
        Ok(_) => {
            if restore.is_none() {
                remember(app, path); // a reopened window does not reorder the recent list
            }
            save_session(app, None);
            // The start window has done its job.
            if let Some(start) = app.get_webview_window(START) {
                let _ = start.close();
            }
            Ok(())
        }
        Err(e) => {
            app.state::<Origins>().0.lock().unwrap().remove(&label);
            app.state::<Opened>().0.lock().unwrap().remove(&label);
            app.state::<Sidecars>().0.lock().unwrap().remove(&label); // dropping it stops the server
            Err(e.to_string())
        }
    }
}

/// R8.5: the position to give a reopened window, if it still lands on a screen (a monitor may have gone since).
fn on_screen(app: &AppHandle, window: &session::Window) -> Option<(f64, f64)> {
    let (x, y) = (window.x?, window.y?);
    let monitors = app.available_monitors().ok()?;
    let visible = monitors.iter().any(|m| {
        let scale = m.scale_factor();
        let at = m.position().to_logical::<f64>(scale);
        let size = m.size().to_logical::<f64>(scale);
        // At least the top-left corner of the title bar must be on this monitor.
        x + 40.0 >= at.x && x + 40.0 <= at.x + size.width && y + 10.0 >= at.y && y + 10.0 <= at.y + size.height
    });
    visible.then_some((x, y))
}

/// R8.5: the document windows as they are now, oldest first, without `leaving` (a window being closed).
fn current_windows(app: &AppHandle, leaving: Option<&str>) -> Vec<session::Window> {
    let opened = app.state::<Opened>().0.lock().unwrap().clone();
    let mut windows: Vec<(usize, session::Window)> = Vec::new();
    for (label, window) in app.webview_windows() {
        let Some(path) = opened.get(&label) else { continue };
        if Some(label.as_str()) == leaving {
            continue;
        }
        let number: usize = label.trim_start_matches("doc-").parse().unwrap_or(usize::MAX);
        let scale = window.scale_factor().unwrap_or(1.0);
        let size = window.inner_size().map(|s| s.to_logical::<f64>(scale));
        let position = window.outer_position().map(|p| p.to_logical::<f64>(scale));
        windows.push((
            number,
            session::Window {
                path: path.to_string_lossy().into_owned(),
                document: window.url().ok().as_ref().and_then(session::document_of),
                width: size.as_ref().map_or(session::DEFAULT_WIDTH, |s| s.width),
                height: size.as_ref().map_or(session::DEFAULT_HEIGHT, |s| s.height),
                x: position.as_ref().ok().map(|p| p.x),
                y: position.as_ref().ok().map(|p| p.y),
            },
        ));
    }
    windows.sort_by_key(|(n, _)| *n);
    windows.into_iter().map(|(_, w)| w).collect()
}

/// R8.5: write session.json from the open windows (none if the user turned reopening off).
fn save_session(app: &AppHandle, leaving: Option<&str>) {
    let Some(folder) = app_dir() else { return };
    let windows = if session::load_prefs(&folder).reopen_windows { current_windows(app, leaving) } else { Vec::new() };
    if let Err(e) = session::save(&folder, &windows, false) {
        eprintln!("mdq-reader-app: {e}");
    }
}

/// R8.5, at launch: reopen the last session's windows. Returns whether anything was reopened, and the paths that
/// were not (gone since). R9.10: the caller shows those AFTER its windows exist: a dialog shown while the start
/// window was being built left that window's page laid out at the wrong width on macOS.
fn reopen_windows(app: &AppHandle) -> (bool, Vec<String>) {
    let Some(folder) = app_dir() else { return (false, Vec::new()) };
    if !session::load_prefs(&folder).reopen_windows {
        return (false, Vec::new());
    }
    let plan = session::plan_launch(&folder); // R9.11: gone windows are reported once, then forgotten
    let reopened = !plan.open.is_empty();
    for window in plan.open {
        open_window(app, PathBuf::from(&window.path), Some(window));
    }
    (reopened, plan.skipped)
}

/// R8.5: tell the user which windows of last time were not reopened.
fn report_not_reopened(app: &AppHandle, skipped: &[String]) {
    if skipped.is_empty() {
        return;
    }
    let list = skipped.iter().map(|p| format!("• {p}")).collect::<Vec<_>>().join("\n");
    let app = app.clone();
    // A moment later, once the windows have laid out their pages. `std::thread::spawn` runs the closure on a new
    // thread (like threading.Thread(target=...).start()); `move` hands it its own copy of `app` and `list`.
    std::thread::spawn(move || {
        std::thread::sleep(std::time::Duration::from_millis(1500));
        app.dialog()
            .message(format!("These were open last time but are no longer there, so they were not reopened:\n\n{list}"))
            .title("MDQ Studio")
            .kind(MessageDialogKind::Info)
            .show(|_| {});
    });
}

/// R8.5: File > Reopen Windows at Launch (a check mark). Off also forgets the current session.
fn toggle_reopen(app: &AppHandle) {
    let Some(folder) = app_dir() else { return };
    let mut prefs = session::load_prefs(&folder);
    prefs.reopen_windows = !prefs.reopen_windows;
    if let Err(e) = session::save_prefs(&folder, prefs) {
        eprintln!("mdq-reader-app: {e}");
    }
    if let Some(item) = app.try_state::<ReopenItem>() {
        let _ = item.0.set_checked(prefs.reopen_windows);
    }
    save_session(app, None);
}

/// R8.5: the check mark item, kept to update it.
struct ReopenItem(CheckMenuItem<Wry>);

/// R8.2: put `path` first in the recent list (it just opened) and refresh the menu.
fn remember(app: &AppHandle, path: &Path) {
    if let Err(e) = app.state::<RecentState>().0.lock().unwrap().add(path, recent::now()) {
        eprintln!("mdq-reader-app: {e}");
    }
    refresh_recent_menu(app);
}

/// How a recent entry is shown: its name, and the folder it is in (`~` for the home folder).
#[derive(Serialize)]
struct RecentView {
    path: String,
    name: String,
    folder: String,
    kind: Kind,
    missing: bool,
}

fn recent_view(entry: &Entry) -> RecentView {
    let path = Path::new(&entry.path);
    let name = path.file_name().map(|n| n.to_string_lossy().into_owned()).unwrap_or_else(|| entry.path.clone());
    let mut folder = path.parent().map(|p| p.to_string_lossy().into_owned()).unwrap_or_default();
    if let Some(home) = std::env::var_os("HOME").map(|h| h.to_string_lossy().into_owned()).filter(|h| h.len() > 1) {
        if folder == home || folder.starts_with(&format!("{home}/")) {
            folder = format!("~{}", &folder[home.len()..]);
        }
    }
    RecentView { path: entry.path.clone(), name, folder, kind: entry.kind, missing: entry.missing() }
}

/// Refill File > Open Recent: one item per entry (greyed if the path is missing), then Clear Menu.
/// Item ids are `recent-<index>`; the menu is refilled whenever the list changes, so an index always matches.
fn refresh_recent_menu(app: &AppHandle) {
    let Some(menu) = app.try_state::<RecentMenu>() else { return };
    let submenu = &menu.0;
    if let Ok(items) = submenu.items() {
        for item in items {
            let _ = submenu.remove(&item);
        }
    }
    let views: Vec<RecentView> = app.state::<RecentState>().0.lock().unwrap().entries().iter().map(recent_view).collect();
    for (i, view) in views.iter().enumerate() {
        let label = format!("{}  —  {}", view.name, view.folder);
        if let Ok(item) = MenuItem::with_id(app, format!("recent-{i}"), label, !view.missing, None::<&str>) {
            let _ = submenu.append(&item);
        }
    }
    if let Ok(separator) = PredefinedMenuItem::separator(app) {
        let _ = submenu.append(&separator);
    }
    if let Ok(clear) = MenuItem::with_id(app, "recent-clear", "Clear Menu", !views.is_empty(), None::<&str>) {
        let _ = submenu.append(&clear);
    }
}

/// Open the recent entry `path`, if it is in the list and still exists.
fn open_recent_path(app: &AppHandle, path: &str) {
    let known = app.state::<RecentState>().0.lock().unwrap().find(path).cloned();
    match known {
        Some(entry) if !entry.missing() => open_path(app, PathBuf::from(entry.path)),
        Some(_) => error_box(app, &format!("{path} is no longer there.")),
        None => {}
    }
}

fn on_recent_menu(app: &AppHandle, id: &str) {
    if id == "recent-clear" {
        if let Err(e) = app.state::<RecentState>().0.lock().unwrap().clear() {
            eprintln!("mdq-reader-app: {e}");
        }
        refresh_recent_menu(app);
        return;
    }
    let index = id.strip_prefix("recent-").and_then(|i| i.parse::<usize>().ok());
    let entry = index.and_then(|i| app.state::<RecentState>().0.lock().unwrap().entries().get(i).cloned());
    if let Some(entry) = entry {
        open_recent_path(app, &entry.path);
    }
}

/// R9.3: what the page may ask the app, by navigating to its own server's `/_desktop/...`. `label` is the window
/// that asked. `in=new` opens in a new window; anything else (the default, R11.3) uses the asking window.
/// - `/_desktop/open-project?path=P[&in=new]`: show project folder P, if it is in the recent list (a folder the
///   user opened before): focus its window if one is open, else show it in this window (or a new one);
/// - `/_desktop/open-folder[?in=new]`: the Open Folder dialog, then the same;
/// - `/_desktop/new-project[?in=new]`: R11.3, make a new project folder (a save dialog names it), then the same;
/// - `/_desktop/appearance`: Settings > Appearance changed: apply it to the app (R10.4).
/// - `/_desktop/reveal?path=P`: R20.7, show the project's file or folder P (relative to the window's project) in
///   Finder (Explorer, the file manager), selected;
/// - `/_desktop/open-file?path=P`: R20.3, open the project's file P in its own app, only for kinds of file that
///   cannot run anything (PDF, office documents, pictures, sound, video, plain text): never a program or script.
///
/// Anything else is ignored. The worst a request can do is what the user can do from the File menu.
fn desktop_request(app: &AppHandle, label: &str, url: &Url) {
    let new_window = url.query_pairs().any(|(k, v)| k == "in" && v == "new");
    let target = if new_window { None } else { Some(label.to_string()) };
    match url.path() {
        "/_desktop/open-folder" => pick_folder_for(app, target),
        "/_desktop/new-project" => new_project(app, target),
        // R10.4: the page saved a new Appearance; the shell reads it from the file (never from the request).
        "/_desktop/appearance" => apply_appearance(app),
        "/_desktop/reveal" | "/_desktop/open-file" => {
            let Some(rel) = url.query_pairs().find(|(k, _)| k == "path").map(|(_, v)| v.into_owned()) else { return };
            let Some(file) = project_file(app, label, &rel) else {
                eprintln!("mdq-reader-app: not a file of this window's project: {rel}");
                return;
            };
            let done = if url.path() == "/_desktop/reveal" {
                tauri_plugin_opener::reveal_item_in_dir(&file).map_err(|e| e.to_string())
            } else if opens_safely(&file) {
                tauri_plugin_opener::open_path(&file, None::<&str>).map_err(|e| e.to_string())
            } else {
                Err(format!("not opened (it could run something): {rel}"))
            };
            if let Err(e) = done {
                eprintln!("mdq-reader-app: {e}");
            }
        }
        "/_desktop/open-project" => {
            let Some(path) = url.query_pairs().find(|(k, _)| k == "path").map(|(_, v)| v.into_owned()) else { return };
            let known = app.state::<RecentState>().0.lock().unwrap().find(&path).cloned();
            match known {
                Some(entry) if entry.kind == Kind::Folder => {
                    let open = app.state::<Opened>().0.lock().unwrap().iter()
                        .find(|(_, p)| p.to_string_lossy() == entry.path)
                        .map(|(label, _)| label.clone());
                    match open.and_then(|label| app.get_webview_window(&label)) {
                        Some(window) => {
                            let _ = window.unminimize();
                            let _ = window.set_focus();
                        }
                        None if entry.missing() => error_box(app, &format!("{} is no longer there.", entry.path)),
                        None => show_in(app, PathBuf::from(&entry.path), target),
                    }
                }
                _ => eprintln!("mdq-reader-app: not a known project: {path}"),
            }
        }
        other => eprintln!("mdq-reader-app: unknown request {other}"),
    }
}

/// R20.3, R20.7: the real path of `rel` (a `/`-separated path relative to the project shown in window `label`), if
/// it is an existing file or folder inside that project: no `..`, no hidden part, nothing absolute, and after
/// following links it is still under the project's folder. `None` otherwise.
///
/// Rust note: `?` on an `Option` returns `None` from the function at once when the value is `None`, like an early
/// `return None` in Python.
fn project_file(app: &AppHandle, label: &str, rel: &str) -> Option<PathBuf> {
    let shown = app.state::<Opened>().0.lock().unwrap().get(label).cloned()?;
    let root = if shown.is_dir() { shown } else { shown.parent()?.to_path_buf() };
    inside_project(&root, rel)
}

fn inside_project(root: &Path, rel: &str) -> Option<PathBuf> {
    let parts: Vec<&str> = rel.split('/').collect();
    if rel.is_empty() || rel.contains('\\') || rel.contains('\0')
        || parts.iter().any(|p| p.is_empty() || *p == "." || *p == ".." || p.starts_with('.')) {
        return None;
    }
    let root = root.canonicalize().ok()?;
    let file = parts.iter().fold(root.clone(), |here, part| here.join(part)).canonicalize().ok()?;
    if file.starts_with(&root) && file != root { Some(file) } else { None }
}

/// R20.3: kinds of file that open in their own app without being able to run anything.
const SAFE_TO_OPEN: &[&str] = &[
    "pdf", "png", "jpg", "jpeg", "gif", "webp", "avif", "svg", "heic", "tif", "tiff", "bmp",
    "mp3", "m4a", "wav", "aiff", "flac", "ogg", "mp4", "mov", "m4v", "webm",
    "txt", "csv", "tsv", "rtf", "docx", "xlsx", "pptx", "odt", "ods", "odp", "pages", "numbers", "key", "epub",
];

fn opens_safely(file: &Path) -> bool {
    file.is_file() && file.extension().and_then(|e| e.to_str())
        .is_some_and(|e| SAFE_TO_OPEN.contains(&e.to_ascii_lowercase().as_str()))
}

/// R11.3: show `path` in the window `label` (switching that window to another project), or in a new window.
fn show_in(app: &AppHandle, path: PathBuf, label: Option<String>) {
    match label {
        Some(label) => switch_window(app, label, path),
        None => open_path(app, path),
    }
}

/// R11.3: point an open document window at another project, like a browser tab going to another site. The
/// window gets a new server for `path`; its old server stops once the window has left it. Runs on its own thread
/// (starting a server takes a moment); problems are shown in a message box and the window stays as it was.
fn switch_window(app: &AppHandle, label: String, path: PathBuf) {
    let app = app.clone();
    std::thread::spawn(move || {
        let started = Program::choose(resource_dir(&app).as_deref())
            .and_then(|program| Sidecar::start(&program, &path, STARTUP_TIMEOUT));
        let sidecar = match started {
            Ok(sidecar) => sidecar,
            Err(e) => return error_box(&app, &format!("Cannot open {}:\n\n{e}", path.display())),
        };
        let Some(window) = app.get_webview_window(&label) else { return }; // closed meanwhile: dropping stops it
        let url = match sidecar.ready.url.parse::<Url>() {
            Ok(ready) => session::address(&ready, None),
            Err(e) => return error_box(&app, &format!("Cannot open {}: {e}", path.display())),
        };
        // The new address first, so the window's navigation check lets the new server's page in.
        app.state::<Origins>().0.lock().unwrap().insert(label.clone(), url.clone());
        if let Err(e) = window.navigate(url) {
            return error_box(&app, &format!("Cannot open {}: {e}", path.display()));
        }
        // Replacing the window's sidecar drops the old one, which stops the old server.
        app.state::<Sidecars>().0.lock().unwrap().insert(label.clone(), sidecar);
        let real = std::fs::canonicalize(&path).unwrap_or_else(|_| path.clone());
        app.state::<Opened>().0.lock().unwrap().insert(label.clone(), real);
        remember(&app, &path);
        save_session(&app, None);
    });
}

/// R11.3: File > New Project and the Projects view's "New project…": a save dialog names a folder that does not
/// exist yet; it is created with a first document (`index.md`, so the project opens on something) and shown.
fn new_project(app: &AppHandle, target: Option<String>) {
    let handle = app.clone();
    app.dialog().file().set_title("New project").set_file_name("New project").save_file(move |chosen| {
        let Some(folder) = chosen.and_then(|p| p.into_path().ok()) else { return };
        match create_project(&folder) {
            Ok(()) => show_in(&handle, folder, target),
            Err(e) => error_box(&handle, &format!("Cannot create the project {}:\n\n{e}", folder.display())),
        }
    });
}

/// R11.3: a new project folder with its first document. Never touches an existing file or folder.
pub fn create_project(folder: &Path) -> Result<(), String> {
    if folder.exists() {
        return Err("something with that name is already there; pick another name".into());
    }
    std::fs::create_dir(folder).map_err(|e| e.to_string())?;
    let name = folder.file_name().map(|n| n.to_string_lossy().into_owned()).unwrap_or_else(|| "Project".into());
    let first = format!("# {name}\n\nA new project. Add documents here, or drop files on the Explorer.\n");
    std::fs::write(folder.join("index.md"), first).map_err(|e| e.to_string())
}

/// R13.6: File > New Document… (Cmd+Option+N, Ctrl+Alt+N elsewhere). In a document window, the page's Files view
/// asks for the name and the folder (a document of that project, opened in its editor). From the start window, or
/// with no window in front, a save dialog names a new document anywhere, which then opens in its own window.
fn new_document(app: &AppHandle) {
    let front = app.webview_windows().into_values().find(|w| w.label().starts_with("doc-") && w.is_focused().unwrap_or(false));
    if let Some(window) = front {
        // The page listens for this event (static/files.js); the same as pressing the shortcut in the page.
        if let Err(e) = window.eval("window.dispatchEvent(new Event('mdqr-new-document'))") {
            eprintln!("mdq-reader-app: cannot ask {} for a new document: {e}", window.label());
        }
        return;
    }
    let handle = app.clone();
    app.dialog()
        .file()
        .set_title("New document")
        .set_file_name("Untitled.mdq")
        .add_filter("MDQ documents", &["mdq", "md"])
        .save_file(move |chosen| {
            let Some(path) = chosen.and_then(|p| p.into_path().ok()) else { return };
            match create_document(&path) {
                Ok(made) => open_path(&handle, made),
                Err(e) => error_box(&handle, &format!("Cannot create the document {}:\n\n{e}", path.display())),
            }
        });
}

/// R13.6: a new document file with a title to start from, like the reader's `POST /api/documents`: `.mdq` is
/// added to a name with neither `.mdq` nor `.md`; a name with a colon is refused (mdq cannot open it); an existing
/// file is never touched (`create_new` fails if the name is taken, even if the save dialog asked "replace?").
/// Returns the path really used.
pub fn create_document(path: &Path) -> Result<PathBuf, String> {
    let name = path.file_name().map(|n| n.to_string_lossy().into_owned()).unwrap_or_default();
    if name.trim().is_empty() || name.starts_with('.') {
        return Err("a document needs a name (not a hidden one)".into());
    }
    if name.contains(':') {
        return Err("a document name cannot have a colon".into());
    }
    let lower = name.to_lowercase();
    let (path, name) = if lower.ends_with(".mdq") || lower.ends_with(".md") {
        (path.to_path_buf(), name)
    } else {
        (path.with_file_name(format!("{name}.mdq")), format!("{name}.mdq"))
    };
    let stem = &name[..name.rfind('.').unwrap_or(name.len())];
    let text = if name.to_lowercase().ends_with(".mdq") {
        // A JSON string is a valid YAML string: a title with '#' or quotes stays one string.
        let title = serde_json::to_string(stem).map_err(|e| e.to_string())?;
        format!("---\ntitle: {title}\n---\n\n# {stem}\n\n")
    } else {
        format!("# {stem}\n\n")
    };
    use std::io::Write;
    let mut file = std::fs::OpenOptions::new().write(true).create_new(true).open(&path).map_err(|e| {
        if e.kind() == std::io::ErrorKind::AlreadyExists {
            "a file with that name is already there; pick another name".to_string()
        } else {
            e.to_string()
        }
    })?;
    file.write_all(text.as_bytes()).map_err(|e| e.to_string())?;
    Ok(path)
}

/// R13.6: the start window's "New document…" button (the same as File > New Document… there).
#[tauri::command]
fn start_new_document(app: AppHandle) {
    new_document(&app);
}

/// R8.4: reload the document window in front, like a browser's Reload. The window keeps its address, so the page
/// comes back on the same document (`?doc=`), and its token (kept by the page for the tab's lifetime), and
/// re-reads the files from disk. The start window is not reloaded (it has nothing to re-read).
fn reload_front_window(app: &AppHandle) {
    let front = app.webview_windows().into_values().find(|w| w.label().starts_with("doc-") && w.is_focused().unwrap_or(false));
    if let Some(window) = front {
        if let Err(e) = window.reload() {
            eprintln!("mdq-reader-app: cannot reload {}: {e}", window.label());
        }
    }
}

/// `true` if the window may load `to`; otherwise opens it outside the app when that is allowed.
/// `in_window`: an in-window navigation (R9.3 requests are only taken from those, never from a new-window request,
/// which is how a document's links open).
fn follow_link(app: &AppHandle, label: &str, to: &Url, in_window: bool) -> bool {
    let Some(origin) = origin_of(app, label) else { return false };
    match classify(to, &origin) {
        LinkAction::Desktop => {
            if in_window {
                desktop_request(app, label, to);
            }
            false
        }
        LinkAction::Stay => true,
        LinkAction::External => {
            if let Err(e) = tauri_plugin_opener::open_url(to.as_str(), None::<&str>) {
                eprintln!("mdq-reader-app: cannot open {to}: {e}");
            }
            false
        }
        LinkAction::Refuse => {
            eprintln!("mdq-reader-app: refused to open {to}");
            false
        }
    }
}

fn show_start(app: &AppHandle) {
    if let Some(window) = app.get_webview_window(START) {
        let _ = window.set_focus();
        return;
    }
    let _ = WebviewWindowBuilder::new(app, START, WebviewUrl::App("index.html".into()))
        .title("MDQ Studio")
        .inner_size(560.0, 560.0)
        .resizable(false)
        .build();
}

/// R9.4: at most this many windows open from one drop (dropping a whole folder's contents by mistake must not start
/// hundreds of servers).
const MAX_DROPPED: usize = 10;

/// R9.4: what a drop on the start window opens: the paths that exist (files or folders), at most MAX_DROPPED;
/// the rest is reported.
pub fn drop_targets(paths: &[PathBuf]) -> (Vec<PathBuf>, Vec<PathBuf>) {
    let (existing, gone): (Vec<PathBuf>, Vec<PathBuf>) = paths.iter().cloned().partition(|p| p.exists());
    let mut skipped = gone;
    let open: Vec<PathBuf> = existing.iter().take(MAX_DROPPED).cloned().collect();
    skipped.extend(existing.into_iter().skip(MAX_DROPPED));
    (open, skipped)
}

/// R9.4: files or folders dropped on the start window open, one window each (as if picked with Open).
fn dropped_on_start(app: &AppHandle, paths: &[PathBuf]) {
    let (open, skipped) = drop_targets(paths);
    for path in open {
        open_path(app, path);
    }
    if !skipped.is_empty() {
        let list = skipped.iter().map(|p| format!("• {}", p.display())).collect::<Vec<_>>().join("\n");
        error_box(app, &format!("Not opened (no longer there, or more than {MAX_DROPPED} at once):\n\n{list}"));
    }
}

/// R9.4: show or hide the start window's "drop here" highlight. The start page is the app's own page, so the shell
/// may run a line of its code there (document windows never get this).
fn start_drop_highlight(window: &tauri::Window, on: bool) {
    if let Some(start) = window.app_handle().get_webview_window(START) {
        let _ = start.eval(format!("document.body.classList.toggle('dropping', {on})"));
    }
}

fn error_box(app: &AppHandle, message: &str) {
    eprintln!("mdq-reader-app: {message}");
    app.dialog().message(message).title("MDQ Studio").kind(MessageDialogKind::Error).show(|_| {});
}

/// Called by the start window's "Open file…" button.
#[tauri::command]
fn open_file(app: AppHandle) {
    pick_file(&app);
}

/// Called by the start window's "Open folder…" button.
#[tauri::command]
fn open_folder(app: AppHandle) {
    pick_folder(&app);
}

/// R12.9: the start window's "New project…" button (the same as File > New Project…).
#[tauri::command]
fn start_new_project(app: AppHandle) {
    new_project(&app, None);
}

/// R8.2, start window: the recent list.
#[tauri::command]
fn recent_list(app: AppHandle) -> Vec<RecentView> {
    app.state::<RecentState>().0.lock().unwrap().entries().iter().map(recent_view).collect()
}

/// R8.2, start window: open an entry of the recent list (only a path that is in the list).
#[tauri::command]
fn open_recent(app: AppHandle, path: String) {
    open_recent_path(&app, &path);
}

/// R10.4, start window: the Appearance choice ("system", "light" or "dark"), so its page matches the others.
#[tauri::command]
fn appearance() -> &'static str {
    appearance::load(app_dir().as_deref()).name()
}

/// R10.4: give the native parts (title bars, menus, dialogs) the Appearance chosen in the reader's Settings, and
/// tell the start window. Called at launch, when a page saves a new choice (`/_desktop/appearance`) and when a
/// window gets the focus (the file may have changed meanwhile, e.g. from the browser version of the reader).
fn apply_appearance(app: &AppHandle) {
    let choice = appearance::load(app_dir().as_deref());
    {
        let state = app.state::<Applied>();
        let mut applied = state.0.lock().unwrap();
        if *applied == Some(choice) {
            return; // unchanged (the usual case when a window just gets the focus)
        }
        *applied = Some(choice);
    }
    app.set_theme(choice.window_theme());
    if let Some(start) = app.get_webview_window(START) {
        let _ = start.eval("window.dispatchEvent(new Event('mdqr-appearance'))");
    }
}

/// R8.2, start window: Remove (for a missing path, or any entry).
#[tauri::command]
fn forget_recent(app: AppHandle, path: String) {
    if let Err(e) = app.state::<RecentState>().0.lock().unwrap().remove(&path) {
        eprintln!("mdq-reader-app: {e}");
    }
    refresh_recent_menu(&app);
}

fn pick_file(app: &AppHandle) {
    let handle = app.clone();
    app.dialog()
        .file()
        .set_title("Open an MDQ document")
        .add_filter("MDQ documents", DOCUMENT_EXTENSIONS)
        .pick_file(move |chosen| {
            if let Some(path) = chosen.and_then(|p| p.into_path().ok()) {
                open_path(&handle, path);
            }
        });
}

fn pick_folder(app: &AppHandle) {
    pick_folder_for(app, None);
}

/// The Open Folder dialog; the folder is shown in window `target` (R11.3), or in a new window.
fn pick_folder_for(app: &AppHandle, target: Option<String>) {
    let handle = app.clone();
    app.dialog().file().set_title("Open a folder of MDQ documents").pick_folder(move |chosen| {
        if let Some(path) = chosen.and_then(|p| p.into_path().ok()) {
            show_in(&handle, path, target);
        }
    });
}

/// The menu bar (R7.4). On macOS it is the app's menu at the top of the screen; on Windows and Linux it is shown in
/// each window. The Edit menu is what makes Copy (Cmd+C) and Select All work in a macOS web view.
fn build_menu(app: &AppHandle) -> tauri::Result<Menu<Wry>> {
    let open_file = MenuItem::with_id(app, "open-file", "Open File…", true, Some("CmdOrCtrl+O"))?;
    let open_folder = MenuItem::with_id(app, "open-folder", "Open Folder…", true, Some("CmdOrCtrl+Shift+O"))?;
    // R12.9: Cmd+N brings up the start window (open, recent, drop files, new project), like a new window does in
    // other apps. It is never a second start window: an open one comes to the front.
    let new_window = MenuItem::with_id(app, "new-window", "New Window", true, Some("CmdOrCtrl+N"))?;
    // R11.3: a new project folder, in a new window
    let new_project_item = MenuItem::with_id(app, "new-project", "New Project…", true, Some("CmdOrCtrl+Shift+N"))?;
    // R13.6: a new document (in the project of the window in front, or anywhere from the start window)
    let new_document_item = MenuItem::with_id(app, "new-document", "New Document…", true, Some("CmdOrCtrl+Alt+N"))?;
    // R8.2: filled by refresh_recent_menu once the app is set up.
    let open_recent = Submenu::with_id(app, "open-recent", "Open Recent", true)?;
    app.manage(RecentMenu(open_recent.clone()));
    // R8.5: the setting that turns reopening windows off.
    let reopen_on = app_dir().map_or(true, |f| session::load_prefs(&f).reopen_windows);
    let reopen = CheckMenuItem::with_id(app, "reopen-windows", "Reopen Windows at Launch", true, reopen_on, None::<&str>)?;
    app.manage(ReopenItem(reopen.clone()));
    let file = Submenu::with_items(
        app,
        "File",
        true,
        &[
            &new_window,
            &new_document_item,
            &new_project_item,
            &PredefinedMenuItem::separator(app)?,
            &open_file,
            &open_folder,
            &open_recent,
            &PredefinedMenuItem::separator(app)?,
            &reopen,
            &PredefinedMenuItem::separator(app)?,
            &PredefinedMenuItem::close_window(app, None)?,
        ],
    )?;
    let edit = Submenu::with_items(
        app,
        "Edit",
        true,
        &[
            &PredefinedMenuItem::undo(app, None)?,
            &PredefinedMenuItem::redo(app, None)?,
            &PredefinedMenuItem::separator(app)?,
            &PredefinedMenuItem::cut(app, None)?,
            &PredefinedMenuItem::copy(app, None)?,
            &PredefinedMenuItem::paste(app, None)?,
            &PredefinedMenuItem::select_all(app, None)?,
        ],
    )?;
    // R8.4: View > Reload (Cmd+R / Ctrl+R) reloads the document window in front.
    let view = Submenu::with_items(
        app,
        "View",
        true,
        &[&MenuItem::with_id(app, "reload", "Reload", true, Some("CmdOrCtrl+R"))?],
    )?;
    let window = Submenu::with_items(
        app,
        "Window",
        true,
        &[&PredefinedMenuItem::minimize(app, None)?, &PredefinedMenuItem::fullscreen(app, None)?],
    )?;
    #[cfg(target_os = "macos")]
    {
        let about = PredefinedMenuItem::about(app, Some("About MDQ Studio"), None)?;
        let app_menu = Submenu::with_items(
            app,
            "MDQ Studio",
            true,
            &[
                &about,
                &PredefinedMenuItem::separator(app)?,
                &PredefinedMenuItem::services(app, None)?,
                &PredefinedMenuItem::separator(app)?,
                &PredefinedMenuItem::hide(app, None)?,
                &PredefinedMenuItem::hide_others(app, None)?,
                &PredefinedMenuItem::show_all(app, None)?,
                &PredefinedMenuItem::separator(app)?,
                &PredefinedMenuItem::quit(app, None)?,
            ],
        )?;
        return Menu::with_items(app, &[&app_menu, &file, &edit, &view, &window]);
    }
    #[allow(unreachable_code)]
    Menu::with_items(app, &[&file, &edit, &view, &window])
}

/// Paths the operating system asks us to open (macOS: double-click or "Open With" in Finder).
#[cfg(target_os = "macos")]
fn open_urls(app: &AppHandle, urls: Vec<Url>) {
    for url in urls {
        match url.to_file_path() {
            Ok(path) => open_path(app, path),
            Err(_) => eprintln!("mdq-reader-app: not a file: {url}"),
        }
    }
}

/// R8.3: another launch of the app passed us its command line (`argv[0]` is the program) and its working folder.
/// Open its path in a new window, or show the start window if it gave none.
fn second_launch(app: &AppHandle, argv: &[String], cwd: &str) {
    match launch_path(argv.iter().skip(1)) {
        Some(path) => open_path(app, Path::new(cwd).join(path)), // join keeps an absolute path as it is
        None => show_start(app),
    }
}

/// The path to open from command-line arguments: the first one that is not an option.
fn launch_path<'a>(mut args: impl Iterator<Item = &'a String>) -> Option<PathBuf> {
    args.find(|a| !a.starts_with('-')).map(PathBuf::from)
}

/// `mdq-reader-app --classify-link ORIGIN URL...`: print what a document window would do with each URL (JSON).
fn classify_links(args: &[String]) -> i32 {
    let Some(origin) = args.first().and_then(|o| o.parse::<Url>().ok()) else {
        println!("{}", serde_json::json!({"error": "usage: --classify-link ORIGIN URL..."}));
        return 2;
    };
    let answers: serde_json::Map<String, serde_json::Value> = args[1..]
        .iter()
        .map(|u| {
            let action = u.parse::<Url>().map(|url| classify(&url, &origin).name()).unwrap_or("refuse");
            (u.clone(), serde_json::Value::from(action))
        })
        .collect();
    println!("{}", serde_json::Value::Object(answers));
    0
}

/// `mdq-reader-app --sidecar-check PATH`: start the sidecar exactly as a window would, print its ready line as
/// JSON, stop it and print how it ended. No window, no display needed: lets the tests (Python) check this
/// file's sidecar handling on any machine.
fn sidecar_check(path: &Path) -> i32 {
    let context: tauri::Context<tauri::Wry> = tauri::generate_context!();
    let resources = tauri::utils::platform::resource_dir(context.package_info(), &tauri::Env::default()).ok();
    let result = Program::choose(resources.as_deref()).and_then(|p| Sidecar::start(&p, path, STARTUP_TIMEOUT));
    match result {
        Ok(mut sidecar) => {
            let pid = sidecar.pid();
            let ready = sidecar.ready.clone();
            let code = sidecar.stop();
            println!(
                "{}",
                serde_json::json!({"ok": true, "url": ready.url, "port": ready.port, "root": ready.root,
                                   "entry": ready.entry, "version": ready.version, "pid": pid, "exit_code": code})
            );
            0
        }
        Err(e) => {
            println!("{}", serde_json::json!({"ok": false, "error": e}));
            1
        }
    }
}

/// `mdq-reader-app --recent-check list | add PATH... | remove PATH | prune | clear [--crash-before-rename]`:
/// change the recent list in the app's folder exactly as the app does, then print it as JSON (R8.2 tests).
fn recent_check(args: &[String]) -> i32 {
    let Some(folder) = app_dir() else {
        println!("{}", serde_json::json!({"ok": false, "error": "no app folder"}));
        return 1;
    };
    let crash = args.iter().any(|a| a == "--crash-before-rename");
    let words: Vec<&String> = args.iter().filter(|a| !a.starts_with("--")).collect();
    let mut recent = Recent::load(Some(&folder));
    let done: Result<(), String> = match words.first().map(|w| w.as_str()) {
        Some("list") => Ok(()),
        Some("add") => words[1..].iter().try_for_each(|p| recent.push(Path::new(p.as_str()), recent::now())),
        Some("remove") => words.get(1).map_or(Err("remove needs a path".into()), |p| recent.remove(p).map(|_| ())),
        Some("prune") => recent.prune().map(|_| ()),
        Some("clear") => recent.clear(),
        _ => Err("usage: --recent-check list|add PATH...|remove PATH|prune|clear".into()),
    };
    // `add` only changes the list in memory (push); save it here, possibly "crashing" half-way for the test.
    let saved = done.and_then(|_| if words.first().map(|w| w.as_str()) == Some("add") { recent.save(crash) } else { Ok(()) });
    match saved {
        Ok(()) => {
            let entries: Vec<RecentView> = recent.entries().iter().map(recent_view).collect();
            println!("{}", serde_json::json!({"ok": true, "entries": entries}));
            0
        }
        Err(e) => {
            println!("{}", serde_json::json!({"ok": false, "error": e}));
            1
        }
    }
}

/// `mdq-reader-app --session-check write JSON | plan | reopen on|off [--crash-before-rename]`: the session file
/// code without a window (R8.5 tests). `write` stores a list of windows as the app would; `plan` prints what a
/// launch would reopen (with each window's address on a stand-in server and whether it comes back locked).
fn session_check(args: &[String]) -> i32 {
    let Some(folder) = app_dir() else {
        println!("{}", serde_json::json!({"ok": false, "error": "no app folder"}));
        return 1;
    };
    let crash = args.iter().any(|a| a == "--crash-before-rename");
    let words: Vec<&String> = args.iter().filter(|a| !a.starts_with("--")).collect();
    let done: Result<(), String> = match (words.first().map(|w| w.as_str()), words.get(1)) {
        (Some("write"), Some(json)) => serde_json::from_str::<Vec<session::Window>>(json)
            .map_err(|e| format!("bad windows: {e}"))
            .and_then(|windows| session::save(&folder, &windows, crash)),
        (Some("plan"), None) => Ok(()),
        // R9.11: what a launch does: plan, and forget the windows that are gone.
        (Some("launch"), None) => {
            let plan = session::plan_launch(&folder);
            println!("{}", serde_json::json!({"ok": true, "skipped": plan.skipped}));
            return 0;
        }
        (Some("reopen"), Some(on)) => session::save_prefs(&folder, session::Prefs { reopen_windows: on.as_str() == "on", ..Default::default() }),
        _ => Err("usage: --session-check write JSON | plan | launch | reopen on|off".into()),
    };
    if let Err(e) = done {
        println!("{}", serde_json::json!({"ok": false, "error": e}));
        return 1;
    }
    let prefs = session::load_prefs(&folder);
    let plan = session::plan(if prefs.reopen_windows { session::load(&folder) } else { Vec::new() });
    let stand_in: Url = "http://127.0.0.1:1/#t=TOKEN".parse().expect("a valid address");
    let open: Vec<serde_json::Value> = plan
        .open
        .iter()
        .map(|w| {
            serde_json::json!({"window": w, "locked": session::locked(w),
                               "address": session::address(&stand_in, w.document.as_deref()).as_str()})
        })
        .collect();
    println!("{}", serde_json::json!({"ok": true, "reopen": prefs.reopen_windows, "open": open, "skipped": plan.skipped}));
    0
}

pub fn run() {
    let args: Vec<String> = std::env::args().skip(1).collect();
    if args.first().map(String::as_str) == Some("--sidecar-check") {
        let path = args.get(1).map(PathBuf::from).unwrap_or_default();
        std::process::exit(sidecar_check(&path));
    }
    if args.first().map(String::as_str) == Some("--classify-link") {
        std::process::exit(classify_links(&args[1..]));
    }
    if args.first().map(String::as_str) == Some("--recent-check") {
        std::process::exit(recent_check(&args[1..]));
    }
    if args.first().map(String::as_str) == Some("--session-check") {
        std::process::exit(session_check(&args[1..]));
    }
    if args.first().map(String::as_str) == Some("--drop-check") {
        // R9.4: what a drop of these paths on the start window would open (JSON, for the tests).
        let paths: Vec<PathBuf> = args[1..].iter().map(PathBuf::from).collect();
        let (open, skipped) = drop_targets(&paths);
        println!("{}", serde_json::json!({"open": open, "skipped": skipped}));
        std::process::exit(0);
    }
    if args.first().map(String::as_str) == Some("--appearance-check") {
        // R10.4: the Appearance the shell reads from the app folder, and the window theme it gives (JSON, for tests).
        let choice = appearance::load(app_dir().as_deref());
        let window = choice.window_theme().map(|t| if t == tauri::Theme::Dark { "dark" } else { "light" });
        println!("{}", serde_json::json!({"theme": choice.name(), "window": window}));
        std::process::exit(0);
    }
    if args.first().map(String::as_str) == Some("--new-document-check") {
        // R13.6: make a document as New Document would (no dialog), for the tests.
        let path = args.get(1).map(PathBuf::from).unwrap_or_default();
        let made = create_document(&path);
        let (ok, path, error) = match made {
            Ok(p) => (true, Some(p.to_string_lossy().into_owned()), None),
            Err(e) => (false, None, Some(e)),
        };
        println!("{}", serde_json::json!({"ok": ok, "path": path, "error": error}));
        std::process::exit(0);
    }
    if args.first().map(String::as_str) == Some("--new-project-check") {
        // R11.3: make a project folder as New Project would (no dialog), for the tests.
        let folder = args.get(1).map(PathBuf::from).unwrap_or_default();
        let made = create_project(&folder);
        println!("{}", serde_json::json!({"ok": made.is_ok(), "error": made.err()}));
        std::process::exit(0);
    }
    if args.first().map(String::as_str) == Some("--app-dir") {
        // R8.1: the folder the shell uses, for the test that compares it with the Python server's.
        println!("{}", serde_json::json!({"dir": app_dir().map(|d| d.to_string_lossy().into_owned())}));
        std::process::exit(0);
    }
    // A path on the command line opens directly (also how Linux and Windows "Open with" call the app).
    let initial: Option<PathBuf> = launch_path(args.iter());

    let app = tauri::Builder::default()
        // R8.3: one app at a time. A second launch (double-clicking a `.mdq` on Linux or Windows starts a new
        // process) hands its command line to this one and exits; this one opens the path in a new window. It must
        // be the first plugin, so the second process stops before anything else starts. macOS already sends a
        // second open to the running app (RunEvent::Opened); there the plugin only catches a second launch from
        // a terminal.
        .plugin(tauri_plugin_single_instance::init(|app, argv, cwd| second_launch(app, &argv, &cwd)))
        .plugin(tauri_plugin_dialog::init())
        .plugin(tauri_plugin_opener::init())
        .manage(Sidecars::default())
        .manage(Opened::default())
        .manage(Origins::default())
        .manage(Applied::default())
        .manage(LastMove(Mutex::new(Instant::now())))
        .manage(RecentState(Mutex::new(Recent::load(app_dir().as_deref()))))
        .menu(build_menu)
        .on_menu_event(|app, event| match event.id().as_ref() {
            "open-file" => pick_file(app),
            "open-folder" => pick_folder(app),
            "new-project" => new_project(app, None),
            "new-document" => new_document(app),
            "new-window" => show_start(app),
            "reload" => reload_front_window(app),
            "reopen-windows" => toggle_reopen(app),
            id if id.starts_with("recent-") => on_recent_menu(app, id),
            _ => {}
        })
        .invoke_handler(tauri::generate_handler![open_file, open_folder, recent_list, open_recent, forget_recent, appearance,
                                                 start_new_project, start_new_document])
        .setup(move |app| {
            apply_appearance(app.handle()); // R10.4: before the first window, so it opens in the right colours
            refresh_recent_menu(app.handle());
            match initial.clone() {
                Some(path) => open_path(app.handle(), path),
                // R8.5: no path given: the windows of last time, or the start window.
                None => {
                    let (reopened, skipped) = reopen_windows(app.handle());
                    if !reopened {
                        show_start(app.handle());
                    }
                    report_not_reopened(app.handle(), &skipped);
                }
            }
            Ok(())
        })
        .on_window_event(|window, event| {
            let is_document = window.label().starts_with("doc-");
            match event {
                // R9.4: files or folders dropped on the start window.
                WindowEvent::DragDrop(drop) if window.label() == START => match drop {
                    DragDropEvent::Enter { .. } | DragDropEvent::Over { .. } => start_drop_highlight(window, true),
                    DragDropEvent::Leave => start_drop_highlight(window, false),
                    DragDropEvent::Drop { paths, .. } => {
                        start_drop_highlight(window, false);
                        dropped_on_start(window.app_handle(), paths);
                    }
                    _ => {}
                },
                // R8.5: a window the user closes is not reopened next time, except the last one on Linux and
                // Windows (closing it quits the app there, like Quit on macOS).
                WindowEvent::CloseRequested { .. } if is_document => {
                    let app = window.app_handle();
                    let others = app.webview_windows().keys().filter(|l| l.starts_with("doc-") && *l != window.label()).count();
                    let quitting = others == 0 && !cfg!(target_os = "macos");
                    save_session(app, if quitting { None } else { Some(window.label()) });
                }
                // R10.4: the Appearance may have changed elsewhere (another reader, the browser version).
                WindowEvent::Focused(true) => apply_appearance(window.app_handle()),
                WindowEvent::Moved(_) | WindowEvent::Resized(_) if is_document => {
                    let app = window.app_handle();
                    let due = {
                        let state = app.state::<LastMove>();
                        let mut last = state.0.lock().unwrap();
                        let due = last.elapsed() >= Duration::from_secs(1);
                        if due {
                            *last = Instant::now();
                        }
                        due
                    };
                    if due {
                        save_session(app, None);
                    }
                }
                _ => {}
            }
            if let WindowEvent::Destroyed = event {
                window.state::<Opened>().0.lock().unwrap().remove(window.label());
                window.state::<Origins>().0.lock().unwrap().remove(window.label());
                // Removing the sidecar from the map drops it, which stops its server.
                let removed = window.state::<Sidecars>().0.lock().unwrap().remove(window.label());
                drop(removed);
            }
        })
        .build(tauri::generate_context!())
        .expect("error while building the MDQ Studio app");

    app.run(|app, event| match event {
        // macOS apps stay open with no windows (the Dock icon reopens the start window).
        #[cfg(target_os = "macos")]
        RunEvent::ExitRequested { code: None, api, .. } => api.prevent_exit(),
        #[cfg(target_os = "macos")]
        RunEvent::Reopen { has_visible_windows: false, .. } => show_start(app),
        #[cfg(target_os = "macos")]
        RunEvent::Opened { urls } => open_urls(app, urls),
        RunEvent::Exit => {
            // R8.5: last chance to record sizes and positions (Quit on macOS closes no window first). Only if
            // windows are still there: otherwise the file already holds the right list.
            if !current_windows(app, None).is_empty() {
                save_session(app, None);
            }
            // Stop every server before the process ends.
            app.state::<Sidecars>().0.lock().unwrap().clear();
        }
        _ => {}
    });
}
