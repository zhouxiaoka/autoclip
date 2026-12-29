use std::path::{Path, PathBuf};

use crate::backend_manager::BackendStatus;
use tauri::{AppHandle, Manager, State};
use tauri_plugin_autostart::AutoLaunchManager;
use tokio::io::AsyncWriteExt;
use tauri_plugin_dialog::DialogExt;

#[tauri::command]
pub async fn start_backend_service(app_handle: AppHandle) -> Result<String, String> {
    tokio::task::spawn_blocking(move || {
        let backend_manager = app_handle.state::<crate::BackendManager>();
        backend_manager
            .start(app_handle.clone())
            .map(|_| "后端服务启动成功".to_string())
    })
    .await
    .map_err(|e| format!("后端任务调度失败: {e}"))?
}

#[tauri::command]
pub async fn stop_backend_service(
    app_handle: AppHandle,
    reason: Option<String>,
) -> Result<String, String> {
    // R16 #42: the updater passes reason="update"; everything else is a user quit/stop.
    let intent = if reason.as_deref() == Some("update") {
        crate::backend_manager::ShutdownIntent::Update
    } else {
        crate::backend_manager::ShutdownIntent::UserQuit
    };
    tokio::task::spawn_blocking(move || {
        let backend_manager = app_handle.state::<crate::BackendManager>();
        backend_manager
            .stop_with_intent(intent)
            .map(|_| "后端服务停止成功".to_string())
    })
    .await
    .map_err(|e| format!("后端任务调度失败: {e}"))?
}

#[tauri::command]
pub async fn restart_backend_service(app_handle: AppHandle) -> Result<String, String> {
    tokio::task::spawn_blocking(move || {
        let backend_manager = app_handle.state::<crate::BackendManager>();
        backend_manager
            .restart(app_handle.clone())
            .map(|_| "后端服务重启成功".to_string())
    })
    .await
    .map_err(|e| format!("后端任务调度失败: {e}"))?
}

#[tauri::command]
pub async fn get_service_status(app_handle: AppHandle) -> Result<BackendStatus, String> {
    let backend_manager = app_handle.state::<crate::BackendManager>();
    Ok(backend_manager.get_status())
}

#[tauri::command]
pub async fn show_main_window(app_handle: AppHandle) -> Result<(), String> {
    if let Some(window) = app_handle.get_webview_window("main") {
        window.show().map_err(|e| e.to_string())?;
        window.set_focus().map_err(|e| e.to_string())?;
        Ok(())
    } else {
        Err("主窗口不存在".to_string())
    }
}

#[tauri::command]
pub async fn quit_app(app_handle: AppHandle) -> Result<(), String> {
    // 停止后端服务（在阻塞线程池执行，避免阻塞 Tokio worker）
    let stop_handle = app_handle.clone();
    let _ = tokio::task::spawn_blocking(move || {
        let backend_manager = stop_handle.state::<crate::BackendManager>();
        let _ = backend_manager.stop();
    })
    .await;

    // 退出应用
    app_handle.exit(0);
    Ok(())
}

#[tauri::command]
pub async fn enable_autostart(manager: State<'_, AutoLaunchManager>) -> Result<bool, String> {
    match manager.enable() {
        Ok(_) => Ok(true),
        Err(e) => Err(format!("启用自动启动失败: {}", e)),
    }
}

#[tauri::command]
pub async fn disable_autostart(manager: State<'_, AutoLaunchManager>) -> Result<bool, String> {
    match manager.disable() {
        Ok(_) => Ok(false),
        Err(e) => Err(format!("禁用自动启动失败: {}", e)),
    }
}

#[tauri::command]
pub async fn is_autostart_enabled(manager: State<'_, AutoLaunchManager>) -> Result<bool, String> {
    match manager.is_enabled() {
        Ok(enabled) => Ok(enabled),
        Err(e) => Err(format!("检查自动启动状态失败: {}", e)),
    }
}

#[derive(serde::Serialize)]
#[serde(rename_all = "camelCase")]
pub struct SavedDownload {
    path: String,
    size_bytes: u64,
}

/// macOS 打包后的页面在 `tauri://localhost`。`<a download>` 会被 WKWebView 取消，
/// 因为没有注册下载回调。这里只允许把本机后端的文件写到原生设置选择的目录（默认「下载」）。

#[tauri::command]
pub async fn hide_to_tray(app_handle: AppHandle) -> Result<(), String> {
    if let Some(window) = app_handle.get_webview_window("main") {
        window.hide().map_err(|e| e.to_string())?;
        Ok(())
    } else {
        Err("主窗口不存在".to_string())
    }
}

#[tauri::command]
pub async fn confirm_quit(app_handle: AppHandle) -> Result<(), String> {
    quit_app(app_handle).await
}

#[tauri::command]
pub async fn reveal_in_folder(app: AppHandle, path: String) -> Result<(), String> {
    tokio::task::spawn_blocking(move || {
        let roots = allowed_reveal_roots(&app);
        let target = validate_reveal_path_in_roots(&path, &roots)?;
        #[cfg(target_os = "macos")]
        {
            std::process::Command::new("open")
                .arg("-R")
                .arg(&target)
                .spawn()
                .map_err(|e| e.to_string())?;
        }
        #[cfg(target_os = "windows")]
        {
            let display_target = strip_windows_verbatim_prefix(&target);
            std::process::Command::new("explorer")
                .arg(format!("/select,{}", display_target.display()))
                .spawn()
                .map_err(|e| e.to_string())?;
        }
        #[cfg(all(unix, not(target_os = "macos")))]
        {
            let dir = target.parent().unwrap_or(&target);
            std::process::Command::new("xdg-open")
                .arg(dir)
                .spawn()
                .map_err(|e| e.to_string())?;
        }
        Ok(())
    })
    .await
    .map_err(|e| format!("打开文件夹失败: {e}"))?
}

/// Strictly validate an external URL before handing it to the OS default browser.
/// Only allows `http://`, `https://`, and `mailto:` schemes; rejects local paths,
/// control characters, oversized strings, and executable/script schemes.
fn validate_external_url(raw: &str) -> Result<String, String> {
    let trimmed = raw.trim();
    if trimmed.is_empty() || trimmed.len() > 8192 {
        return Err("invalid_external_url".to_string());
    }
    if trimmed.chars().any(|ch| ch.is_control()) {
        return Err("invalid_external_url_control_chars".to_string());
    }
    let parsed = reqwest::Url::parse(trimmed).map_err(|_| "invalid_external_url".to_string())?;
    match parsed.scheme() {
        "http" | "https" => {
            if parsed.host_str().unwrap_or("").is_empty() {
                return Err("invalid_external_url_host".to_string());
            }
            Ok(trimmed.to_string())
        }
        "mailto" => Ok(trimmed.to_string()),
        _ => Err("unsupported_external_url_scheme".to_string()),
    }
}

/// Native fallback opener for external browser URLs (used when plugin-shell open fails,
/// e.g. on Windows WebView2 where window.open silently returns null).
#[tauri::command]
pub async fn open_external_url(url: String) -> Result<(), String> {
    let validated = validate_external_url(&url)?;
    tokio::task::spawn_blocking(move || {
        #[cfg(target_os = "windows")]
        {
            use std::os::windows::process::CommandExt;
            const CREATE_NO_WINDOW: u32 = 0x0800_0000;
            std::process::Command::new("rundll32")
                .args(["url.dll,FileProtocolHandler", &validated])
                .creation_flags(CREATE_NO_WINDOW)
                .spawn()
                .map_err(|e| format!("open_external_url_failed: {e}"))?;
        }
        #[cfg(target_os = "macos")]
        {
            std::process::Command::new("open")
                .arg(&validated)
                .spawn()
                .map_err(|e| format!("open_external_url_failed: {e}"))?;
        }
        #[cfg(all(unix, not(target_os = "macos")))]
        {
            std::process::Command::new("xdg-open")
                .arg(&validated)
                .spawn()
                .map_err(|e| format!("open_external_url_failed: {e}"))?;
        }
        Ok(())
    })
    .await
    .map_err(|e| format!("open_external_url_join_failed: {e}"))?
}

fn allowed_reveal_roots(app: &AppHandle) -> Vec<PathBuf> {
    let mut roots = Vec::new();
    if let Ok(prefs) = export_preferences_path(app) {
        if let Ok(Some(configured)) = crate::export_directory::read(&prefs) {
            roots.push(configured);
        }
    }
    if let Ok(downloads) = app.path().download_dir() {
        roots.push(downloads);
    }
    if let Some(app_dir) = crate::telemetry_runtime::app_dir(app.path().data_dir().ok()) {
        roots.push(app_dir);
    }
    roots
}

#[cfg(target_os = "windows")]
fn strip_windows_verbatim_prefix(path: &Path) -> PathBuf {
    let raw = path.to_string_lossy();
    if let Some(stripped) = raw.strip_prefix(r"\\?\") {
        if !stripped.starts_with("UNC\\") {
            return PathBuf::from(stripped);
        }
    }
    path.to_path_buf()
}

fn validate_reveal_path(raw: &str) -> Result<std::path::PathBuf, String> {
    let trimmed = raw.trim();
    if trimmed.is_empty() || trimmed.contains('\0') {
        return Err("文件路径为空或包含非法字符".to_string());
    }
    let path = std::path::PathBuf::from(trimmed);
    if !path.is_absolute() {
        return Err("文件不存在或路径无效".to_string());
    }
    if path
        .components()
        .any(|component| matches!(component, std::path::Component::ParentDir))
    {
        return Err("不允许包含上级目录跳转路径".to_string());
    }
    let canonical = std::fs::canonicalize(&path).map_err(|_| "文件不存在或路径无效".to_string())?;
    if !canonical.is_file() {
        return Err("只能定位已存在的常规文件".to_string());
    }
    Ok(canonical)
}

fn validate_reveal_path_in_roots(raw: &str, allowed_roots: &[PathBuf]) -> Result<PathBuf, String> {
    let canonical = validate_reveal_path(raw)?;
    let canonical_roots: Vec<PathBuf> = allowed_roots
        .iter()
        .filter_map(|root| std::fs::canonicalize(root).ok())
        .collect();
    if canonical_roots.is_empty()
        || !canonical_roots.iter().any(|root| canonical.starts_with(root))
    {
        return Err("文件路径不在允许的导出或应用目录内".to_string());
    }
    Ok(canonical)
}

#[derive(serde::Serialize)]
#[serde(rename_all = "camelCase")]
pub struct ExportDirectoryState {
    configured_path: Option<String>,
    effective_path: String,
}

fn export_preferences_path(app: &AppHandle) -> Result<PathBuf, String> {
    app.path().app_config_dir().map(|dir| dir.join(crate::export_directory::FILE_NAME))
        .map_err(|_| "export_directory_config_unreadable".to_string())
}

#[tauri::command]
pub fn get_export_directory(app: AppHandle) -> Result<ExportDirectoryState, String> {
    let configured = crate::export_directory::read(&export_preferences_path(&app)?)?;
    let effective = match &configured {
        Some(path) => path.clone(),
        None => app.path().download_dir().map_err(|_| "export_directory_unavailable".to_string())?,
    };
    Ok(ExportDirectoryState {
        configured_path: configured.map(|path| path.to_string_lossy().into_owned()),
        effective_path: effective.to_string_lossy().into_owned(),
    })
}

/// The trusted native picker is the only source of a new destination; web requests still pass only a URL.
#[tauri::command]
pub async fn choose_export_directory(app: AppHandle) -> Result<ExportDirectoryState, String> {
    let (sender, receiver) = tokio::sync::oneshot::channel();
    app.dialog().file().pick_folder(move |picked| { let _ = sender.send(picked); });
    let picked = receiver.await.map_err(|_| "export_directory_picker_failed".to_string())?;
    if let Some(picked) = picked {
        let directory = picked.into_path().map_err(|_| "export_directory_unavailable".to_string())?;
        if directory.to_str().is_none() { return Err("export_directory_unavailable".into()); }
        crate::export_directory::save(&export_preferences_path(&app)?, Some(&directory))?;
    }
    get_export_directory(app)
}

#[tauri::command]
pub fn reset_export_directory(app: AppHandle) -> Result<ExportDirectoryState, String> {
    crate::export_directory::save(&export_preferences_path(&app)?, None)?;
    get_export_directory(app)
}

#[tauri::command]
pub async fn save_local_download(app: AppHandle, url: String) -> Result<SavedDownload, String> {
    let status = app.state::<crate::BackendManager>().get_status();
    if !status.is_running || status.port == 0 {
        return Err("后端服务未运行".to_string());
    }
    let parsed = pinned_backend_url(&url, status.port)?;
    let dir = crate::export_directory::destination(&export_preferences_path(&app)?, || {
        app.path().download_dir().map_err(|_| "export_directory_unavailable".to_string())
    })?;
    let response = local_client()?
        .get(parsed)
        .send()
        .await
        .map_err(|e| e.to_string())?;
    if !response.status().is_success() {
        return Err(format!("download failed: {}", response.status()));
    }
    let filename = filename_from_disposition(
        response
            .headers()
            .get(reqwest::header::CONTENT_DISPOSITION)
            .and_then(|value| value.to_str().ok()),
    );
    save_response(response, &dir, &filename).await
}

/// Stream large videos and kits to disk; remove an incomplete download on any error.
async fn save_response(mut response: reqwest::Response, dir: &Path, filename: &str) -> Result<SavedDownload, String> {
    let (path, mut file) = loop {
        let path = unique_download_path(dir, filename);
        match tokio::fs::OpenOptions::new().write(true).create_new(true).open(&path).await {
            Ok(file) => break (path, file),
            Err(error) if error.kind() == std::io::ErrorKind::AlreadyExists => continue,
            Err(error) => return Err(error.to_string()),
        }
    };
    let result = async {
        let mut size_bytes = 0;
        while let Some(chunk) = response.chunk().await.map_err(|e| e.to_string())? {
            file.write_all(&chunk).await.map_err(|e| e.to_string())?;
            size_bytes += chunk.len() as u64;
        }
        if size_bytes == 0 {
            return Err("empty media response".to_string());
        }
        file.flush().await.map_err(|e| e.to_string())?;
        Ok(SavedDownload { path: path.to_string_lossy().into_owned(), size_bytes })
    }.await;
    drop(file); // Windows cannot remove an open file.
    if result.is_err() {
        let _ = tokio::fs::remove_file(&path).await;
    }
    result
}

/// Client for the bundled backend on 127.0.0.1 only (#388). reqwest honours the system proxy
/// (Windows registry / HTTP_PROXY) and 0.11 ignores its local bypass, so with Clash or a company
/// proxy on, "下载成片" went to the proxy and failed. Local downloads never need one.
fn local_client() -> Result<reqwest::Client, String> {
    reqwest::Client::builder()
        .no_proxy()
        .redirect(reqwest::redirect::Policy::none())
        .build()
        .map_err(|e| e.to_string())
}

/// Strictly pin local downloads to `http://127.0.0.1:<BackendStatus.port>` so a compromised
/// WebView script cannot use `save_local_download` for localhost SSRF against unrelated ports.
fn pinned_backend_url(url: &str, expected_port: u16) -> Result<reqwest::Url, String> {
    if expected_port == 0 {
        return Err("only downloads from the active local backend are allowed".into());
    }
    let parsed = reqwest::Url::parse(url).map_err(|e| e.to_string())?;
    let host = parsed.host_str().unwrap_or("");
    if parsed.scheme() == "http"
        && host == "127.0.0.1"
        && parsed.port() == Some(expected_port)
        && parsed.username().is_empty()
        && parsed.password().is_none()
    {
        Ok(parsed)
    } else {
        Err("only downloads from the active local backend are allowed".into())
    }
}

fn filename_from_disposition(header: Option<&str>) -> String {
    let Some(header) = header else {
        return "clip.mp4".into();
    };
    let lower = header.to_ascii_lowercase();
    if let Some(index) = lower.find("filename*=") {
        let rest = header[index + "filename*=".len()..]
            .split(';')
            .next()
            .unwrap_or("")
            .trim()
            .trim_matches('"');
        let encoded = rest.split("''").nth(1).unwrap_or(rest);
        return safe_filename(&percent_decode(encoded));
    }
    if let Some(index) = lower.find("filename=") {
        let rest = header[index + "filename=".len()..]
            .split(';')
            .next()
            .unwrap_or("")
            .trim()
            .trim_matches('"');
        return safe_filename(&percent_decode(rest));
    }
    "clip.mp4".into()
}

fn safe_filename(name: &str) -> String {
    let base = Path::new(name)
        .file_name()
        .and_then(|value| value.to_str())
        .unwrap_or("clip.mp4");
    let cleaned: String = base
        .chars()
        .map(|ch| {
            if ch.is_control() || ch == '/' || ch == '\\' || ch == ':' {
                '_'
            } else {
                ch
            }
        })
        .collect();
    let cleaned = cleaned.trim().trim_start_matches('.');
    if cleaned.is_empty() {
        "clip.mp4".into()
    } else {
        cleaned.into()
    }
}

fn percent_decode(input: &str) -> String {
    let bytes = input.as_bytes();
    let mut out = Vec::with_capacity(bytes.len());
    let mut index = 0;
    while index < bytes.len() {
        if bytes[index] == b'%' && index + 2 < bytes.len() {
            if let Ok(value) = u8::from_str_radix(
                std::str::from_utf8(&bytes[index + 1..index + 3]).unwrap_or(""),
                16,
            ) {
                out.push(value);
                index += 3;
                continue;
            }
        }
        out.push(bytes[index]);
        index += 1;
    }
    String::from_utf8_lossy(&out).into_owned()
}

fn unique_download_path(dir: &Path, filename: &str) -> PathBuf {
    let candidate = dir.join(filename);
    // A dangling symlink still occupies its name: create_new would otherwise retry it forever.
    if candidate.symlink_metadata().is_err() {
        return candidate;
    }
    let stem = Path::new(filename)
        .file_stem()
        .and_then(|value| value.to_str())
        .unwrap_or("clip");
    let ext = Path::new(filename)
        .extension()
        .and_then(|value| value.to_str())
        .map(|value| format!(".{value}"))
        .unwrap_or_default();
    let mut counter = 1;
    loop {
        let next = dir.join(format!("{stem} ({counter}){ext}"));
        if next.symlink_metadata().is_err() {
            return next;
        }
        counter += 1;
    }
}

#[cfg(test)]
mod download_tests {
    use super::{
        filename_from_disposition, local_client, pinned_backend_url, safe_filename, save_response,
        unique_download_path, validate_reveal_path, validate_reveal_path_in_roots,
    };
    use std::path::Path;
    use tokio::io::{AsyncReadExt, AsyncWriteExt};

    async fn response_from_fixture(length: usize) -> reqwest::Response {
        let listener = tokio::net::TcpListener::bind("127.0.0.1:0").await.unwrap();
        let address = listener.local_addr().unwrap();
        tokio::spawn(async move {
            let (mut socket, _) = listener.accept().await.unwrap();
            let mut request = [0; 4096];
            socket.read(&mut request).await.unwrap();
            socket.write_all(format!("HTTP/1.1 200 OK\r\nContent-Length: {length}\r\nConnection: close\r\n\r\n").as_bytes()).await.unwrap();
            for _ in 0..32 {
                socket.write_all(&[42; 8192]).await.unwrap();
            }
        });
        reqwest::Client::builder().no_proxy().build().unwrap()
            .get(format!("http://{address}/kit.zip")).send().await.unwrap()
    }

    #[tokio::test]
    async fn local_download_ignores_a_system_proxy() {
        let listener = tokio::net::TcpListener::bind("127.0.0.1:0").await.unwrap();
        let address = listener.local_addr().unwrap();
        tokio::spawn(async move {
            // Keep serving so a false-green proxied hit cannot starve the no_proxy request.
            loop {
                let Ok((mut socket, _)) = listener.accept().await else { break };
                let mut request = [0; 4096];
                let _ = socket.read(&mut request).await;
                let _ = socket
                    .write_all(b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\nConnection: close\r\n\r\nok")
                    .await;
            }
        });
        // A proxy that refuses every connection, like a stopped Clash left as the system proxy.
        std::env::set_var("HTTP_PROXY", "http://127.0.0.1:9");
        std::env::set_var("http_proxy", "http://127.0.0.1:9");
        // Without .no_proxy() the dead proxy swallows the local request — proves the positive path is real.
        let proxied = reqwest::Client::builder()
            .redirect(reqwest::redirect::Policy::none())
            .build()
            .unwrap()
            .get(format!("http://{address}/clip.mp4"))
            .send()
            .await;
        assert!(proxied.is_err(), "default client must fail through the dead proxy");
        let client = local_client();
        std::env::remove_var("HTTP_PROXY");
        std::env::remove_var("http_proxy");
        let response = client
            .unwrap()
            .get(format!("http://{address}/clip.mp4"))
            .send()
            .await
            .unwrap();
        assert_eq!(response.text().await.unwrap(), "ok");
    }

    #[tokio::test]
    async fn saves_a_chunked_download_without_overwriting() {
        let dir = std::env::temp_dir().join(format!("autoclip-stream-success-{}", std::process::id()));
        std::fs::create_dir_all(&dir).unwrap();
        std::fs::write(dir.join("kit.zip"), b"previous").unwrap();
        let saved = save_response(response_from_fixture(32 * 8192).await, &dir, "kit.zip").await.unwrap();
        assert_eq!(saved.size_bytes, 32 * 8192);
        assert_eq!(std::fs::read(&saved.path).unwrap(), vec![42; 32 * 8192]);
        assert_eq!(std::fs::read(dir.join("kit.zip")).unwrap(), b"previous");
        std::fs::remove_dir_all(dir).unwrap();
    }

    #[tokio::test]
    async fn selected_destination_saves_each_media_kind_and_concurrent_names() {
        let root = std::env::temp_dir().join(format!("autoclip-custom-export-{}", std::process::id()));
        let custom = root.join("成片 folder");
        std::fs::create_dir_all(&custom).unwrap();
        let config = root.join(crate::export_directory::FILE_NAME);
        crate::export_directory::save(&config, Some(&custom)).unwrap();
        let dir = crate::export_directory::destination(&config, || panic!("custom preference must not use Downloads")).unwrap();
        for name in ["视频.mp4", "cover.png", "kit.zip"] {
            let saved = save_response(response_from_fixture(32 * 8192).await, &dir, name).await.unwrap();
            assert_eq!(Path::new(&saved.path).parent().unwrap(), custom);
            assert_eq!(std::fs::read(&saved.path).unwrap().len(), 32 * 8192);
        }
        let first = response_from_fixture(32 * 8192).await;
        let second = response_from_fixture(32 * 8192).await;
        let (a, b) = tokio::join!(save_response(first, &dir, "same.mp4"), save_response(second, &dir, "same.mp4"));
        let (a, b) = (a.unwrap(), b.unwrap());
        assert_ne!(a.path, b.path);
        assert_eq!(std::fs::read(a.path).unwrap().len(), 32 * 8192);
        assert_eq!(std::fs::read(b.path).unwrap().len(), 32 * 8192);
        // An explicitly supplied local pipeline manifest adds end-to-end media/save checks.
        // Without it, all ordinary fixture/concurrency assertions above still execute.
        if let Ok(manifest_path) = std::env::var("AUTOCLIP_NATIVE_PIPELINE_MANIFEST") {
            let manifest: serde_json::Value = serde_json::from_slice(&std::fs::read(manifest_path).unwrap()).unwrap();
            let custom = Path::new(manifest["custom_directory"].as_str().unwrap());
            let config = Path::new(manifest["preferences_file"].as_str().unwrap());
            std::fs::create_dir_all(custom).unwrap();
            if !manifest["restart"].as_bool().unwrap_or(false) {
                crate::export_directory::save(config, Some(custom)).unwrap();
            }
            let restored = crate::export_directory::destination(config, || panic!("a persisted pipeline destination cannot use Downloads")).unwrap();
            assert_eq!(restored, custom);
            let mut results = Vec::new();
            for row in manifest["artifacts"].as_array().unwrap() {
                let row_url = row["url"].as_str().unwrap();
                let port = reqwest::Url::parse(row_url).unwrap().port().unwrap();
                let response = local_client().unwrap().get(pinned_backend_url(row_url, port).unwrap()).send().await.unwrap();
                assert!(response.status().is_success());
                let name = filename_from_disposition(response.headers().get(reqwest::header::CONTENT_DISPOSITION).and_then(|value| value.to_str().ok()));
                let saved = save_response(response, &restored, &name).await.unwrap();
                let expected = std::fs::read(row["expected_file"].as_str().unwrap()).unwrap();
                assert!(!expected.is_empty());
                assert_eq!(Path::new(&saved.path).parent().unwrap(), custom);
                assert_eq!(std::fs::read(&saved.path).unwrap(), expected);
                results.push(serde_json::json!({"kind":row["kind"],"saved_path":saved.path,"expected_file":row["expected_file"],"bytes":saved.size_bytes}));
            }
            if let Some(previous) = manifest["previous_result"].as_str() {
                let previous: serde_json::Value = serde_json::from_slice(&std::fs::read(previous).unwrap()).unwrap();
                for old in previous.as_array().unwrap() {
                    assert_eq!(std::fs::read(old["saved_path"].as_str().unwrap()).unwrap(), std::fs::read(old["expected_file"].as_str().unwrap()).unwrap());
                    assert!(results.iter().all(|new| new["saved_path"] != old["saved_path"]));
                }
            }
            std::fs::write(manifest["result_file"].as_str().unwrap(), serde_json::to_vec_pretty(&results).unwrap()).unwrap();
        }
        std::fs::remove_dir_all(root).unwrap();
    }

    #[tokio::test]
    async fn empty_response_leaves_no_partial_file() {
        let listener = tokio::net::TcpListener::bind("127.0.0.1:0").await.unwrap();
        let address = listener.local_addr().unwrap();
        tokio::spawn(async move {
            let (mut socket, _) = listener.accept().await.unwrap();
            let mut request = [0; 4096];
            socket.read(&mut request).await.unwrap();
            socket.write_all(b"HTTP/1.1 200 OK\r\nContent-Length: 0\r\nConnection: close\r\n\r\n").await.unwrap();
        });
        let response = local_client().unwrap().get(format!("http://{address}/empty")).send().await.unwrap();
        let dir = std::env::temp_dir().join(format!("autoclip-empty-export-{}", std::process::id()));
        std::fs::create_dir_all(&dir).unwrap();
        assert!(save_response(response, &dir, "empty.mp4").await.is_err());
        assert_eq!(std::fs::read_dir(&dir).unwrap().count(), 0);
        std::fs::remove_dir_all(dir).unwrap();
    }

    #[tokio::test]
    async fn removes_a_truncated_download() {
        let dir = std::env::temp_dir().join(format!("autoclip-stream-failure-{}", std::process::id()));
        std::fs::create_dir_all(&dir).unwrap();
        assert!(save_response(response_from_fixture(64 * 8192).await, &dir, "kit.zip").await.is_err());
        assert_eq!(std::fs::read_dir(&dir).unwrap().count(), 0);
        std::fs::remove_dir_all(dir).unwrap();
    }

    #[cfg(unix)]
    #[tokio::test]
    async fn dangling_symlink_names_do_not_block_or_redirect_a_download() {
        use std::os::unix::fs::symlink;
        let dir = std::env::temp_dir().join(format!("autoclip-dangling-export-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&dir);
        std::fs::create_dir_all(&dir).unwrap();
        let missing = dir.join("missing-original.mp4");
        symlink(&missing, dir.join("clip.mp4")).unwrap();
        symlink(&missing, dir.join("clip (1).mp4")).unwrap();
        let outcome = tokio::time::timeout(std::time::Duration::from_secs(2),
            save_response(response_from_fixture(32 * 8192).await, &dir, "clip.mp4")).await;
        let saved = outcome.expect("dangling symlinks must not cause an endless create-new retry").unwrap();
        assert_eq!(Path::new(&saved.path).file_name().unwrap(), "clip (2).mp4");
        assert_eq!(std::fs::read(&saved.path).unwrap(), vec![42; 32 * 8192]);
        assert!(!missing.exists());
        assert!(dir.join("clip.mp4").symlink_metadata().unwrap().file_type().is_symlink());
        assert!(dir.join("clip (1).mp4").symlink_metadata().unwrap().file_type().is_symlink());
        std::fs::remove_dir_all(dir).unwrap();
    }

    #[test]
    fn rejects_remote_custom_scheme_and_unpinned_localhost_ports() {
        // Remote / custom schemes
        assert!(pinned_backend_url("https://example.com/clip.mp4", 56101).is_err());
        assert!(pinned_backend_url("tauri://localhost/api/v1/projects/p/clips/c", 56101).is_err());
        assert!(pinned_backend_url("http://192.168.1.2:56101/api/v1/projects/p/download", 56101).is_err());
        // Localhost SSRF defenses: wrong port, missing port, localhost hostname, userinfo, port 0
        assert!(pinned_backend_url("http://127.0.0.1:9999/api/v1/projects/p/download", 56101).is_err());
        assert!(pinned_backend_url("http://127.0.0.1/api/v1/projects/p/download", 56101).is_err());
        assert!(pinned_backend_url("http://localhost:56101/api/v1/projects/p/download", 56101).is_err());
        assert!(pinned_backend_url("http://user:pass@127.0.0.1:56101/api/v1/projects/p/download", 56101).is_err());
        assert!(pinned_backend_url("http://127.0.0.1:56101/api/v1/projects/p/download", 0).is_err());
        // Exact active backend host & port succeeds
        assert!(pinned_backend_url("http://127.0.0.1:56101/api/v1/projects/p/download?clip_id=c", 56101).is_ok());
    }

    #[test]
    fn reads_utf8_content_disposition_and_strips_path() {
        let header = "attachment; filename*=UTF-8''%E9%9F%A9%E5%9B%BD.mp4";
        assert_eq!(filename_from_disposition(Some(header)), "韩国.mp4");
        assert_eq!(safe_filename("../../etc/passwd"), "passwd");
        assert_eq!(safe_filename(".."), "clip.mp4");
    }

    #[test]
    fn does_not_overwrite_an_existing_download() {
        let dir = std::env::temp_dir().join(format!("autoclip-download-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&dir);
        std::fs::create_dir_all(&dir).unwrap();
        std::fs::write(dir.join("clip.mp4"), b"old").unwrap();
        let path = unique_download_path(&dir, "clip.mp4");
        assert_eq!(path.file_name().unwrap(), "clip (1).mp4");
        let _ = std::fs::remove_dir_all(&dir);
    }

    #[test]
    fn reveal_path_rejects_traversal_directories_and_outside_roots() {
        assert!(validate_reveal_path("").is_err());
        assert!(validate_reveal_path("   ").is_err());
        assert!(validate_reveal_path("relative/file.mp4").is_err());
        assert!(validate_reveal_path("/nonexistent/path/for/autoclip_reveal_test.mp4").is_err());

        let base = std::env::temp_dir().join(format!("autoclip-reveal-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&base);
        let allowed = base.join("exports");
        let outside = base.join("outside");
        std::fs::create_dir_all(&allowed).unwrap();
        std::fs::create_dir_all(&outside).unwrap();

        let file = allowed.join("clip.mp4");
        let outside_file = outside.join("secret.txt");
        std::fs::write(&file, b"ok").unwrap();
        std::fs::write(&outside_file, b"nope").unwrap();

        // Rejects directory target (non-file)
        assert!(validate_reveal_path(allowed.to_str().unwrap()).is_err());
        // Rejects NUL byte and parent-dir traversal (`..`)
        assert!(validate_reveal_path(&format!("{}\0", file.display())).is_err());
        let traversal = format!("{}/../exports/clip.mp4", allowed.display());
        assert!(validate_reveal_path(&traversal).is_err());

        // Accepts canonical regular file
        let expected_canonical = std::fs::canonicalize(&file).unwrap();
        assert_eq!(validate_reveal_path(file.to_str().unwrap()).unwrap(), expected_canonical);

        // Root confinement accepts file inside allowed root and rejects outside file
        assert_eq!(
            validate_reveal_path_in_roots(file.to_str().unwrap(), &[allowed.clone()]).unwrap(),
            expected_canonical
        );
        assert!(validate_reveal_path_in_roots(outside_file.to_str().unwrap(), &[allowed.clone()]).is_err());
        // Fails closed when no allowed roots can be canonicalized
        assert!(validate_reveal_path_in_roots(file.to_str().unwrap(), &[]).is_err());
        let missing_root = base.join("does_not_exist");
        assert!(validate_reveal_path_in_roots(file.to_str().unwrap(), &[missing_root]).is_err());

        let _ = std::fs::remove_dir_all(&base);
    }

    #[test]
    fn validate_external_url_allows_only_safe_web_and_mailto_schemes() {
        use super::validate_external_url;
        assert_eq!(
            validate_external_url("https://chatgpt.com/#settings/ConnectedApps").unwrap(),
            "https://chatgpt.com/#settings/ConnectedApps"
        );
        let oauth = "https://auth.openai.com/oauth/authorize?client_id=abc&redirect_uri=http%3A%2F%2F127.0.0.1%3A1455%2Fcb&state=xyz#login";
        assert_eq!(validate_external_url(oauth).unwrap(), oauth);
        assert_eq!(
            validate_external_url("http://127.0.0.1:8000/docs").unwrap(),
            "http://127.0.0.1:8000/docs"
        );
        assert_eq!(
            validate_external_url("mailto:support@autoclip.app").unwrap(),
            "mailto:support@autoclip.app"
        );

        assert!(validate_external_url("").is_err());
        assert!(validate_external_url("file:///C:/Windows/System32/calc.exe").is_err());
        assert!(validate_external_url("javascript:alert(1)").is_err());
        assert!(validate_external_url("C:\\Windows\\System32\\cmd.exe").is_err());
        assert!(validate_external_url("https://example.com/\r\nSet-Cookie: a=b").is_err());
        assert!(validate_external_url("https://").is_err());
        assert!(validate_external_url("ftp://example.com/file.zip").is_err());
    }
}


/// R2: hold/release system keep-awake (idempotent). Updates tray tooltip when held.
///
/// **Must stay a sync `fn` (P2 #15).** On Windows, `SetThreadExecutionState` is
/// thread-bound; Tauri sync commands run on the main thread, so acquire/release
/// share that thread. Do **not** convert this to `async fn` — that would silently
/// break keep-awake (or leave ES stuck on the wrong thread).
#[tauri::command]
pub fn set_keep_awake(app: tauri::AppHandle, on: bool) -> Result<bool, String> {
    let held = crate::power::set_keep_awake(on)?;
    if let Some(tray) = app.tray_by_id("main-tray") {
        let _ = tray.set_tooltip(Some(crate::power::keep_awake_tooltip(held)));
    }
    Ok(held)
}
