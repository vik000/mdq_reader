//! What a document window may load (R7.4).
//!
//! A document window shows `http://127.0.0.1:PORT/`, its own sidecar's page. The page opens a document's external
//! links with `window.open(url, "_blank")`, exactly as in a browser. In the app:
//! - the window may only ever load pages of its own sidecar (same scheme, host and port);
//! - `http`, `https` and `mailto` links go to the user's default browser or mail app;
//! - anything else (`file:`, `javascript:`, `data:`, another local port, custom schemes) is refused.

use tauri::Url;

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum LinkAction {
    /// Load it in this window (only this window's own server).
    Stay,
    /// Hand it to the operating system (default browser or mail app).
    External,
    /// Do nothing.
    Refuse,
    /// R9.3: a request from the page to the app (`/_desktop/...` on its own server): do it, don't load it.
    Desktop,
}

impl LinkAction {
    pub fn name(self) -> &'static str {
        match self {
            LinkAction::Stay => "stay",
            LinkAction::External => "external",
            LinkAction::Refuse => "refuse",
            LinkAction::Desktop => "desktop",
        }
    }
}

/// Requests from the page to the app start with this path (R9.3).
pub const DESKTOP_PREFIX: &str = "/_desktop/";

/// Decide what to do with `url` in a window whose page comes from `origin` (`http://127.0.0.1:PORT/...`).
pub fn classify(url: &Url, origin: &Url) -> LinkAction {
    let same_origin = url.scheme() == origin.scheme()
        && url.host_str() == origin.host_str()
        && url.port_or_known_default() == origin.port_or_known_default();
    if same_origin {
        // R9.3: the page asks the app for something by navigating to /_desktop/... on its own server (it has no
        // native API). The shell acts on it and the window stays where it is (see lib.rs: desktop_request).
        if url.path().starts_with(DESKTOP_PREFIX) {
            return LinkAction::Desktop;
        }
        return LinkAction::Stay;
    }
    match url.scheme() {
        "mailto" => LinkAction::External,
        // A website is handed to the browser, but never a local address: that could reach another program's
        // server on this machine (or another sidecar) through the user's browser.
        "http" | "https" if !is_local(url) => LinkAction::External,
        _ => LinkAction::Refuse,
    }
}

fn is_local(url: &Url) -> bool {
    match url.host() {
        Some(url::Host::Ipv4(ip)) => ip.is_loopback() || ip.is_unspecified(),
        Some(url::Host::Ipv6(ip)) => ip.is_loopback() || ip.is_unspecified(),
        Some(url::Host::Domain(d)) => {
            let d = d.trim_end_matches('.').to_ascii_lowercase();
            d == "localhost" || d.ends_with(".localhost")
        }
        None => true,
    }
}
