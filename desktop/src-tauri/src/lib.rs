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

mod sidecar;

use std::collections::HashMap;
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicUsize, Ordering};
use std::sync::Mutex;

use tauri::{AppHandle, Manager, RunEvent, WebviewUrl, WebviewWindowBuilder, WindowEvent};
use tauri_plugin_dialog::{DialogExt, MessageDialogKind};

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
    let built = WebviewWindowBuilder::new(app, &label, WebviewUrl::External(url))
        .title(format!("{title} · MDQ Reader"))
        .inner_size(1200.0, 850.0)
        .min_inner_size(480.0, 360.0)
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

/// Called by the start window's "Open folder…" button.
#[tauri::command]
fn open_folder(app: AppHandle) {
    let handle = app.clone();
    app.dialog().file().set_title("Open a folder of MDQ documents").pick_folder(move |chosen| {
        if let Some(path) = chosen.and_then(|p| p.into_path().ok()) {
            open_path(&handle, path);
        }
    });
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
    // A path on the command line opens directly (also how Linux and Windows "Open with" call the app).
    let initial: Option<PathBuf> = args.iter().find(|a| !a.starts_with('-')).map(PathBuf::from);

    let app = tauri::Builder::default()
        .plugin(tauri_plugin_dialog::init())
        .manage(Sidecars::default())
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
        RunEvent::Exit => {
            // Stop every server before the process ends.
            app.state::<Sidecars>().0.lock().unwrap().clear();
        }
        _ => {}
    });
}
