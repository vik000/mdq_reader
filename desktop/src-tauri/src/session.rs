//! Reopen windows at launch (R8.5): `session.json` in the app's folder (appdir.rs) lists the open document windows,
//! and `desktop.json` holds the setting that turns this off.
//!
//! ```json
//! {"version": 1, "windows": [{"path": "/Users/v/wiki", "document": "guides/setup.md",
//!                             "width": 1200, "height": 850, "x": 80, "y": 60}]}
//! {"version": 1, "reopen_windows": true}
//! ```
//!
//! - `path` is what the window opened (file, folder or package); `document` is the document it was showing, from
//!   the page's address (`/?doc=...`, R8.4), or `null` for the launch document. Sizes and positions are in
//!   logical pixels (the same numbers on a Retina and a normal screen).
//! - Only paths: an encrypted package comes back LOCKED (its key lived in the old server's memory only, D4).
//! - The shell keeps the file up to date while it runs (window opened, closed, moved, document changed), so a
//!   crash or a Quit from the Dock still leaves the last state. Closing a window removes it, except closing the
//!   last one on Linux and Windows, which is how the app quits there.
//! - As with recent.json, the file is never trusted: anything odd is dropped when it is read.

use std::path::Path;

use serde::{Deserialize, Serialize};
use tauri::Url;

use crate::recent::{kind_of, Kind};
use crate::store::{read_json, write_json};

pub const FILE: &str = "session.json";
pub const PREFS: &str = "desktop.json";
const VERSION: u32 = 1;
/// More windows than this are not reopened (a damaged or hostile file must not open hundreds of servers).
pub const MAX_WINDOWS: usize = 20;
pub const MIN_WIDTH: f64 = 480.0;
pub const MIN_HEIGHT: f64 = 360.0;
pub const DEFAULT_WIDTH: f64 = 1200.0;
pub const DEFAULT_HEIGHT: f64 = 850.0;
const MAX_SIZE: f64 = 20_000.0;
const MAX_POSITION: f64 = 100_000.0;

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct Window {
    pub path: String,
    #[serde(default)]
    pub document: Option<String>,
    #[serde(default = "default_width")]
    pub width: f64,
    #[serde(default = "default_height")]
    pub height: f64,
    #[serde(default)]
    pub x: Option<f64>,
    #[serde(default)]
    pub y: Option<f64>,
}

fn default_width() -> f64 {
    DEFAULT_WIDTH
}
fn default_height() -> f64 {
    DEFAULT_HEIGHT
}

#[derive(Serialize, Deserialize)]
struct Stored {
    version: u32,
    windows: Vec<Window>,
}

#[derive(Debug, Clone, Copy, Serialize, Deserialize)]
pub struct Prefs {
    pub version: u32,
    pub reopen_windows: bool,
}

impl Default for Prefs {
    fn default() -> Prefs {
        Prefs { version: VERSION, reopen_windows: true }
    }
}

/// A document path as the page names it: relative to the root, `/`-separated, no `..`, no empty parts.
/// Anything else is dropped (the window then opens on its launch document). The server checks it again anyway.
pub fn clean_document(document: &str) -> Option<String> {
    let ok = !document.is_empty()
        && document.len() <= 4096
        && !document.starts_with('/')
        && !document.contains('\\')
        && !document.chars().any(char::is_control)
        && document.split('/').all(|part| !part.is_empty() && part != "." && part != "..");
    ok.then(|| document.to_string())
}

/// Make one stored window safe to use, or `None` to drop it.
fn clean(window: Window) -> Option<Window> {
    if !Path::new(&window.path).is_absolute() {
        return None;
    }
    let size = |v: f64, min: f64, default: f64| if v.is_finite() { v.clamp(min, MAX_SIZE) } else { default };
    let position = |v: Option<f64>| v.filter(|v| v.is_finite() && v.abs() <= MAX_POSITION);
    let (x, y) = match (position(window.x), position(window.y)) {
        (Some(x), Some(y)) => (Some(x), Some(y)),
        _ => (None, None), // both or neither
    };
    Some(Window {
        document: window.document.as_deref().and_then(clean_document),
        width: size(window.width, MIN_WIDTH, DEFAULT_WIDTH),
        height: size(window.height, MIN_HEIGHT, DEFAULT_HEIGHT),
        x,
        y,
        path: window.path,
    })
}

/// The windows in `folder/session.json`, cleaned. Never fails: a missing or broken file is no windows.
pub fn load(folder: &Path) -> Vec<Window> {
    let stored: Option<Stored> = read_json(&folder.join(FILE));
    stored
        .filter(|s| s.version == VERSION)
        .map(|s| s.windows.into_iter().filter_map(clean).take(MAX_WINDOWS).collect())
        .unwrap_or_default()
}

pub fn save(folder: &Path, windows: &[Window], crash_before_rename: bool) -> Result<(), String> {
    let windows: Vec<Window> = windows.iter().cloned().filter_map(clean).take(MAX_WINDOWS).collect();
    write_json(&folder.join(FILE), &Stored { version: VERSION, windows }, crash_before_rename)
}

pub fn load_prefs(folder: &Path) -> Prefs {
    read_json::<Prefs>(&folder.join(PREFS)).filter(|p| p.version == VERSION).unwrap_or_default()
}

pub fn save_prefs(folder: &Path, prefs: Prefs) -> Result<(), String> {
    write_json(&folder.join(PREFS), &prefs, false)
}

/// What a launch would reopen: the windows whose path still exists, and the paths that are gone.
pub struct Plan {
    pub open: Vec<Window>,
    pub skipped: Vec<String>,
}

pub fn plan(windows: Vec<Window>) -> Plan {
    let (open, gone): (Vec<Window>, Vec<Window>) = windows.into_iter().partition(|w| Path::new(&w.path).exists());
    Plan { open, skipped: gone.into_iter().map(|w| w.path).collect() }
}

/// R9.11, at launch: the plan for the stored windows, and the gone ones are forgotten at once (session.json is
/// rewritten without them), so the "no longer there" message is shown one time only, not at every launch.
pub fn plan_launch(folder: &Path) -> Plan {
    let plan = plan(load(folder));
    if !plan.skipped.is_empty() {
        if let Err(e) = save(folder, &plan.open, false) {
            eprintln!("mdq-reader-app: {e}");
        }
    }
    plan
}

/// `true` for an encrypted package: it will ask for its passphrase or key again.
pub fn locked(window: &Window) -> bool {
    let path = Path::new(&window.path);
    let name = path.file_name().map(|n| n.to_string_lossy().to_lowercase()).unwrap_or_default();
    kind_of(path) == Kind::Package && name.ends_with(".age")
}

/// The document a window shows, from its address (`/?doc=guides/setup.md`).
pub fn document_of(url: &Url) -> Option<String> {
    url.query_pairs().find(|(k, _)| k == "doc").and_then(|(_, v)| clean_document(&v))
}

/// The address to open for `document` on a server that announced `ready_url` (`http://127.0.0.1:P/#t=TOKEN`).
pub fn address(ready_url: &Url, document: Option<&str>) -> Url {
    let mut url = ready_url.clone();
    if let Some(doc) = document.and_then(clean_document) {
        url.query_pairs_mut().clear().append_pair("doc", &doc);
    }
    url
}
