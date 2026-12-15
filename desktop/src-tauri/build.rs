// Tauri's build step: reads tauri.conf.json and capabilities/ at compile time.
//
// `AppManifest::commands` declares our own commands, so they are DENIED unless a capability allows them: only the
// start window gets them (capabilities/start.json). Document windows get nothing.
fn main() {
    // The bundled Python backend (scripts/build_sidecar.py) is listed as a resource; make sure the folder exists so
    // a build without it still compiles. The app then says the backend is missing instead of failing to build.
    std::fs::create_dir_all("sidecar").expect("cannot create the sidecar folder");
    tauri_build::try_build(
        tauri_build::Attributes::new()
            .app_manifest(tauri_build::AppManifest::new().commands(&["open_file", "open_folder", "recent_list", "open_recent", "forget_recent", "appearance", "start_new_project", "start_new_document"])),
    )
    .expect("tauri build step failed");
}
