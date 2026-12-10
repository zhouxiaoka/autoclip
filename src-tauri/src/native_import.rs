//! Native desktop video selection and in-place source registration.

use serde::Serialize;
use std::collections::{HashMap, HashSet};
use std::io::Read;
use std::path::{Path, PathBuf};
use std::sync::Mutex;
use std::time::{Duration, Instant};
use tauri::{AppHandle, Manager, State};
use tauri_plugin_dialog::DialogExt;
use tokio::sync::oneshot;

const VIDEO_EXTENSIONS: &[&str] = &[
    "mp4", "mov", "mkv", "webm", "avi", "m4v", "flv", "ts", "mts", "m2ts", "mpg", "mpeg", "wmv",
    "3gp", "ogv", "vob",
];
const SELECTION_TTL: Duration = Duration::from_secs(30 * 60);
const LINK_FAILED: &str = "source_link_failed";

fn source_link_error(status: reqwest::StatusCode) -> String {
    format!("{LINK_FAILED}:{}", status.as_u16())
}

#[derive(Clone)]
struct NativeSelection {
    video_path: PathBuf,
    subtitle_path: Option<PathBuf>,
    name: String,
    size: u64,
    extension: String,
    created: Instant,
}

#[derive(Clone)]
struct NativeSubtitleSelection {
    path: PathBuf,
    created: Instant,
}

#[derive(Default)]
pub struct NativeImportState {
    selections: Mutex<HashMap<String, NativeSelection>>,
    subtitles: Mutex<HashMap<String, NativeSubtitleSelection>>,
}

#[derive(Clone, Debug, Serialize)]
pub struct NativeImportSummary {
    pub selection_id: String,
    pub name: String,
    pub size: u64,
    pub extension: String,
    pub subtitle_name: Option<String>,
}

#[derive(Clone, Debug, Serialize)]
pub struct NativeSubtitleSummary {
    pub selection_id: String,
    pub name: String,
}

#[derive(Clone, Debug, Serialize)]
pub struct NativeDropPayload {
    #[serde(rename = "type")]
    pub event_type: String,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub inspection_id: Option<String>,
    pub candidates: Vec<NativeImportSummary>,
    pub subtitles: Vec<NativeSubtitleSummary>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub error: Option<String>,
}

fn strip_windows_verbatim_prefix(path: PathBuf) -> PathBuf {
    #[cfg(windows)]
    {
        let text = path.to_string_lossy();
        if let Some(rest) = text.strip_prefix(r"\\?\UNC\") {
            return PathBuf::from(format!(r"\\{rest}"));
        }
        if let Some(rest) = text.strip_prefix(r"\\?\") {
            return PathBuf::from(rest.to_string());
        }
    }
    path
}

fn sibling_subtitle(video: &Path) -> Option<PathBuf> {
    let parent = video.parent()?;
    let stem = video.file_stem()?.to_string_lossy();
    let mut matches = std::fs::read_dir(parent)
        .ok()?
        .filter_map(Result::ok)
        .map(|entry| entry.path())
        .filter(|path| {
            path.is_file()
                && path
                    .extension()
                    .and_then(|value| value.to_str())
                    .is_some_and(|value| value.eq_ignore_ascii_case("srt"))
                && path
                    .file_stem()
                    .and_then(|value| value.to_str())
                    .is_some_and(|value| value.eq_ignore_ascii_case(&stem))
                && path
                    .metadata()
                    .is_ok_and(|metadata| metadata.len() > 0 && metadata.len() <= 2 * 1024 * 1024)
        })
        .collect::<Vec<_>>();
    matches.sort_by_key(|path| {
        let exact = path.file_stem().and_then(|v| v.to_str()) == Some(stem.as_ref());
        (!exact, path.file_name().map(|v| v.to_owned()))
    });
    matches.into_iter().next()
}

fn inspect_path(raw: &Path) -> Result<NativeSelection, String> {
    if !raw.is_absolute() {
        return Err("source_import_requires_absolute_path".to_string());
    }
    let canonical = std::fs::canonicalize(raw).map_err(|_| "source_file_missing".to_string())?;
    let canonical = strip_windows_verbatim_prefix(canonical);
    let metadata =
        std::fs::metadata(&canonical).map_err(|_| "source_file_unreadable".to_string())?;
    if !metadata.is_file() {
        return Err("source_is_not_a_file".to_string());
    }
    let extension = canonical
        .extension()
        .and_then(|value| value.to_str())
        .unwrap_or_default()
        .to_ascii_lowercase();
    if !VIDEO_EXTENSIONS.iter().any(|allowed| *allowed == extension) {
        return Err("source_type_unsupported".to_string());
    }
    let name = canonical
        .file_name()
        .and_then(|value| value.to_str())
        .unwrap_or("video")
        .to_string();
    Ok(NativeSelection {
        video_path: canonical.clone(),
        subtitle_path: sibling_subtitle(&canonical),
        name,
        size: metadata.len(),
        extension,
        created: Instant::now(),
    })
}

fn token() -> Result<String, String> {
    let mut bytes = [0u8; 16];
    getrandom::getrandom(&mut bytes).map_err(|_| "source_selection_id_unavailable".to_string())?;
    Ok(bytes.iter().map(|value| format!("{value:02x}")).collect())
}

fn summary(selection_id: String, selection: &NativeSelection) -> NativeImportSummary {
    NativeImportSummary {
        selection_id,
        name: selection.name.clone(),
        size: selection.size,
        extension: selection.extension.clone(),
        subtitle_name: selection
            .subtitle_path
            .as_ref()
            .and_then(|path| path.file_name())
            .and_then(|value| value.to_str())
            .map(ToOwned::to_owned),
    }
}

fn prune_expired(selections: &mut HashMap<String, NativeSelection>) {
    selections.retain(|_, value| value.created.elapsed() <= SELECTION_TTL);
}

fn prune_subtitles(selections: &mut HashMap<String, NativeSubtitleSelection>) {
    selections.retain(|_, value| value.created.elapsed() <= SELECTION_TTL);
}

fn store_paths(
    state: &NativeImportState,
    paths: impl IntoIterator<Item = PathBuf>,
) -> Result<Vec<NativeImportSummary>, String> {
    let mut unique = Vec::<NativeSelection>::new();
    let mut seen = HashSet::<PathBuf>::new();
    let mut first_error = None;
    for path in paths {
        match inspect_path(&path) {
            Ok(selection) => {
                if seen.insert(selection.video_path.clone()) {
                    unique.push(selection);
                }
            }
            Err(error) => {
                first_error.get_or_insert(error);
            }
        }
    }
    if unique.is_empty() {
        return Err(first_error.unwrap_or_else(|| "source_import_empty".to_string()));
    }
    let mut selections = state
        .selections
        .lock()
        .map_err(|_| "source_selection_state_unavailable".to_string())?;
    prune_expired(&mut selections);
    let mut out = Vec::with_capacity(unique.len());
    for selection in unique {
        let id = token()?;
        out.push(summary(id.clone(), &selection));
        selections.insert(id, selection);
    }
    Ok(out)
}

#[tauri::command]
pub async fn pick_native_import_files(
    app: AppHandle,
    state: State<'_, NativeImportState>,
) -> Result<Vec<NativeImportSummary>, String> {
    let (sender, receiver) = oneshot::channel();
    app.dialog()
        .file()
        .add_filter("Video", VIDEO_EXTENSIONS)
        .pick_files(move |picked| {
            let _ = sender.send(picked);
        });
    let picked = receiver
        .await
        .map_err(|_| "source_picker_cancelled".to_string())?
        .unwrap_or_default();
    let paths = picked
        .into_iter()
        .filter_map(|path| path.into_path().ok())
        .collect::<Vec<_>>();
    store_paths(&state, paths)
}

fn inspect_subtitle(raw: &Path) -> Result<(NativeSubtitleSelection, String), String> {
    if !raw.is_absolute() {
        return Err("source_import_requires_absolute_path".to_string());
    }
    let canonical = strip_windows_verbatim_prefix(
        std::fs::canonicalize(raw).map_err(|_| "subtitle_file_missing".to_string())?,
    );
    let metadata =
        std::fs::metadata(&canonical).map_err(|_| "subtitle_file_unreadable".to_string())?;
    if !metadata.is_file()
        || !canonical
            .extension()
            .and_then(|value| value.to_str())
            .is_some_and(|value| value.eq_ignore_ascii_case("srt"))
        || metadata.len() == 0
        || metadata.len() > 2 * 1024 * 1024
    {
        return Err("subtitle_file_invalid".to_string());
    }
    let name = canonical
        .file_name()
        .and_then(|value| value.to_str())
        .unwrap_or("subtitle.srt")
        .to_string();
    Ok((
        NativeSubtitleSelection {
            path: canonical,
            created: Instant::now(),
        },
        name,
    ))
}

fn store_subtitles(
    state: &NativeImportState,
    subtitles: Vec<(NativeSubtitleSelection, String)>,
) -> Result<Vec<NativeSubtitleSummary>, String> {
    if subtitles.is_empty() {
        return Ok(Vec::new());
    }
    let mut selections = state
        .subtitles
        .lock()
        .map_err(|_| "source_selection_state_unavailable".to_string())?;
    prune_subtitles(&mut selections);
    let mut out = Vec::with_capacity(subtitles.len());
    for (selection, name) in subtitles {
        let selection_id = token()?;
        out.push(NativeSubtitleSummary {
            selection_id: selection_id.clone(),
            name,
        });
        selections.insert(selection_id, selection);
    }
    Ok(out)
}

pub fn observe_native_drop(state: &NativeImportState, paths: &[PathBuf]) -> NativeDropPayload {
    let mut videos = Vec::new();
    let mut subtitles = Vec::new();
    let mut first_error = None;
    let mut seen_videos = HashSet::new();
    for path in paths {
        let is_subtitle = path
            .extension()
            .and_then(|value| value.to_str())
            .is_some_and(|value| value.eq_ignore_ascii_case("srt"));
        if is_subtitle {
            match inspect_subtitle(path) {
                Ok(selection) => subtitles.push(selection),
                Err(error) => {
                    first_error.get_or_insert(error);
                }
            }
        } else {
            match inspect_path(path) {
                Ok(selection) => {
                    if seen_videos.insert(selection.video_path.clone()) {
                        videos.push(selection);
                    }
                }
                Err(error) => {
                    first_error.get_or_insert(error);
                }
            }
        }
    }

    let mut candidates = Vec::new();
    for selection in videos {
        match token() {
            Ok(selection_id) => {
                let item = summary(selection_id.clone(), &selection);
                if let Ok(mut selections) = state.selections.lock() {
                    prune_expired(&mut selections);
                    selections.insert(selection_id, selection);
                    candidates.push(item);
                } else {
                    first_error
                        .get_or_insert_with(|| "source_selection_state_unavailable".to_string());
                    break;
                }
            }
            Err(error) => {
                first_error.get_or_insert(error);
                break;
            }
        }
    }
    // A video candidate already carries its Rust-observed same-stem subtitle.
    // Subtitle-only drops are tokenized separately for the single-file picker.
    let subtitles = if candidates.is_empty() {
        store_subtitles(state, subtitles).unwrap_or_else(|error| {
            first_error.get_or_insert(error);
            Vec::new()
        })
    } else {
        Vec::new()
    };
    let empty = candidates.is_empty() && subtitles.is_empty();
    NativeDropPayload {
        event_type: "drop".to_string(),
        inspection_id: None,
        candidates,
        subtitles,
        error: if empty {
            Some(first_error.unwrap_or_else(|| "source_import_empty".to_string()))
        } else {
            first_error
        },
    }
}

pub fn drag_payload(event_type: &str) -> NativeDropPayload {
    NativeDropPayload {
        event_type: event_type.to_string(),
        inspection_id: None,
        candidates: Vec::new(),
        subtitles: Vec::new(),
        error: None,
    }
}

pub fn inspection_token() -> Result<String, String> {
    token()
}

pub fn inspection_start_payload(inspection_id: String) -> NativeDropPayload {
    NativeDropPayload {
        event_type: "inspect_start".to_string(),
        inspection_id: Some(inspection_id),
        candidates: Vec::new(),
        subtitles: Vec::new(),
        error: None,
    }
}

pub fn inspection_error_payload(error: String) -> NativeDropPayload {
    NativeDropPayload {
        event_type: "drop".to_string(),
        inspection_id: None,
        candidates: Vec::new(),
        subtitles: Vec::new(),
        error: Some(error),
    }
}

#[tauri::command]
pub fn read_native_subtitle(
    state: State<'_, NativeImportState>,
    selection_id: String,
) -> Result<tauri::ipc::Response, String> {
    let mut selections = state
        .subtitles
        .lock()
        .map_err(|_| "source_selection_state_unavailable".to_string())?;
    prune_subtitles(&mut selections);
    let selection = selections
        .remove(&selection_id)
        .ok_or_else(|| "source_selection_expired".to_string())?;
    let mut bytes = Vec::with_capacity(2 * 1024 * 1024);
    std::fs::File::open(selection.path)
        .and_then(|file| {
            file.take((2 * 1024 * 1024 + 1) as u64)
                .read_to_end(&mut bytes)
        })
        .map_err(|_| "subtitle_file_unreadable".to_string())?;
    if bytes.is_empty() || bytes.len() > 2 * 1024 * 1024 {
        return Err("subtitle_file_invalid".to_string());
    }
    Ok(tauri::ipc::Response::new(bytes))
}

#[tauri::command]
pub fn discard_native_import_selections(
    state: State<'_, NativeImportState>,
    selection_ids: Vec<String>,
) -> Result<(), String> {
    let mut selections = state
        .selections
        .lock()
        .map_err(|_| "source_selection_state_unavailable".to_string())?;
    for id in &selection_ids {
        selections.remove(id);
    }
    if let Ok(mut subtitles) = state.subtitles.lock() {
        for id in &selection_ids {
            subtitles.remove(id);
        }
    }
    Ok(())
}

#[tauri::command]
pub async fn link_native_import_item(
    app: AppHandle,
    state: State<'_, NativeImportState>,
    queue_item_id: String,
    selection_id: String,
    defer_ready: bool,
) -> Result<serde_json::Value, String> {
    let selection = {
        let mut selections = state
            .selections
            .lock()
            .map_err(|_| "source_selection_state_unavailable".to_string())?;
        prune_expired(&mut selections);
        selections
            .get(&selection_id)
            .cloned()
            .ok_or_else(|| "source_selection_expired".to_string())?
    };
    let (port, local_token) = app
        .state::<crate::BackendManager>()
        .local_service_credentials()
        .ok_or_else(|| "backend_unavailable".to_string())?;
    let client = reqwest::Client::builder()
        .no_proxy()
        .redirect(reqwest::redirect::Policy::none())
        .timeout(Duration::from_secs(30))
        .build()
        .map_err(|_| LINK_FAILED.to_string())?;
    let response = client
        .post(format!("http://127.0.0.1:{port}/internal/import/link-sources"))
        .header("X-Autoclip-Local-Token", local_token)
        .json(&serde_json::json!({
            "items": [{
                "item_id": queue_item_id,
                "video_path": selection.video_path.to_string_lossy(),
                "subtitle_path": selection.subtitle_path.as_ref().map(|path| path.to_string_lossy()),
                "defer_ready": defer_ready,
            }]
        }))
        .send()
        .await
        .map_err(|_| LINK_FAILED.to_string())?;
    let status = response.status();
    let body = response.text().await.map_err(|_| LINK_FAILED.to_string())?;
    if !status.is_success() {
        return Err(source_link_error(status));
    }
    let value: serde_json::Value =
        serde_json::from_str(&body).map_err(|_| LINK_FAILED.to_string())?;
    if let Ok(mut selections) = state.selections.lock() {
        selections.remove(&selection_id);
    }
    Ok(value)
}

/*
 * Native picker and OS drop are the only producers of selection tokens. The
 * frontend can consume or discard a token, but it cannot turn an arbitrary path
 * string into import authority.
 */
#[cfg(test)]
mod tests {
    use super::{
        inspect_path, inspect_subtitle, inspection_start_payload, inspection_token,
        observe_native_drop, sibling_subtitle, store_paths, strip_windows_verbatim_prefix,
        NativeImportState,
    };
    use std::fs;
    use std::path::PathBuf;

    fn sandbox(name: &str) -> PathBuf {
        let path = std::env::temp_dir().join(format!(
            "autoclip-native-import-{name}-{}",
            std::process::id()
        ));
        let _ = fs::remove_dir_all(&path);
        fs::create_dir_all(&path).unwrap();
        path
    }

    #[test]
    fn matches_case_insensitive_srt_for_chinese_space_path() {
        let root = sandbox("chinese-srt");
        let video = root.join("中文 视频.FLV");
        let subtitle = root.join("中文 视频.SRT");
        fs::write(&video, b"FLV").unwrap();
        fs::write(
            &subtitle,
            "1\n00:00:00,000 --> 00:00:01,000\n你好\n".as_bytes(),
        )
        .unwrap();
        assert_eq!(sibling_subtitle(&video), Some(subtitle));
        let selected = inspect_path(&video).unwrap();
        assert_eq!(selected.extension, "flv");
        fs::remove_dir_all(root).unwrap();
    }

    #[test]
    fn strips_only_windows_verbatim_prefixes() {
        let path = PathBuf::from(r"\\?\C:\媒体\clip.FLV");
        let stripped = strip_windows_verbatim_prefix(path);
        if cfg!(windows) {
            assert_eq!(stripped, PathBuf::from(r"C:\媒体\clip.FLV"));
        }
        assert_eq!(
            strip_windows_verbatim_prefix(PathBuf::from(r"C:\媒体\clip.FLV")),
            PathBuf::from(r"C:\媒体\clip.FLV")
        );
    }

    #[test]
    fn stores_one_opaque_selection_per_remaining_candidate() {
        let root = sandbox("opaque-selections");
        let first = root.join("第一条.mp4");
        let second = root.join("第二条.MKV");
        fs::write(&first, b"one").unwrap();
        fs::write(&second, b"two").unwrap();
        let state = NativeImportState::default();
        let summaries = store_paths(&state, vec![first, second]).unwrap();
        assert_eq!(summaries.len(), 2);
        assert_ne!(summaries[0].selection_id, summaries[1].selection_id);
        assert_eq!(state.selections.lock().unwrap().len(), 2);
        state
            .selections
            .lock()
            .unwrap()
            .remove(&summaries[0].selection_id);
        assert_eq!(state.selections.lock().unwrap().len(), 1);
        fs::remove_dir_all(root).unwrap();
    }

    #[test]
    fn native_drop_signing_returns_only_metadata_and_tokens() {
        let root = sandbox("native-drop");
        let video = root.join("直播 回放.FLV");
        let subtitle = root.join("直播 回放.SRT");
        fs::write(&video, b"video").unwrap();
        fs::write(
            &subtitle,
            "1\n00:00:00,000 --> 00:00:01,000\n你好\n".as_bytes(),
        )
        .unwrap();
        let state = NativeImportState::default();
        let payload = observe_native_drop(&state, &[video.clone(), subtitle.clone()]);
        assert_eq!(payload.candidates.len(), 1);
        assert!(payload.subtitles.is_empty());
        assert_eq!(payload.candidates[0].selection_id.len(), 32);
        assert!(payload.candidates[0].subtitle_name.is_some());
        let serialized = serde_json::to_string(&payload).unwrap();
        assert!(!serialized.contains(&root.to_string_lossy().to_string()));
        fs::remove_dir_all(root).unwrap();
    }

    #[test]
    fn subtitle_only_native_drop_receives_an_opaque_token() {
        let root = sandbox("native-subtitle-drop");
        let subtitle = root.join("手动 字幕.SRT");
        fs::write(
            &subtitle,
            "1\n00:00:00,000 --> 00:00:01,000\n你好\n".as_bytes(),
        )
        .unwrap();
        assert!(inspect_subtitle(&subtitle).is_ok());
        let state = NativeImportState::default();
        let payload = observe_native_drop(&state, &[subtitle]);
        assert!(payload.candidates.is_empty());
        assert_eq!(payload.subtitles.len(), 1);
        assert_eq!(payload.subtitles[0].selection_id.len(), 32);
        fs::remove_dir_all(root).unwrap();
    }

    #[test]
    fn native_selection_tokens_expire() {
        let root = sandbox("expired-selection");
        let video = root.join("expired.mp4");
        fs::write(&video, b"video").unwrap();
        let state = NativeImportState::default();
        let summary = store_paths(&state, vec![video]).unwrap().remove(0);
        {
            let mut selections = state.selections.lock().unwrap();
            selections.get_mut(&summary.selection_id).unwrap().created = std::time::Instant::now()
                - super::SELECTION_TTL
                - std::time::Duration::from_secs(1);
            super::prune_expired(&mut selections);
            assert!(selections.is_empty());
        }
        fs::remove_dir_all(root).unwrap();
    }

    #[test]
    fn drop_inspection_start_carries_an_opaque_identifier() {
        let inspection_id = inspection_token().unwrap();
        let payload = inspection_start_payload(inspection_id.clone());
        assert_eq!(inspection_id.len(), 32);
        assert_eq!(
            payload.inspection_id.as_deref(),
            Some(inspection_id.as_str())
        );
        assert!(payload.candidates.is_empty() && payload.subtitles.is_empty());
    }

    #[test]
    fn source_link_failure_is_reduced_to_a_status_code() {
        let private = r"C:\Users\alice\私人 目录\video.FLV";
        let body = format!("{{\"detail\":{{\"message\":\"{private}\"}}}}");
        let safe = super::source_link_error(reqwest::StatusCode::UNPROCESSABLE_ENTITY);

        assert!(body.contains(private));
        assert_eq!(safe, "source_link_failed:422");
        assert!(!safe.contains(r"C:\"));
        assert!(!safe.contains(private));
    }
}
