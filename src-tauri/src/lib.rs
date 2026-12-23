use crate::backend_manager::BackendManager;
use crate::commands::*;
use crate::tray::setup_system_tray;
use tauri::{Emitter, Manager};

mod backend_manager;
#[cfg(windows)]
mod windows_job;
mod commands;
mod export_directory;
mod quit_guard;
mod tray;
mod power;
mod telemetry_runtime;

struct PendingDeepLinks(std::sync::Mutex<Vec<String>>);

impl PendingDeepLinks {
    fn new() -> Self {
        Self(std::sync::Mutex::new(Vec::new()))
    }

    fn push_urls<I, S>(&self, urls: I)
    where
        I: IntoIterator<Item = S>,
        S: Into<String>,
    {
        if let Ok(mut queue) = self.0.lock() {
            for raw in urls {
                let url = raw.into();
                if queue.len() < 16 && !queue.contains(&url) {
                    queue.push(url);
                }
            }
        }
    }

    fn take_all(&self) -> Vec<String> {
        self.0
            .lock()
            .map(|mut queue| std::mem::take(&mut *queue))
            .unwrap_or_default()
    }
}

#[tauri::command]
fn take_pending_deep_links(state: tauri::State<'_, PendingDeepLinks>) -> Vec<String> {
    state.take_all()
}

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    // Use the same platform data-directory resolver as Tauri's path API.
    let telemetry_dir = telemetry_runtime::app_dir(dirs::data_dir());
    let mut builder = tauri::Builder::default();
    // Must be first. The callback receives the launch argv, which can contain
    // an autoclip:// URL and an API key. Do not log argv or cwd.
    #[cfg(any(target_os = "macos", target_os = "windows", target_os = "linux"))]
    {
        builder = builder.plugin(tauri_plugin_single_instance::init(|app, _argv, _cwd| {
            if let Some(window) = app.get_webview_window("main") {
                let _ = window.unminimize();
                let _ = window.show();
                let _ = window.set_focus();
            }
        }));
    }
    builder
        .plugin(tauri::plugin::Builder::<tauri::Wry>::new("telemetry-runtime")
            .js_init_script(telemetry_runtime::webview_script(telemetry_dir.as_deref()))
            .build())
        .plugin(tauri_plugin_autostart::init(
            tauri_plugin_autostart::MacosLauncher::LaunchAgent,
            None,
        ))
        .plugin(tauri_plugin_shell::init())
        .plugin(tauri_plugin_updater::Builder::new().build())
        .plugin(tauri_plugin_process::init())
        .plugin(tauri_plugin_deep_link::init())
        .plugin(tauri_plugin_clipboard_manager::init())
        .plugin(tauri_plugin_notification::init())
        .plugin(tauri_plugin_dialog::init())
        .invoke_handler(tauri::generate_handler![
            start_backend_service,
            stop_backend_service,
            restart_backend_service,
            get_service_status,
            show_main_window,
            quit_app,
            hide_to_tray,
            confirm_quit,
            enable_autostart,
            disable_autostart,
            is_autostart_enabled,
            set_keep_awake,
            crate::tray::set_tray_language,
            crate::quit_guard::quit_guard_ready,
            save_local_download,
            get_export_directory,
            choose_export_directory,
            reset_export_directory,
            reveal_in_folder,
            open_external_url,
            take_pending_deep_links
        ])
        .manage(BackendManager::new())
        .manage(crate::quit_guard::QuitGuardState::new())
        .manage(PendingDeepLinks::new())
        .on_window_event(|window, event| {
            if let tauri::WindowEvent::CloseRequested { api, .. } = event {
                // P2 #10: if QuitGuard never mounted, do not trap the user.
                if !crate::quit_guard::is_ready(window.app_handle()) {
                    window.app_handle().exit(0);
                    return;
                }
                api.prevent_close();
                let _ = window.emit(
                    "close-requested",
                    serde_json::json!({ "from": "window" }),
                );
            }
        })
        .setup(|app| {
            // 设置环境变量
            std::env::set_var("AUTOCLIP_DESKTOP_MODE", "true");
            std::env::set_var("AUTOCLIP_MODE", "desktop");

            // 设置系统托盘
            if let Err(e) = setup_system_tray(&app.handle()) {
                eprintln!("设置系统托盘失败: {}", e);
            }

            // macOS: replace muda Predefined Quit (terminate:) with MenuItem id "quit"
            // so Cmd+Q / app-menu 退出 can emit close-requested. ExitRequested alone
            // cannot prevent_exit after terminate: on tao/muda locked stack.
            #[cfg(target_os = "macos")]
            {
                if let Err(e) = crate::quit_guard::install_interceptable_quit_menu(app.handle()) {
                    eprintln!("install interceptable Quit menu failed: {}", e);
                }
            }

            // Tray Quit and (macOS) app-menu Quit share MenuItem id "quit".
            // Single handler — tray's on_menu_event is also global, so tray.rs
            // leaves "quit" to this callback to avoid double close-requested.
            app.handle().on_menu_event(|app, event| {
                if event.id().as_ref() == "quit" {
                    crate::quit_guard::handle_quit_click(app, "menu");
                }
            });

            // Focus the main window and buffer early autoclip:// deep links until WebView mounts.
            // Never log the URL because autoclip:// links may carry an API key.
            {
                use tauri_plugin_deep_link::DeepLinkExt;
                let handle = app.handle().clone();
                app.deep_link().on_open_url(move |event| {
                    let urls: Vec<String> = event.urls().into_iter().map(|u| u.to_string()).collect();
                    if !urls.is_empty() {
                        handle.state::<PendingDeepLinks>().push_urls(urls);
                    }
                    if let Some(window) = handle.get_webview_window("main") {
                        let _ = window.unminimize();
                        let _ = window.show();
                        let _ = window.set_focus();
                    }
                });
            }

            // macOS registers the scheme from the bundled Info.plist only.
            // Windows and Linux also register at runtime so dev and portable builds work.
            #[cfg(any(target_os = "windows", target_os = "linux"))]
            {
                use tauri_plugin_deep_link::DeepLinkExt;
                if let Err(_err) = app.deep_link().register_all() {
                    eprintln!("autoclip deep link registration failed");
                }
            }

            let backend_manager = app.state::<BackendManager>();
            match backend_manager.start(app.handle().clone()) {
                Ok(_) => {
                    println!("后端服务启动中");
                }
                Err(e) => {
                    eprintln!("后端服务启动失败: {}", e);
                    eprintln!("应用将继续运行，但某些功能可能不可用");
                    backend_manager.ensure_start_failure_reported(&app.handle(), &e);
                }
            }

            Ok(())
        })
        .build(tauri::generate_context!())
        .expect("error while building tauri application")
        .run(|app, event| match event {
            // Backstop: user-driven exits that still surface as ExitRequested
            // with code=None (e.g. some window-destroy paths). macOS Cmd+Q /
            // app-menu Quit are handled via the custom MenuItem + on_menu_event
            // above — muda's predefined Quit used terminate: with no prevent_exit.
            // Programmatic confirm_quit → AppHandle::exit(0) carries Some(code) — allow it.
            tauri::RunEvent::ExitRequested { api, code, .. } => {
                if crate::quit_guard::should_intercept_exit(
                    crate::quit_guard::is_ready(app),
                    code,
                ) {
                    api.prevent_exit();
                    crate::quit_guard::emit_close_requested(app, "menu");
                }
            }
            #[cfg(target_os = "macos")]
            tauri::RunEvent::Reopen { has_visible_windows, .. } => {
                if !has_visible_windows {
                    if let Some(window) = app.get_webview_window("main") {
                        let _ = window.unminimize();
                        let _ = window.show();
                        let _ = window.set_focus();
                    }
                }
            }
            tauri::RunEvent::Exit => {
                let _ = app.state::<BackendManager>().stop();
            }
            _ => {}
        });
}
