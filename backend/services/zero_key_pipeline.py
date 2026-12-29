"""Zero-LLM split pipeline for external AI subscriptions (Track 2).

Allows host AI agents (Claude Code, Codex CLI, Cursor, Gemini CLI, DeepSeek
Harness, etc.) to use their own subscription quota for transcript analysis,
highlight selection, and copywriting while delegating all local media download,
local transcription, template rendering, cover typography, and publish-kit
packaging to AutoClip with ZERO LLM API calls.
"""
from __future__ import annotations

import hashlib
import json
import re
import shutil
import subprocess
import uuid
from pathlib import Path
from typing import Any, Literal, Optional
from urllib.parse import urlparse

from pydantic import BaseModel, ConfigDict, Field, model_validator

from backend.core.failure_logging import failure_logger
from backend.services.platform_strategy import platform_strategy

logger = failure_logger(__name__)

ALLOWED_VIDEO_SUFFIXES = frozenset({".mp4", ".mov", ".mkv", ".webm", ".avi"})
ALLOWED_URL_DOMAINS = ("youtube.com", "youtu.be", "bilibili.com", "b23.tv")


class ExternalSceneSpec(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    start: float = Field(ge=0)
    end: float = Field(gt=0)
    label: str = Field(default="片段", max_length=120)

    @model_validator(mode="after")
    def valid_range(self):
        if self.end - self.start < 0.5:
            raise ValueError("每个片段时长至少需要 0.5 秒")
        return self


class ExternalClipSpec(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    id: Optional[str] = Field(default=None, pattern=r"^[a-zA-Z0-9_-]{1,64}$")
    title: str = Field(min_length=1, max_length=200)
    start: Optional[float] = Field(default=None, ge=0)
    end: Optional[float] = Field(default=None, gt=0)
    scenes: Optional[list[ExternalSceneSpec]] = Field(default=None, max_length=30)
    hook: str = Field(default="", max_length=120)
    burn_hook: bool = False
    cover_title: str = Field(default="", max_length=120)
    caption: str = Field(default="", max_length=2000)
    tags: list[str] = Field(default_factory=list, max_length=20)

    @model_validator(mode="after")
    def normalize_scenes(self):
        if not self.scenes:
            if self.start is None or self.end is None:
                raise ValueError("每条切片必须提供 start/end 或 scenes 数组")
            self.scenes = [ExternalSceneSpec(start=self.start, end=self.end, label=self.title[:120])]
        return self


class ExternalRenderPlan(BaseModel):
    model_config = ConfigDict(extra="forbid")
    clips: list[ExternalClipSpec] = Field(min_length=1, max_length=20)
    platforms: list[str] = Field(default_factory=lambda: ["douyin"], min_length=1, max_length=16)
    template: Optional[str] = Field(default=None, max_length=80)
    subtitles: bool = True
    brand_outro: bool = False
    # Portrait outputs: crop fills 9:16 (auto); blur keeps the whole frame over a blurred backdrop,
    # for screen recordings, slides and charts whose edges a crop would cut off.
    portrait_layout: Literal["auto", "crop", "blur"] = "auto"


_SRT_TIME_RE = re.compile(
    r"(\d{1,2}):(\d{2}):(\d{2})[,.](\d{3})\s*-->\s*(\d{1,2}):(\d{2}):(\d{2})[,.](\d{3})"
)


def _hms_to_sec(h: str, m: str, s: str, ms: str) -> float:
    return int(h) * 3600 + int(m) * 60 + int(s) + int(ms) / 1000.0


def parse_srt_cues(srt_path: Path) -> list[dict[str, Any]]:
    """Parse an SRT file into compact [{index, start, end, text}] cues."""
    if not srt_path.is_file():
        return []
    raw = srt_path.read_text(encoding="utf-8", errors="replace")
    blocks = re.split(r"\r?\n\r?\n+", raw.strip())
    cues: list[dict[str, Any]] = []
    for block in blocks:
        lines = [ln.strip() for ln in block.splitlines() if ln.strip()]
        if len(lines) < 2:
            continue
        match = None
        time_idx = -1
        for i, line in enumerate(lines[:2]):
            m = _SRT_TIME_RE.search(line)
            if m:
                match = m
                time_idx = i
                break
        if not match:
            continue
        start = round(_hms_to_sec(*match.groups()[:4]), 3)
        end = round(_hms_to_sec(*match.groups()[4:]), 3)
        text = " ".join(lines[time_idx + 1 :]).strip()
        if not text:
            continue
        cues.append({"index": len(cues) + 1, "start": start, "end": end, "text": text})
    return cues


def _validate_source(source: str, srt_path: Optional[str]) -> tuple[Optional[str], Optional[Path], Optional[Path]]:
    parsed = urlparse(source)
    url: Optional[str] = None
    video: Optional[Path] = None
    if parsed.scheme in ("http", "https"):
        host = (parsed.hostname or "").lower()
        if (
            parsed.scheme != "https"
            or parsed.username
            or parsed.password
            or not any(host == d or host.endswith("." + d) for d in ALLOWED_URL_DOMAINS)
        ):
            raise ValueError("仅支持 HTTPS 的 B 站或 YouTube 视频链接")
        url = source
    else:
        video = Path(source).expanduser().resolve()
        if not video.is_file():
            raise FileNotFoundError(f"视频不存在: {video}")
        if video.suffix.lower() not in ALLOWED_VIDEO_SUFFIXES:
            raise ValueError(f"不支持的视频格式: {video.suffix}")

    subtitle: Optional[Path] = None
    if srt_path:
        subtitle = Path(srt_path).expanduser().resolve()
        if not subtitle.is_file() or not (0 < subtitle.stat().st_size <= 4 * 1024 * 1024):
            raise ValueError("字幕文件不存在、为空或超过 4 MB")
    return url, video, subtitle


def _run_local_transcription(video_path: Path, output_srt: Path) -> Optional[str]:
    """Run local ASR (SenseVoice or Whisper) with zero cloud/LLM calls. Returns engine name or None."""
    try:
        from backend.services import sensevoice_runtime

        sv = sensevoice_runtime.status()
        if sv.get("status") == "ready":
            generated_sv = sensevoice_runtime.transcribe(video_path, output=output_srt)
            if generated_sv and Path(generated_sv).is_file() and Path(generated_sv).stat().st_size > 0:
                if Path(generated_sv).resolve() != output_srt.resolve():
                    shutil.copy2(generated_sv, output_srt)
                return "sensevoice_local"
    except Exception as exc:  # noqa: BLE001
        logger.warning("SenseVoice local transcription failed: %s", type(exc).__name__)

    try:
        from backend.utils.speech_recognizer import generate_subtitle_for_video

        generated = generate_subtitle_for_video(video_path, output_path=output_srt, method="auto")
        if generated and Path(generated).is_file() and Path(generated).stat().st_size > 0:
            if Path(generated).resolve() != output_srt.resolve():
                shutil.copy2(generated, output_srt)
            return "whisper_local"
    except Exception as exc:  # noqa: BLE001
        logger.warning("Local ASR transcription failed: %s", type(exc).__name__)
    return None


def _download_source_url(url: str, raw_dir: Path, *, browser: Optional[str] = None) -> tuple[Path, Optional[Path]]:
    """Download an HTTPS YouTube/Bilibili video into raw_dir without calling any LLM."""
    from backend.services.studio import jobs

    downloader = getattr(jobs, "_download_url", None)
    if callable(downloader):
        video_path = downloader(url, raw_dir, browser=browser)
        srt_candidate = raw_dir / "input.srt"
        return Path(video_path), (srt_candidate if srt_candidate.is_file() else None)

    import yt_dlp

    outtmpl = str(raw_dir / "input.%(ext)s")
    ydl_opts: dict[str, Any] = {
        "outtmpl": outtmpl,
        "format": "bestvideo[ext=mp4]+bestaudio[ext=m4a]/best[ext=mp4]/best",
        "merge_output_format": "mp4",
        "quiet": True,
        "no_warnings": True,
        "writesubtitles": True,
        "subtitlesformat": "srt",
    }
    if browser:
        ydl_opts["cookiesfrombrowser"] = (browser,)
    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        info = ydl.extract_info(url, download=True)
        filename = Path(ydl.prepare_filename(info))
        if not filename.is_file():
            mp4 = filename.with_suffix(".mp4")
            if mp4.is_file():
                filename = mp4
    target = raw_dir / "input.mp4"
    if filename.resolve() != target.resolve() and filename.is_file():
        shutil.move(str(filename), str(target))
    srt_files = sorted(raw_dir.glob("*.srt"))
    srt_target = raw_dir / "input.srt"
    if srt_files and not srt_target.is_file():
        shutil.copy2(srt_files[0], srt_target)
    return target, (srt_target if srt_target.is_file() else None)


def _extract_keyframes(video_path: Path, out_dir: Path, duration: float, count: int = 8) -> list[str]:
    """Extract low-res JPEG keyframes for host agents that want visual context."""
    from backend.utils.ffmpeg_utils import get_ffmpeg_path

    if duration <= 0:
        return []
    out_dir.mkdir(parents=True, exist_ok=True)
    ffmpeg = get_ffmpeg_path()
    saved: list[str] = []
    step = duration / max(1, count + 1)
    for idx in range(1, count + 1):
        at = round(step * idx, 2)
        dst = out_dir / f"frame_{idx:02d}_{int(at)}s.jpg"
        cmd = [
            ffmpeg, "-y", "-ss", str(at), "-i", str(video_path),
            "-frames:v", "1", "-vf", "scale=640:-2", "-q:v", "5", str(dst),
        ]
        res = subprocess.run(cmd, stdin=subprocess.DEVNULL, capture_output=True, timeout=20)
        if res.returncode == 0 and dst.is_file():
            saved.append(str(dst))
    return saved


def prepare_media(
    source: str,
    *,
    name: Optional[str] = None,
    srt_path: Optional[str] = None,
    browser: Optional[str] = None,
    transcribe: bool = True,
    extract_keyframes: bool = False,
    max_preview_cues: int = 120,
) -> dict[str, Any]:
    """Step 1 (Zero LLM calls): Ingest video, probe metadata, extract/generate local SRT."""
    from backend.core.database import SessionLocal, create_tables
    from backend.schemas.project import ProjectCreate
    from backend.services.local_runner import RunRequest, place_video
    from backend.services.project_service import ProjectService
    from backend.services.studio import render as studio_render
    from backend.services.studio import store

    url, local_video, subtitle = _validate_source(source, srt_path)
    if browser not in (None, "chrome", "edge", "firefox", "safari"):
        raise ValueError("不支持的浏览器类型")

    create_tables()
    with SessionLocal() as db:
        project = ProjectService(db).create_project(
            ProjectCreate(
                name=name or (local_video.stem if local_video else "Zero-key media"),
                project_type="default",
                source_url=url,
                settings={"zero_key_pipeline": True},
            )
        )
        project_id = str(project.id)
        raw_dir = store.directory(project_id) / "raw"
        raw_dir.mkdir(parents=True, exist_ok=True)

        if url:
            video_file, downloaded_srt = _download_source_url(url, raw_dir, browser=browser)
            if subtitle:
                shutil.copy2(subtitle, raw_dir / "input.srt")
            elif downloaded_srt and downloaded_srt.is_file() and not (raw_dir / "input.srt").is_file():
                shutil.copy2(downloaded_srt, raw_dir / "input.srt")
        else:
            assert local_video is not None
            video_file = Path(
                place_video(
                    RunRequest(
                        video=local_video,
                        srt=subtitle,
                        name=project.name,
                        project_id=project_id,
                        register_db=False,
                    )
                )
            )
        project.video_path = str(video_file)
        db.commit()

    info = studio_render._probe(video_file)
    duration = float(info.get("duration") or 0.0)
    width = int(info.get("width") or 0)
    height = int(info.get("height") or 0)

    srt_file = raw_dir / "input.srt"
    transcription_engine: Optional[str] = "provided" if srt_file.is_file() else None
    if not srt_file.is_file() and transcribe:
        transcription_engine = _run_local_transcription(video_file, srt_file)

    cues = parse_srt_cues(srt_file) if srt_file.is_file() else []
    keyframes = (
        _extract_keyframes(video_file, store.directory(project_id) / "keyframes", duration)
        if extract_keyframes
        else []
    )

    return {
        "ok": True,
        "project_id": project_id,
        "video_path": str(video_file),
        "srt_path": str(srt_file) if srt_file.is_file() else None,
        "transcription_engine": transcription_engine,
        "duration_sec": round(duration, 3),
        "width": width,
        "height": height,
        "cue_count": len(cues),
        "transcript_preview": cues[:max_preview_cues],
        "transcript_truncated": len(cues) > max_preview_cues,
        "keyframes": keyframes,
        "llm_calls": 0,
    }


def _grab_frame_jpeg(video_path: Path, at_sec: float) -> Optional[bytes]:
    from backend.utils.ffmpeg_utils import get_ffmpeg_path

    cmd = [
        get_ffmpeg_path(), "-ss", str(max(0.0, at_sec)), "-i", str(video_path),
        "-frames:v", "1", "-f", "image2pipe", "-vcodec", "mjpeg", "-q:v", "3", "-",
    ]
    res = subprocess.run(cmd, stdin=subprocess.DEVNULL, capture_output=True, timeout=20)
    if res.returncode == 0 and res.stdout:
        return res.stdout
    return None


def _detect_single_frame_face_centre(frame_jpeg: bytes) -> Optional[float]:
    """Best-effort single-frame face center x in [0, 1] using Studio's YuNet detector when installed."""
    try:
        from backend.services.studio import framing
        from backend.services.studio.framing_parts.detection import _detector

        if not framing.is_installed():
            return None
        cv2 = framing.load_cv2()
        import numpy as np

        buf = np.frombuffer(frame_jpeg, dtype=np.uint8)
        img = cv2.imdecode(buf, cv2.IMREAD_COLOR)
        if img is None or img.size == 0:
            return None
        ih, iw = img.shape[:2]
        if iw <= 0 or ih <= 0:
            return None
        det = _detector(cv2, iw, ih)
        if det is None:
            return None
        _, faces = det.detect(img)
        if faces is None or len(faces) == 0:
            return None
        best = max(faces, key=lambda row: float(row[2]) * float(row[3]) * float(row[-1]))
        cx = (float(best[0]) + float(best[2]) * 0.5) / float(iw)
        return max(0.0, min(1.0, round(cx, 4)))
    except Exception:  # noqa: BLE001
        return None


def _resolve_cover_crop_centre(
    frame_jpeg: bytes,
    *,
    draft=None,
    at_sec: float = 0.0,
    src_w: int = 0,
    src_h: int = 0,
) -> Optional[float]:
    """Compute horizontal crop_centre [0, 1] for cover_design from draft track or single-frame face."""
    if draft is not None and getattr(draft, "scenes", None):
        scene = next(
            (s for s in draft.scenes if float(s.start) <= at_sec <= float(s.end)),
            draft.scenes[0],
        )
        crop_x: Optional[float] = None
        track = getattr(scene, "crop_track", None) or []
        if track:
            rel_t = max(0.0, float(at_sec) - float(scene.start))
            active = track[0]
            for pt in track:
                pt_start = float(pt.start if hasattr(pt, "start") else pt.get("start", 0.0))
                if pt_start <= rel_t + 1e-6:
                    active = pt
                else:
                    break
            mode = active.mode if hasattr(active, "mode") else active.get("mode", "crop")
            if mode == "crop":
                crop_x = float(active.crop_x if hasattr(active, "crop_x") else active.get("crop_x", 0.5))
        elif getattr(scene, "crop_x", None) is not None:
            crop_x = float(scene.crop_x)
        if crop_x is not None:
            if src_w > 0 and src_h > 0:
                from backend.services.studio.framing_parts.geometry import window_fraction

                frac = window_fraction(src_w, src_h, 1080, 1920)
                return max(0.0, min(1.0, round(crop_x * (1.0 - frac) + frac * 0.5, 4)))
            return max(0.0, min(1.0, round(crop_x, 4)))
    return _detect_single_frame_face_centre(frame_jpeg)


def _render_local_cover(
    video_path: Path,
    at_sec: float,
    title: str,
    strategy_id: str,
    dst: Path,
    *,
    draft=None,
    src_w: int = 0,
    src_h: int = 0,
) -> Optional[Path]:
    """Generate a local typography cover with zero LLM/image-gen calls."""
    try:
        from backend.services.studio import cover_design

        frame = _grab_frame_jpeg(video_path, at_sec)
        if not frame:
            return None
        w, h = cover_design.size_for(strategy_id)
        lines = cover_design.headline_lines(cover_design.clean_cover_headline(title))
        crop_centre = _resolve_cover_crop_centre(
            frame,
            draft=draft,
            at_sec=at_sec,
            src_w=src_w,
            src_h=src_h,
        )
        img_bytes = cover_design.design(
            frame,
            width=w,
            height=h,
            title_lines=lines,
            crop_centre=crop_centre,
        )
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_bytes(img_bytes)
        return dst
    except Exception as exc:  # noqa: BLE001
        logger.warning("Zero-key local cover skipped: %s", type(exc).__name__)
        return None


def _resolve_project_video(project_id: str) -> Path:
    from backend.services.studio import store

    raw_dir = store.directory(project_id) / "raw"
    for candidate in (raw_dir / "input.mp4", *sorted(raw_dir.glob("input.*"))):
        if candidate.is_file() and candidate.suffix.lower() in ALLOWED_VIDEO_SUFFIXES:
            return candidate
    try:
        from backend.core.database import SessionLocal
        from backend.models.project import Project

        with SessionLocal() as db:
            proj = db.get(Project, project_id)
            if proj and proj.video_path and Path(proj.video_path).is_file():
                return Path(proj.video_path)
    except Exception:  # noqa: BLE001
        pass
    raise FileNotFoundError(f"找不到项目 {project_id} 的源视频，请先调用 prepare_media")


_BUILTIN_TEMPLATE_HINT = "editorial, editorial_landscape, street, news, cinema, classic"


def _resolve_remote_entry_or_raise(requested: str, *, allow_sync: bool = True):
    """Resolve a remote template entry (auto-syncing catalog on miss) or raise actionable ValueError."""
    from backend.services.studio.templates import catalog
    from backend.services.studio.templates.spec import is_valid_template_slug

    if not is_valid_template_slug(requested):
        raise ValueError(
            f"不支持或未安装的剪辑模板: {requested}（内置可用模板: {_BUILTIN_TEMPLATE_HINT}）"
        )
    entry, sync_err = catalog.resolve_remote_entry(requested, allow_sync=allow_sync)
    if entry is not None:
        return entry
    if sync_err:
        raise ValueError(
            f"远程模板目录同步失败，无法查找模板 {requested}（请检查网络后重试，或改用内置模板: {_BUILTIN_TEMPLATE_HINT}）: {sync_err}"
        )
    raise ValueError(
        f"不支持或未安装的剪辑模板: {requested}（已同步远程目录仍未找到；内置可用模板: {_BUILTIN_TEMPLATE_HINT}）"
    )


def _resolve_zero_key_template(
    requested: str | None,
    *,
    aspect: str,
    audience_language: str,
) -> str | None:
    """Resolve an HTML template for zero-key CLI/MCP rendering.

    - ``classic`` explicitly opts out of HTML packaging.
    - Installed styles pass straight through.
    - Known remote catalog entries are auto-installed on demand (gracefully degrading on offline/error).
    - Unknown/forged slugs raise ``ValueError``.
    - Omitted ``template`` invokes ``template_matcher_v2`` for matching aspect ratios.
    """
    from backend.services.studio import template_matcher_v2
    from backend.services.studio.templates import catalog, registry as template_registry
    from backend.services.studio.templates.spec import is_valid_template_slug

    if requested == "classic":
        return "classic"

    fallback = "editorial" if aspect == "portrait" else None

    if requested:
        if template_registry.is_valid_style(requested):
            return requested
        _resolve_remote_entry_or_raise(requested, allow_sync=True)
        try:
            catalog.install_remote_template(requested)
            if template_registry.is_valid_style(requested):
                return requested
        except Exception as exc:  # noqa: BLE001
            logger.warning(
                "Zero-key on-demand install of remote template %s failed (%s); falling back to %s",
                requested,
                type(exc).__name__,
                fallback or "classic",
            )
            return fallback
        return fallback

    # Omitted template: run V2 matcher for portrait outputs (landscape HTML templates arrive in PR 2).
    if aspect != "portrait":
        return None
    signals = {
        "scene": "seated_interview",
        "people": "solo",
        "pace": "calm",
        "captions": "zh" if audience_language == "zh" else "en",
        "duration_bucket": "medium",
    }
    try:
        _ver, candidates = template_matcher_v2.match_templates_v2(
            signals,
            locale=audience_language,
            top_k=3,
        )
    except Exception as exc:  # noqa: BLE001
        logger.debug("Zero-key V2 template matcher skipped: %s", type(exc).__name__)
        candidates = []

    for cand in candidates:
        tid = getattr(cand, "id", None)
        if not tid:
            continue
        if template_registry.is_valid_style(tid):
            return tid
        if is_valid_template_slug(tid) and catalog.get_remote_entry(tid) is not None:
            try:
                catalog.install_remote_template(tid)
                if template_registry.is_valid_style(tid):
                    return tid
            except Exception as exc:  # noqa: BLE001
                logger.warning(
                    "Zero-key V2 matched template %s unavailable (%s); trying next",
                    tid,
                    type(exc).__name__,
                )
    return "editorial"


def _apply_zero_key_portrait_framing(
    video_path: Path,
    draft,
    info: dict[str, Any],
    srt_file: Path | None,
    *,
    warnings_out: list[str] | None = None,
):
    """Apply YuNet speaker tracking + 2-shot auto-fit for portrait layouts when available.

    For `crop` layouts, writes `crop_x` + `crop_track` + `shot_states`.
    For `blur` / `fit` layouts, populates `shot_states` (including `subject_union` for safe
    duo wide-shot zoom) without altering the chosen `blur`/`fit` layout or warning when the
    optional framing runtime is absent.
    """
    if draft.aspect != "portrait" or draft.layout not in ("crop", "blur", "fit"):
        return draft
    src_w = int(info.get("width") or 0)
    src_h = int(info.get("height") or 0)
    if src_w <= 0 or src_h <= 0:
        return draft
    try:
        from backend.services.studio import framing

        if not framing.is_installed():
            if draft.layout == "crop":
                warn_msg = (
                    "竖屏智能取景已回退居中裁切（原因: framing_runtime_missing — "
                    "请先在 AutoClip 桌面端完成一次竖屏自动取景以安装人物识别组件，或确认数据目录下 framing-runtime 已就绪后重试；"
                    "也可改用 --portrait-layout blur 保留完整画面）"
                )
                logger.warning("Zero-key portrait framing skipped (framing_runtime_missing); falling back to center crop")
                if warnings_out is not None and warn_msg not in warnings_out:
                    warnings_out.append(warn_msg)
            return draft
        scans = framing.scan_speakers(video_path, draft.scenes)
        cues = None
        if srt_file is not None and srt_file.is_file():
            try:
                from backend.services.publish_export import _load_srt_entries
                cues = framing.cues_from_entries(_load_srt_entries(srt_file))
            except Exception:  # noqa: BLE001
                cues = None
        result = framing.auto_frame(
            video_path,
            draft,
            src_w,
            src_h,
            window=(1080, 1920),
            scans=scans,
            cues=cues,
        )
        framed_scenes = result.get("scenes") if isinstance(result, dict) else None
        if not framed_scenes or not any(sc.get("faces") or sc.get("has_demo_slide") for sc in framed_scenes):
            return draft
        from backend.services.studio.models import CropPoint, Scene

        by_id = {sc["id"]: sc for sc in framed_scenes if isinstance(sc, dict) and "id" in sc}
        updated_scenes = []
        for scene in draft.scenes:
            track = by_id.get(scene.id)
            if track:
                raw_track = track.get("crop_track")
                if raw_track is not None:
                    validated_track = [
                        pt if isinstance(pt, CropPoint) else CropPoint.model_validate(pt)
                        for pt in raw_track
                    ]
                else:
                    validated_track = scene.crop_track
                scene_payload = {
                    **scene.model_dump(),
                    "shot_states": track.get("shot_states") if track.get("shot_states") is not None else (scene.shot_states or []),
                }
                if draft.layout == "crop":
                    scene_payload.update(
                        crop_x=track.get("crop_x", scene.crop_x),
                        crop_track=validated_track,
                        framing_source="auto",
                        framing_adjusted=False,
                    )
                updated_scenes.append(Scene.model_validate(scene_payload))
            else:
                updated_scenes.append(scene)
        return draft.model_copy(update={"scenes": updated_scenes})
    except Exception as exc:  # noqa: BLE001
        logger.warning("Zero-key portrait framing skipped (%s); keeping default crop", type(exc).__name__)
        return draft


def render_from_plan(
    project_id: str,
    plan_data: dict[str, Any],
    *,
    export_kits: bool = True,
) -> dict[str, Any]:
    """Step 2 (Zero LLM calls): Render clips, local covers, and publish kits from an external plan."""
    from backend.services.studio import publish_kit, render as studio_render, store
    from backend.services.studio.models import Draft, Scene
    from backend.services.studio.templates import catalog, registry as template_registry
    from backend.services.studio.templates.spec import is_valid_template_slug

    from backend.services.studio.bilingual_srt import has_bilingual_entries

    plan = ExternalRenderPlan.model_validate(plan_data)
    video_path = _resolve_project_video(project_id)
    info = studio_render._probe(video_path)
    duration = float(info.get("duration") or 0.0)

    # Fail fast on forged/unknown explicit templates before any render work starts.
    # Auto-syncs the remote catalog once on fresh data-dirs / cache misses (Case 15).
    if plan.template and plan.template != "classic" and not template_registry.is_valid_style(plan.template):
        _resolve_remote_entry_or_raise(plan.template, allow_sync=True)

    # Check the whole request before any clip can write an output.
    render_duration = studio_render._source_duration_for_render(video_path, info)
    prepared_clips = []
    for idx, clip in enumerate(plan.clips, 1):
        clip_id = clip.id or f"clip_{idx}"
        scenes = [
            Scene(id=f"{clip_id}_s{s_idx}", label=sc.label, start=sc.start, end=sc.end)
            for s_idx, sc in enumerate(clip.scenes or [], 1)
        ]
        if duration > 0:
            for sc in scenes:
                if sc.start >= duration:
                    raise ValueError(f"切片 {clip_id} 起点 {sc.start}s 超出视频时长 {duration:.1f}s")
                if sc.end > duration + 0.5:
                    raise ValueError(f"切片 {clip_id} 终点 {sc.end}s 超出视频时长 {duration:.1f}s")
        render_scenes = studio_render.clamp_scenes_to_video_stream(scenes, info)
        studio_render.validate_scenes(render_scenes, render_duration)
        prepared_clips.append((clip_id, clip, scenes))

    strategies = [platform_strategy(platform.strip().lower()) for platform in plan.platforms]
    srt_file = store.directory(project_id) / "raw" / "input.srt"
    out_dir = store.directory(project_id) / "output" / "studio"
    out_dir.mkdir(parents=True, exist_ok=True)

    outputs: list[dict[str, Any]] = []
    top_warnings: list[str] = []
    # Auto-detect imported bilingual cues once per zero-key project.
    # Leave the editor's explicit single-language selection untouched.
    bilingual = bool(
        plan.subtitles and srt_file.is_file() and plan.template != "classic"
        and has_bilingual_entries(studio_render._load_srt_entries(project_id))
    )
    for clip_id, clip, scenes in prepared_clips:
        mid_sec = scenes[0].start + (scenes[0].end - scenes[0].start) * 0.35
        for strategy in strategies:
            platform_id = strategy.id
            aspect = "portrait" if strategy.aspect == "portrait" else ("landscape" if strategy.aspect == "landscape" else "original")
            resolved_template = _resolve_zero_key_template(
                plan.template,
                aspect=aspect,
                audience_language=strategy.audience_language,
            )
            job_id = f"zk_{clip_id}_{platform_id}_{uuid.uuid4().hex[:8]}"
            layout = ("blur" if plan.portrait_layout == "blur" else "crop") if aspect == "portrait" else "fit"
            title_template_version: Literal[1, 2, 3, 4, 5, 6] = (
                2 if strategy.title_style == "editorial"
                else (6 if strategy.title_style in ("pixel", "frosted", "comic") else 1)
            )
            draft = Draft(
                id=f"draft_{clip_id}_{platform_id}",
                title=clip.title,
                hook=clip.hook if clip.burn_hook else "",
                scenes=scenes,
                language="source",  # Never invoke LLM translation inside render_draft.
                aspect=aspect,
                layout=layout,
                subtitles=plan.subtitles,
                subtitle_mode="bilingual" if resolved_template and bilingual else "single",
                subtitle_style=strategy.subtitle_style,
                title_style=strategy.title_style,
                title_template_version=title_template_version,
                title_motion=strategy.title_motion,
                html_template=resolved_template,
            )
            framing_warnings: list[str] = []
            draft = _apply_zero_key_portrait_framing(
                video_path,
                draft,
                info,
                srt_file if srt_file.is_file() else None,
                warnings_out=framing_warnings,
            )
            render_result = studio_render.render_draft(
                project_id,
                video_path,
                draft,
                job_id,
                lambda _pct, _msg="": None,
                brand_outro=plan.brand_outro,
                html_template=resolved_template,
                safe_area=platform_id,
                requested_template=plan.template or resolved_template,
            )
            rendered_video = out_dir / f"{job_id}.mp4"
            try:
                cover_path = _render_local_cover(
                    video_path,
                    mid_sec,
                    clip.cover_title or clip.title,
                    platform_id,
                    out_dir / f"{job_id}_cover.jpg",
                    draft=draft,
                    src_w=int(info.get("width") or 0),
                    src_h=int(info.get("height") or 0),
                )
            except TypeError:
                cover_path = _render_local_cover(
                    video_path,
                    mid_sec,
                    clip.cover_title or clip.title,
                    platform_id,
                    out_dir / f"{job_id}_cover.jpg",
                )
            post = {
                "title": clip.title,
                "caption": clip.caption or clip.title,
                "tags": clip.tags,
            }
            kit_path: Optional[Path] = None
            if export_kits and rendered_video.is_file():
                fp = hashlib.sha256(f"{job_id}:{clip.title}".encode("utf-8")).hexdigest()[:12]
                kit_dir = out_dir / "publish-kits"
                kit_dst = kit_dir / f"{clip_id}-{platform_id}-{fp}.zip"
                publish_kit.export_kit_file(
                    kit_dst,
                    rendered_video,
                    cover_path,
                    post,
                    strategy.label,
                    english=(strategy.audience_language == "en"),
                )
                kit_path = kit_dst

            item_warnings: list[str] = list(framing_warnings)
            if isinstance(render_result, dict):
                for w_msg in render_result.get("warnings") or []:
                    if w_msg and str(w_msg) not in item_warnings:
                        item_warnings.append(str(w_msg))
                tpl_report = render_result.get("template_render")
                tpl_skipped_or_downgraded = isinstance(tpl_report, dict) and (
                    bool(tpl_report.get("downgraded"))
                    or tpl_report.get("outcome") == "skipped"
                    or tpl_report.get("downgrade_reason") == "aspect_mismatch"
                )
                if (
                    tpl_skipped_or_downgraded
                    and (plan.template or resolved_template) not in (None, "classic")
                ):
                    req_tpl = str(tpl_report.get("requested_template") or plan.template or resolved_template)
                    raw_reason = str(tpl_report.get("downgrade_reason") or tpl_report.get("failure_reason") or "unknown")
                    if raw_reason in ("missing_runtime", "runtime", "playwright_unavailable"):
                        warn_msg = (
                            f"模板 {req_tpl} 已降级为 classic（原因: packaging_runtime_missing — "
                            "请安装 Playwright/Chromium 包装组件后重试）"
                        )
                    elif raw_reason == "aspect_mismatch":
                        warn_msg = (
                            f"模板 {req_tpl} 不支持当前画幅（{aspect}），已回退为 classic（原因: aspect_mismatch）"
                        )
                    else:
                        warn_msg = f"模板 {req_tpl} 已降级为 classic（原因: {raw_reason}）"
                    if warn_msg not in item_warnings:
                        item_warnings.append(warn_msg)
                # Keep outputs[].render.warnings in sync with outputs[].warnings so callers
                # inspecting render.warnings never miss downgrade/framing notices (Case 17).
                render_warns = list(render_result.get("warnings") or [])
                for w_msg in item_warnings:
                    if w_msg not in render_warns:
                        render_warns.append(w_msg)
                render_result = {**render_result, "warnings": render_warns}
            for w_msg in item_warnings:
                if w_msg not in top_warnings:
                    top_warnings.append(w_msg)

            outputs.append(
                {
                    "clip_id": clip_id,
                    "platform": platform_id,
                    "job_id": job_id,
                    "title": clip.title,
                    "video_path": str(rendered_video),
                    "cover_path": str(cover_path) if cover_path else None,
                    "kit_path": str(kit_path) if kit_path else None,
                    "post": post,
                    "warnings": item_warnings,
                    "render": render_result,
                }
            )

    return {
        "ok": True,
        "project_id": project_id,
        "outputs": outputs,
        "warnings": top_warnings,
        "clip_count": len(outputs),
        "llm_calls": 0,
    }
