//! The MDQ Reader desktop app (R7.3): a thin native shell around the reader's web page.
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
mod links;
mod sidecar;

use std::collections::HashMap;
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicUsize, Ordering};
use std::sync::Mutex;

use tauri::menu::{Menu, MenuItem, PredefinedMenuItem, Submenu};
use tauri::webview::NewWindowResponse;
use tauri::{AppHandle, Manager, RunEvent, Url, WebviewUrl, WebviewWindowBuilder, WindowEvent, Wry};
use tauri_plugin_dialog::{DialogExt, MessageDialogKind};

pub use appdir::{app_dir, APP_ID};
pub use links::{classify, LinkAction};
pub use sidecar::{parse_line, Program, Ready, Sidecar, PROTOCOL, STARTUP_TIMEOUT};

const START: &str = "start";

/// One running sidecar per document window, keyed by the window's label ("doc-1", "doc-2", ...).
#[derive(Default)]
struct Sidecars(Mutex<HashMap<String, Sidecar>>);

static NEXT_WINDOW: AtomicUsize = AtomicUsize::new(1);

/// Document extensions offered by the Open dialog (`.age` = encrypted packages, `report.mdq.age`).
const DOCUMENT_EXTENSIONS: &[&str] = &["mdq", "md", "markdown", "age"];

fn resource_dir(app: &AppHandle) -> Option<PathBuf> {
    app.path().resource_dir().ok()
}

/// Open a file or folder in a new window. Starting the sidecar takes a moment, so it runs on its own thread and
/// the window appears when the server is ready. Problems are shown in a native message box.
fn open_path(app: &AppHandle, path: PathBuf) {
    let app = app.clone();
    std::thread::spawn(move || {
        let started = Program::choose(resource_dir(&app).as_deref())
            .and_then(|program| Sidecar::start(&program, &path, STARTUP_TIMEOUT));
        match started {
            Ok(sidecar) => {
                if let Err(e) = show_document(&app, &path, sidecar) {
                    error_box(&app, &format!("Cannot open a window for {}: {e}", path.display()));
                }
            }
            Err(e) => error_box(&app, &format!("Cannot open {}:\n\n{e}", path.display())),
        }
    });
}

fn show_document(app: &AppHandle, path: &Path, sidecar: Sidecar) -> Result<(), String> {
    let label = format!("doc-{}", NEXT_WINDOW.fetch_add(1, Ordering::SeqCst));
    let url: tauri::Url = sidecar.ready.url.parse().map_err(|e| format!("{e}"))?;
    let title = path.file_name().map(|n| n.to_string_lossy().into_owned()).unwrap_or_else(|| "MDQ Reader".into());
    // Keep the sidecar BEFORE the window exists, so closing the window always finds (and stops) it.
    app.state::<Sidecars>().0.lock().unwrap().insert(label.clone(), sidecar);
    let origin = url.clone();
    let origin_for_new = url.clone();
    let built = WebviewWindowBuilder::new(app, &label, WebviewUrl::External(url))
        .title(format!("{title} · MDQ Reader"))
        .inner_size(1200.0, 850.0)
        .min_inner_size(480.0, 360.0)
        // R7.4: the window only ever shows its own server's pages; web and mail links go to the system.
        .on_navigation(move |to| follow_link(to, &origin))
        .on_new_window(move |to, _features| {
            follow_link(&to, &origin_for_new);
            NewWindowResponse::Deny // never a second webview: same-origin pages stay in this window
        })
        // R7.4: the window title follows the page's (e.g. "guides/setup.md · mdq-reader").
        .on_document_title_changed(|window, title| {
            let _ = window.set_title(&title);
        })
        .build();
    match built {
        Ok(_) => {
            // The start window has done its job.
            if let Some(start) = app.get_webview_window(START) {
                let _ = start.close();
            }
            Ok(())
        }
        Err(e) => {
            app.state::<Sidecars>().0.lock().unwrap().remove(&label); // dropping it stops the server
            Err(e.to_string())
        }
    }
}

/// `true` if the window may load `to`; otherwise opens it outside the app when that is allowed.
fn follow_link(to: &Url, origin: &Url) -> bool {
    match classify(to, origin) {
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
        .title("MDQ Reader")
        .inner_size(560.0, 380.0)
        .resizable(false)
        .build();
}

fn error_box(app: &AppHandle, message: &str) {
    eprintln!("mdq-reader-app: {message}");
    app.dialog().message(message).title("MDQ Reader").kind(MessageDialogKind::Error).show(|_| {});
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
    let handle = app.clone();
    app.dialog().file().set_title("Open a folder of MDQ documents").pick_folder(move |chosen| {
        if let Some(path) = chosen.and_then(|p| p.into_path().ok()) {
            open_path(&handle, path);
        }
    });
}

/// The menu bar (R7.4). On macOS it is the app's menu at the top of the screen; on Windows and Linux it is shown in
/// each window. The Edit menu is what makes Copy (Cmd+C) and Select All work in a macOS web view.
fn build_menu(app: &AppHandle) -> tauri::Result<Menu<Wry>> {
    let open_file = MenuItem::with_id(app, "open-file", "Open File…", true, Some("CmdOrCtrl+O"))?;
    let open_folder = MenuItem::with_id(app, "open-folder", "Open Folder…", true, Some("CmdOrCtrl+Shift+O"))?;
    let file = Submenu::with_items(
        app,
        "File",
        true,
        &[&open_file, &open_folder, &PredefinedMenuItem::separator(app)?, &PredefinedMenuItem::close_window(app, None)?],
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
    let window = Submenu::with_items(
        app,
        "Window",
        true,
        &[&PredefinedMenuItem::minimize(app, None)?, &PredefinedMenuItem::fullscreen(app, None)?],
    )?;
    #[cfg(target_os = "macos")]
    {
        let about = PredefinedMenuItem::about(app, Some("About MDQ Reader"), None)?;
        let app_menu = Submenu::with_items(
            app,
            "MDQ Reader",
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
        return Menu::with_items(app, &[&app_menu, &file, &edit, &window]);
    }
    #[allow(unreachable_code)]
    Menu::with_items(app, &[&file, &edit, &window])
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

pub fn run() {
    let args: Vec<String> = std::env::args().skip(1).collect();
    if args.first().map(String::as_str) == Some("--sidecar-check") {
        let path = args.get(1).map(PathBuf::from).unwrap_or_default();
        std::process::exit(sidecar_check(&path));
    }
    if args.first().map(String::as_str) == Some("--classify-link") {
        std::process::exit(classify_links(&args[1..]));
    }
    if args.first().map(String::as_str) == Some("--app-dir") {
        // R8.1: the folder the shell uses, for the test that compares it with the Python server's.
        println!("{}", serde_json::json!({"dir": app_dir().map(|d| d.to_string_lossy().into_owned())}));
        std::process::exit(0);
    }
    // A path on the command line opens directly (also how Linux and Windows "Open with" call the app).
    let initial: Option<PathBuf> = args.iter().find(|a| !a.starts_with('-')).map(PathBuf::from);

    let app = tauri::Builder::default()
        .plugin(tauri_plugin_dialog::init())
        .plugin(tauri_plugin_opener::init())
        .manage(Sidecars::default())
        .menu(build_menu)
        .on_menu_event(|app, event| match event.id().as_ref() {
            "open-file" => pick_file(app),
            "open-folder" => pick_folder(app),
            _ => {}
        })
        .invoke_handler(tauri::generate_handler![open_file, open_folder])
        .setup(move |app| {
            match initial.clone() {
                Some(path) => open_path(app.handle(), path),
                None => show_start(app.handle()),
            }
            Ok(())
        })
        .on_window_event(|window, event| {
            if let WindowEvent::Destroyed = event {
                // Removing the sidecar from the map drops it, which stops its server.
                let removed = window.state::<Sidecars>().0.lock().unwrap().remove(window.label());
                drop(removed);
            }
        })
        .build(tauri::generate_context!())
        .expect("error while building the MDQ Reader app");

    app.run(|app, event| match event {
        // macOS apps stay open with no windows (the Dock icon reopens the start window).
        #[cfg(target_os = "macos")]
        RunEvent::ExitRequested { code: None, api, .. } => api.prevent_exit(),
        #[cfg(target_os = "macos")]
        RunEvent::Reopen { has_visible_windows: false, .. } => show_start(app),
        #[cfg(target_os = "macos")]
        RunEvent::Opened { urls } => open_urls(app, urls),
        RunEvent::Exit => {
            // Stop every server before the process ends.
            app.state::<Sidecars>().0.lock().unwrap().clear();
        }
        _ => {}
    });
}
