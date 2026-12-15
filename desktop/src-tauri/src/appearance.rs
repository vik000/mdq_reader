//! R10.4: the app follows the Appearance chosen in the reader's Settings (R10.2): Light, Dark or System.
//!
//! The reader's server (Python) owns the choice and writes it to `appearance.json` in the app's folder
//! (`{"version": 1, "theme": "dark"}`). The shell only reads it, to give the native parts the same look: the title
//! bars, menus and dialogs, and the start window. A missing or damaged file means "system", like on the server.
//!
//! Rust notes for a Python developer:
//! - `enum Choice { System, Light, Dark }` is like a Python `Enum` with three members; `match` must handle all three,
//!   so adding a fourth later is a compile error everywhere it matters (no forgotten `elif`).
//! - `#[derive(Deserialize)] struct File { theme: String }` is the shape serde reads from JSON, like a dataclass.
//!   Unknown fields (e.g. `version`) are ignored.
//! - `Option<Theme>`: `None` is Tauri's "follow the computer".

use std::path::Path;

use serde::Deserialize;
use tauri::Theme;

use crate::store::read_json;

pub const FILE: &str = "appearance.json";

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Choice {
    System,
    Light,
    Dark,
}

impl Choice {
    pub fn name(self) -> &'static str {
        match self {
            Choice::System => "system",
            Choice::Light => "light",
            Choice::Dark => "dark",
        }
    }

    /// What Tauri should use for the app's windows (`None`: whatever the computer uses).
    pub fn window_theme(self) -> Option<Theme> {
        match self {
            Choice::System => None,
            Choice::Light => Some(Theme::Light),
            Choice::Dark => Some(Theme::Dark),
        }
    }
}

#[derive(Deserialize)]
struct Stored {
    theme: String,
}

/// The user's choice, read from `folder` (no folder, or anything unexpected in the file: System).
pub fn load(folder: Option<&Path>) -> Choice {
    let Some(folder) = folder else { return Choice::System };
    match read_json::<Stored>(&folder.join(FILE)).map(|s| s.theme) {
        Some(theme) if theme == "light" => Choice::Light,
        Some(theme) if theme == "dark" => Choice::Dark,
        _ => Choice::System,
    }
}
