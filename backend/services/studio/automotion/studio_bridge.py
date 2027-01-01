"""Studio Product UX, Template-Fusion (`render_draft`), and Jianying/CapCut NLE Export Bridge."""
from __future__ import annotations

import errno
import json
import logging
import os
import shutil
import subprocess
import tempfile
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Literal, Sequence

logger = logging.getLogger(__name__)

from backend.services.studio.automotion.contracts import (
    AutoMotionUXMode,
    CapabilityTier,
    PipelineRunResult,
    StudioAutoMotionOptions,
    StyleFamilyOverride,
)
# Lazily resolved so importing studio_bridge on portable Python (without numpy/Pillow)
# never fails; tests may still monkeypatch ``studio_bridge.AutoMotionV8Engine``,
# ``studio_bridge.AutoMotionV10Engine``, or ``studio_bridge.AutoMotionV11Engine``.
AutoMotionV8Engine: Any = None
AutoMotionV10Engine: Any = None
AutoMotionV11Engine: Any = None


def _get_automotion_engine_cls() -> Any:
    if AutoMotionV8Engine is not None:
        return AutoMotionV8Engine
    if AutoMotionV10Engine is not None:
        return AutoMotionV10Engine
    if AutoMotionV11Engine is not None:
        return AutoMotionV11Engine
    from backend.services.studio.automotion.v11.engine import AutoMotionV11Engine as _EngineCls

    return _EngineCls

_TEMPLATE_BRAND_DEFAULTS: dict[str, dict[str, Any]] = {
    "editorial": {"primary_color": "#C84B31", "safe_bottom_px": 1480},
    "cinema": {"primary_color": "#D97706", "safe_bottom_px": 1480},
    "news": {"primary_color": "#B91C1C", "safe_bottom_px": 1340},
    "street": {"primary_color": "#D97706", "safe_bottom_px": 1270},
    "minimal": {"primary_color": "#1D4ED8", "safe_bottom_px": 1500},
    "classic": {"primary_color": "#C84B31", "safe_bottom_px": 1480},
}

_SAFE_AREA_CEILINGS_PX: dict[str, int] = {
    "xiaohongshu": 1480,
    "douyin": 1420,
    "tiktok": 1420,
    "youtube_shorts": 1460,
    "shorts": 1460,
    "instagram_reels": 1450,
    "reels": 1450,
}

_VALID_STYLE_FAMILIES: set[str] = {
    "auto",
    "archival_paper",
    "darkroom_journalism",
    "swiss_schematic",
    "poster_callout",
}
_VALID_UX_MODES: set[str] = {"adaptive_director", "brand_shell_fusion", "off"}
_VALID_TIERS: set[str] = {"flagship", "balanced", "local_safe"}


def _sec_to_us(sec: float) -> int:
    return max(0, round(max(0.0, float(sec)) * 1_000_000))


def resolve_studio_template_brand_kit(
    requested_template: str | None = None,
    *,
    user_brand_kit: dict[str, Any] | None = None,
    safe_area: str = "xiaohongshu",
) -> dict[str, Any]:
    """Merge Studio template defaults, user BrandKit colors, and platform subtitle safe bounds."""
    tmpl_key = str(requested_template or "").strip().lower()
    tmpl_defaults = _TEMPLATE_BRAND_DEFAULTS.get(tmpl_key, {})
    area_key = str(safe_area or "xiaohongshu").strip().lower()
    area_ceiling = _SAFE_AREA_CEILINGS_PX.get(area_key, 1480)
    tmpl_ceiling = int(tmpl_defaults.get("safe_bottom_px", 1480))

    kit = dict(user_brand_kit or {})
    raw_sb = kit.get("safe_bottom_px")
    if isinstance(raw_sb, (int, float)) and 900 <= int(raw_sb) <= 1560:
        safe_bottom_px = min(int(raw_sb), area_ceiling)
    else:
        safe_bottom_px = min(tmpl_ceiling, area_ceiling, 1540)

    primary_hex = str(
        kit.get("primary_color")
        or kit.get("accent_color")
        or tmpl_defaults.get("primary_color")
        or "#C84B31"
    ).strip()

    merged: dict[str, Any] = {
        **kit,
        "template_id": tmpl_key or str(kit.get("template_id") or "adaptive"),
        "safe_area": area_key,
        "safe_bottom_px": safe_bottom_px,
        "primary_color": primary_hex,
        "accent_color": str(kit.get("accent_color") or primary_hex),
    }
    return merged


def options_from_studio_render_request(
    *,
    features: dict[str, Any] | None = None,
    requested_template: str | None = None,
    brand_kit: dict[str, Any] | None = None,
    safe_area: str = "xiaohongshu",
    default_tier: CapabilityTier = "balanced",
) -> StudioAutoMotionOptions:
    """Adapt Studio `render_draft` parameters into a typed `StudioAutoMotionOptions` contract."""
    feat = dict(features or {})
    nested = feat.get("automotion") if isinstance(feat.get("automotion"), dict) else {}

    if feat.get("automotion") is False or feat.get("enable_automotion") is False:
        raw_mode = "off"
    else:
        raw_mode = str(
            nested.get("mode")
            or feat.get("automotion_mode")
            or (
                "brand_shell_fusion"
                if (
                    (requested_template and str(requested_template).strip().lower() in {"editorial", "cinema", "news", "street", "minimal"})
                    or (brand_kit and (brand_kit.get("primary_color") or brand_kit.get("accent_color")))
                )
                else "adaptive_director"
            )
        ).strip().lower()

    ux_mode: AutoMotionUXMode = (
        raw_mode if raw_mode in _VALID_UX_MODES else "adaptive_director"  # type: ignore[assignment]
    )

    raw_family = str(
        nested.get("style_family_override")
        or feat.get("style_family_override")
        or "auto"
    ).strip().lower()
    style_family: StyleFamilyOverride = (
        raw_family if raw_family in _VALID_STYLE_FAMILIES else "auto"  # type: ignore[assignment]
    )

    raw_tier = str(
        nested.get("capability_tier")
        or feat.get("capability_tier")
        or default_tier
    ).strip().lower()
    tier: CapabilityTier = (
        raw_tier if raw_tier in _VALID_TIERS else default_tier  # type: ignore[assignment]
    )

    disabled_raw = nested.get("disabled_cue_ids") or feat.get("disabled_cue_ids") or []
    disabled_ids = [str(x) for x in disabled_raw if str(x).strip()]

    overrides_raw = nested.get("cue_headline_overrides") or feat.get("cue_headline_overrides") or {}
    headline_overrides = (
        {str(k): str(v) for k, v in overrides_raw.items() if str(k).strip() and str(v).strip()}
        if isinstance(overrides_raw, dict)
        else {}
    )

    input_kit = nested.get("brand_kit") if isinstance(nested.get("brand_kit"), dict) else brand_kit
    resolved_kit = (
        resolve_studio_template_brand_kit(
            requested_template,
            user_brand_kit=input_kit,
            safe_area=safe_area,
        )
        if (ux_mode == "brand_shell_fusion" or requested_template or input_kit)
        else None
    )

    return StudioAutoMotionOptions(
        mode=ux_mode,
        style_family_override=style_family,
        brand_kit=resolved_kit,
        disabled_cue_ids=disabled_ids,
        cue_headline_overrides=headline_overrides,
        capability_tier=tier,
    )


def render_studio_draft_with_automotion(
    video_path: str | Path,
    *,
    output_mp4_path: str | Path,
    srt_path: str | Path | None = None,
    raw_srt_text: str = "",
    title: str = "",
    description: str = "",
    features: dict[str, Any] | None = None,
    options: StudioAutoMotionOptions | None = None,
    requested_template: str | None = None,
    brand_kit: dict[str, Any] | None = None,
    safe_area: str = "xiaohongshu",
    work_dir: str | Path | None = None,
    engine: AutoMotionV8Engine | None = None,
    render_timeline_sheet: bool = False,
) -> PipelineRunResult:
    """High-level Studio `render_draft` bridge supporting `adaptive_director` & `brand_shell_fusion`."""
    resolved_options = options or options_from_studio_render_request(
        features=features,
        requested_template=requested_template,
        brand_kit=brand_kit,
        safe_area=safe_area,
    )
    if resolved_options.mode == "brand_shell_fusion" and not resolved_options.brand_kit:
        resolved_options = resolved_options.model_copy(
            update={
                "brand_kit": resolve_studio_template_brand_kit(
                    requested_template,
                    user_brand_kit=brand_kit,
                    safe_area=safe_area,
                )
            }
        )

    runner = engine or _get_automotion_engine_cls()(capability_tier=resolved_options.capability_tier)
    return runner.run_clip(
        video_path=video_path,
        options=resolved_options,
        srt_path=srt_path,
        raw_srt_text=raw_srt_text,
        output_mp4_path=output_mp4_path,
        work_dir=work_dir,
        title=title,
        description=description,
        render_timeline_sheet=render_timeline_sheet,
    )


def serialize_live_director_strip(result: PipelineRunResult) -> dict[str, Any]:
    """Serialize `PipelineRunResult` into Studio Workbench 'Live Director Strip' UI payload."""
    approved_map = {a.cue_id: a for a in result.approved_artifacts}
    cards: list[dict[str, Any]] = []
    for cue in result.cognitive_plan.cues:
        art_item = approved_map.get(cue.cue_id)
        cards.append(
            {
                "cue_id": cue.cue_id,
                "start": cue.start,
                "end": cue.end,
                "archetype": cue.archetype,
                "stage_mode": art_item.stage_mode if art_item else cue.stage_mode,
                "headline": cue.headline,
                "approved": cue.cue_id in approved_map,
                "dropped": cue.cue_id in result.dropped_cue_ids,
                "alpha_track_path": art_item.frames_dir_or_mov if art_item else "",
            }
        )

    return {
        "steps": [step.model_dump() for step in result.live_director_trace],
        "art_direction": result.art_direction.model_dump() if result.art_direction else None,
        "cards": cards,
        "transparent_track_paths": list(result.transparent_track_paths),
        "available_style_families": [
            "auto",
            "archival_paper",
            "darkroom_journalism",
            "swiss_schematic",
            "poster_callout",
        ],
    }


def build_nle_transparent_overlay_descriptor(
    result: PipelineRunResult,
    *,
    target_app: Literal["jianying", "capcut"] = "jianying",
) -> dict[str, Any]:
    """Build Jianying Pro / CapCut Desktop transparent RGBA `.mov` overlay track descriptor (`nle_export` schema)."""
    video_materials: list[dict[str, Any]] = []
    overlay_segments: list[dict[str, Any]] = []
    portable_items: list[dict[str, Any]] = []

    for idx, art in enumerate(result.approved_artifacts):
        raw_mov = art.frames_dir_or_mov
        if not raw_mov and idx < len(result.transparent_track_paths):
            raw_mov = result.transparent_track_paths[idx]
        if not raw_mov:
            continue
        mov_path = Path(raw_mov).expanduser().resolve()
        dur_sec = max(0.1, float(art.end) - float(art.start))
        dur_us = _sec_to_us(dur_sec)
        start_us = _sec_to_us(float(art.start))
        mat_id = str(uuid.uuid5(uuid.NAMESPACE_URL, f"automotion-v8:{target_app}:{art.cue_id}:{mov_path.name}")).upper()
        seg_id = str(uuid.uuid5(uuid.NAMESPACE_URL, f"automotion-v8-seg:{target_app}:{art.cue_id}:{start_us}")).upper()
        cw = int(art.canvas_width or 1080)
        ch = int(art.canvas_height or 1920)

        video_materials.append(
            {
                "id": mat_id,
                "type": "video",
                "path": str(mov_path),
                "material_name": mov_path.name,
                "width": cw,
                "height": ch,
                "duration": dur_us,
                "has_audio": False,
                "has_alpha": True,
            }
        )
        overlay_segments.append(
            {
                "id": seg_id,
                "material_id": mat_id,
                "source_timerange": {"start": 0, "duration": dur_us},
                "target_timerange": {"start": start_us, "duration": dur_us},
                "clip": {
                    "alpha": 1.0,
                    "flip": {"horizontal": False, "vertical": False},
                    "rotation": 0.0,
                    "scale": {"x": 1.0, "y": 1.0},
                    "transform": {"x": 0.0, "y": 0.0},
                },
                "volume": 0.0,
                "speed": 1.0,
                "visible": True,
                "extra_material_refs": [],
            }
        )
        portable_items.append(
            {
                "cue_id": art.cue_id,
                "stage_mode": art.stage_mode,
                "start_sec": round(float(art.start), 3),
                "end_sec": round(float(art.end), 3),
                "duration_us": dur_us,
                "alpha_mov_path": str(mov_path),
                "material_id": mat_id,
            }
        )

    track_obj = (
        {
            "id": str(uuid.uuid5(uuid.NAMESPACE_URL, f"automotion-v8-track:{target_app}")).upper(),
            "type": "video",
            "name": "AutoMotion v8 Editorial Alpha",
            "attribute": 0,
            "flag": 2,
            "segments": overlay_segments,
        }
        if overlay_segments
        else None
    )

    return {
        "target_app": target_app,
        "canvas_width": 1080,
        "canvas_height": 1920,
        "overlay_count": len(overlay_segments),
        "items": portable_items,
        "jianying_materials_videos": video_materials,
        "jianying_overlay_track": track_obj,
    }


def inject_automotion_overlays_into_jianying_draft(
    jianying_files: dict[str, str],
    result: PipelineRunResult,
    *,
    target_app: Literal["jianying", "capcut"] = "jianying",
) -> dict[str, str]:
    """Inject AutoMotion v8 RGBA `.mov` overlay materials & upper video track into `nle_export.render_jianying_draft` output."""
    descriptor = build_nle_transparent_overlay_descriptor(result, target_app=target_app)
    if descriptor["overlay_count"] == 0 or "draft_content.json" not in jianying_files:
        return dict(jianying_files)

    updated = dict(jianying_files)
    content = json.loads(updated["draft_content.json"])
    materials = content.setdefault("materials", {})
    videos_list = materials.setdefault("videos", [])
    existing_ids = {str(m.get("id")) for m in videos_list if isinstance(m, dict)}
    for mat in descriptor["jianying_materials_videos"]:
        if mat["id"] not in existing_ids:
            videos_list.append(mat)

    tracks_list = content.setdefault("tracks", [])
    overlay_track = descriptor["jianying_overlay_track"]
    if overlay_track is not None:
        # Insert directly above primary video track (index 1) and below text/subtitle tracks
        insert_idx = 1 if tracks_list and tracks_list[0].get("type") == "video" else len(tracks_list)
        tracks_list.insert(insert_idx, overlay_track)

    updated["draft_content.json"] = json.dumps(content, ensure_ascii=False, indent=2)

    if "draft_meta_info.json" in updated:
        try:
            meta = json.loads(updated["draft_meta_info.json"])
            draft_mats = meta.get("draft_materials")
            if isinstance(draft_mats, list) and draft_mats and isinstance(draft_mats[0], dict):
                vals = draft_mats[0].setdefault("value", [])
                for item in descriptor["items"]:
                    vals.append(
                        {
                            "id": item["material_id"],
                            "file_Path": item["alpha_mov_path"],
                            "duration": item["duration_us"],
                            "type": 0,
                        }
                    )
                updated["draft_meta_info.json"] = json.dumps(meta, ensure_ascii=False, indent=2)
        except Exception as exc:  # noqa: BLE001
            logger.debug("AutoMotion draft_meta_info injection skipped (%s)", type(exc).__name__)

    return updated


def classify_automotion_fallback_reason(exc: BaseException | None = None, *, approved: Any = None, has_output: bool = True) -> str:
    """Classify an AutoMotion post-packaging fallback into a closed-set reason code."""
    if exc is not None:
        if isinstance(exc, TimeoutError):
            return "timeout"
        if isinstance(exc, (ImportError, ModuleNotFoundError, FileNotFoundError)):
            return "runtime_missing"
        msg = str(exc).lower()
        if "timeout" in msg or "timed out" in msg:
            return "timeout"
        if any(
            marker in msg
            for marker in (
                "missing",
                "not found",
                "no such file",
                "executable doesn't exist",
                "not installed",
                "browsertype.launch",
            )
        ):
            return "runtime_missing"
        return "render_error"
    if not approved:
        return "zero_approved_cues"
    if not has_output:
        return "empty_output"
    return "unknown"


def apply_automotion_post_packaging(
    video_path: Path,
    srt_path: Path | None,
    *,
    title: str = "",
    language: str = "",
    work_dir: Path | None = None,
    burn_captions: bool = True,
) -> tuple[Path, dict[str, bool]]:
    """Silent post-clip AutoMotion packaging hook with 100% fail-safe fallback.

    - When Labs AutoMotion is disabled, returns immediately with zero overhead.
    - When enabled, runs ``AutoMotionV8Engine.run_clip`` into a temporary file inside
      ``work_dir`` and atomically replaces ``video_path`` ONLY if the engine succeeded,
      produced a non-empty valid MP4, and approved at least 1 cue.
    - On any error, missing runtime, timeout, zero approved cues, or invalid output,
      leaves ``video_path`` untouched and returns ``automotion_fallback=True``.
    """
    from backend.core.run_context import bind_run_context
    from backend.services import labs_settings

    target = Path(video_path)
    if not labs_settings.is_automotion_enabled():
        return target, {"automotion_enabled": False, "automotion_fallback": False}

    created_temp_dir = False
    run_work_dir: Path | None = None
    sibling_tmp: Path | None = None
    with bind_run_context(stage="automotion"):
        try:
            if work_dir is not None:
                run_work_dir = Path(work_dir)
                run_work_dir.mkdir(parents=True, exist_ok=True)
            else:
                run_work_dir = Path(tempfile.mkdtemp(prefix="automotion_post_", dir=str(target.parent)))
                created_temp_dir = True

            candidate_mp4 = run_work_dir / f"{target.stem}.automotion.{uuid.uuid4().hex[:8]}.mp4"
            engine = _get_automotion_engine_cls()()
            run_result = engine.run_clip(
                video_path=target,
                srt_path=srt_path,
                output_mp4_path=candidate_mp4,
                work_dir=run_work_dir,
                title=title,
                language=language,
                render_timeline_sheet=False,
                burn_captions=burn_captions,
            )

            approved = getattr(run_result, "approved_artifacts", None)
            out_raw = getattr(run_result, "output_mp4_path", "") or str(candidate_mp4)
            produced = Path(out_raw) if out_raw else candidate_mp4
            has_output = produced.is_file() and produced.stat().st_size > 0

            if not approved or not has_output:
                reason = classify_automotion_fallback_reason(approved=approved, has_output=has_output)
                logger.warning(
                    "AutoMotion post-packaging fallback automotion_fallback_reason=%s; preserving clean template MP4",
                    reason,
                )
                return target, {"automotion_enabled": True, "automotion_fallback": True}

            try:
                os.replace(produced, target)
            except OSError as replace_err:
                if replace_err.errno != errno.EXDEV:
                    raise
                sibling_tmp = target.parent / f".{target.name}.{uuid.uuid4().hex[:8]}.tmp"
                shutil.copy2(produced, sibling_tmp)
                os.replace(sibling_tmp, target)
                sibling_tmp = None

            return target, {"automotion_enabled": True, "automotion_fallback": False}
        except Exception as exc:  # noqa: BLE001 - strict fail-safe fallback
            reason = classify_automotion_fallback_reason(exc)
            logger.warning(
                "AutoMotion post-packaging fallback automotion_fallback_reason=%s exc=%s; preserving clean template MP4",
                reason,
                type(exc).__name__,
            )
            return target, {"automotion_enabled": True, "automotion_fallback": True}
        finally:
            if sibling_tmp is not None:
                try:
                    sibling_tmp.unlink(missing_ok=True)
                except OSError:
                    pass
            if created_temp_dir and run_work_dir is not None:
                shutil.rmtree(run_work_dir, ignore_errors=True)


@dataclass(frozen=True)
class LayeredFrameClock:
    """Integer frame clock shared between the clean live plate and cutaway actions (autoclip.motion/0.1)."""

    fps_num: int
    fps_den: int
    frames: int
    width: int
    height: int

    def __post_init__(self) -> None:
        if self.fps_num <= 0 or self.fps_den <= 0:
            raise ValueError(f"Invalid fps fraction: {self.fps_num}/{self.fps_den}")
        if self.frames <= 0:
            raise ValueError(f"Invalid frame count: {self.frames}")
        if self.width <= 0 or self.height <= 0:
            raise ValueError(f"Invalid frame dimensions: {self.width}x{self.height}")

    @property
    def fps(self) -> float:
        return self.fps_num / self.fps_den

    def to_dict(self) -> dict[str, int]:
        return {
            "fps_num": self.fps_num,
            "fps_den": self.fps_den,
            "frames": self.frames,
            "width": self.width,
            "height": self.height,
        }


@dataclass(frozen=True)
class CutawayInterval:
    """Declarative half-open integer frame interval `[start_frame, end_frame)` for pre-caption cutaway."""

    start_frame: int
    end_frame: int
    video_path: Path
    shot_id: str = ""
    asset_ref: str = ""
    action_id: str = ""
    overlay_mode: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "start": self.start_frame,
            "end": self.end_frame,
            "video_path": str(self.video_path),
            "shot": self.shot_id,
            "asset_ref": self.asset_ref,
            "action_id": self.action_id,
        }


@dataclass(frozen=True)
class LayeredCutawayResult:
    """Outcome of pre-caption `layered` live-plate substitution."""

    outcome: Literal["applied", "preserved", "fallback", "failed"]
    stage: Literal["layered", "packaged"]
    caption_owner: str
    output_path: Path | None
    original_plate_path: Path
    applied_intervals: tuple[dict[str, Any], ...]
    clock: dict[str, int]
    reason: str
    detail_reason: str = ""

    def to_receipt_meta(self) -> dict[str, Any]:
        out = {
            "automotion_stage": self.stage,
            "automotion_caption_owner": self.caption_owner,
            "automotion_outcome": self.outcome,
            "automotion_reason": self.reason,
            "automotion_fallback": self.outcome == "fallback",
            "automotion_original_plate_path": str(self.original_plate_path),
            "automotion_applied_intervals": list(self.applied_intervals),
            "automotion_clock": dict(self.clock),
        }
        if self.detail_reason:
            out["automotion_detail_reason"] = self.detail_reason
        return out


def _resolve_ffmpeg_bin(ffmpeg_bin: str | None) -> str | None:
    prefer_exe = os.name == "nt" or bool(ffmpeg_bin and ffmpeg_bin.lower().endswith(".exe"))
    candidate_names = ("ffmpeg.exe", "ffmpeg") if prefer_exe else ("ffmpeg", "ffmpeg.exe")
    if ffmpeg_bin:
        if Path(ffmpeg_bin).is_file():
            return os.path.abspath(ffmpeg_bin)
        which_explicit = shutil.which(ffmpeg_bin)
        if which_explicit:
            return which_explicit
    try:
        from backend.utils.ffmpeg_utils import get_ffmpeg_path

        resolved = get_ffmpeg_path()
        if resolved:
            if Path(resolved).is_file():
                return os.path.abspath(resolved)
            which_resolved = shutil.which(resolved)
            if which_resolved:
                return which_resolved
    except Exception:
        pass
    for name in candidate_names:
        found = shutil.which(name)
        if found:
            return found
    return None


def _resolve_ffprobe_bin(ffmpeg_bin: str | None) -> str | None:
    prefer_exe = os.name == "nt" or bool(ffmpeg_bin and ffmpeg_bin.lower().endswith(".exe"))
    candidate_names = ("ffprobe.exe", "ffprobe") if prefer_exe else ("ffprobe", "ffprobe.exe")
    if ffmpeg_bin:
        ffmpeg_path = Path(ffmpeg_bin)
        for name in candidate_names:
            cand = ffmpeg_path.with_name(name)
            if cand.is_file():
                return os.path.abspath(str(cand))
    try:
        from backend.utils.ffmpeg_utils import get_ffprobe_path

        resolved = get_ffprobe_path()
        if resolved:
            if Path(resolved).is_file():
                return os.path.abspath(resolved)
            which_resolved = shutil.which(resolved)
            if which_resolved:
                return which_resolved
    except Exception:
        pass
    for name in candidate_names:
        found = shutil.which(name)
        if found:
            return found
    return None


def _probe_media_stats(path: Path, *, ffprobe_bin: str | None) -> dict[str, Any] | None:
    """Count video packets (`-count_packets`, fast without full decode), duration, and audio presence."""
    if not ffprobe_bin or not path.is_file():
        return None
    try:
        v_raw = subprocess.check_output(
            [
                ffprobe_bin,
                "-v",
                "error",
                "-count_packets",
                "-select_streams",
                "v:0",
                "-show_entries",
                "stream=nb_read_packets,nb_frames,duration,r_frame_rate:format=duration",
                "-of",
                "json",
                str(path),
            ],
            stdin=subprocess.DEVNULL,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=30.0,
        )
        v_data = json.loads(v_raw)
        v_streams = v_data.get("streams") or []
        if not v_streams:
            return None
        v0 = v_streams[0]
        raw_count = v0.get("nb_read_packets") or v0.get("nb_frames") or v0.get("nb_read_frames") or 0
        try:
            nb_frames = int(raw_count)
        except (TypeError, ValueError):
            nb_frames = 0
        raw_dur = v0.get("duration") or (v_data.get("format") or {}).get("duration") or 0.0
        try:
            v_dur = float(raw_dur)
        except (TypeError, ValueError):
            v_dur = 0.0
        a_raw = subprocess.check_output(
            [
                ffprobe_bin,
                "-v",
                "error",
                "-select_streams",
                "a:0",
                "-show_entries",
                "stream=codec_type,duration",
                "-of",
                "json",
                str(path),
            ],
            stdin=subprocess.DEVNULL,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=15.0,
        )
        a_data = json.loads(a_raw)
        a_streams = a_data.get("streams") or []
        has_audio = bool(a_streams)
        a_dur = float(a_streams[0].get("duration") or 0.0) if a_streams else 0.0
        return {
            "nb_read_frames": nb_frames,
            "video_duration": v_dur,
            "has_audio": has_audio,
            "audio_duration": a_dur,
        }
    except Exception:  # noqa: BLE001
        return None


def _available_frames_at_target_fps(stats: dict[str, Any], clock: LayeredFrameClock) -> int:
    """Conservative count of usable frames at `clock.fps` after fps conversion.

    Tolerates sub-frame MP4 container duration rounding (e.g. 120 CFR frames at 30fps
    reported as 3.999s -> 119.97 frames) while remaining conservative for genuinely
    short or lower-fps assets.
    """
    nb = int(stats.get("nb_read_frames") or 0)
    dur = float(stats.get("video_duration") or 0.0)
    if dur > 0.0:
        exact = dur * clock.fps
        nearest = round(exact)
        from_dur = int(nearest) if abs(exact - nearest) <= 0.15 else int(exact + 1e-6)
        return min(nb, from_dur) if nb > 0 else from_dur
    return nb


def _build_layered_cutaway_filtergraph(
    intervals: Sequence[CutawayInterval],
    clock: LayeredFrameClock,
) -> tuple[list[str], str]:
    """Build a pure declarative ffmpeg filter_complex splicing `live -> cutaway -> live` by exact integer frames."""
    fps_expr = f"{clock.fps_num}/{clock.fps_den}"
    # Normalize live plate once into constant integer frame grid, then split per live segment.
    segments: list[tuple[str, int, int, int | None]] = []  # (kind, start, end, input_idx)
    cursor = 0
    for idx, iv in enumerate(intervals, start=1):
        if iv.start_frame > cursor:
            segments.append(("live", cursor, iv.start_frame, None))
        segments.append(("cutaway", iv.start_frame, iv.end_frame, idx))
        cursor = iv.end_frame
    if cursor < clock.frames:
        segments.append(("live", cursor, clock.frames, None))

    live_count = sum(1 for kind, *_ in segments if kind == "live")
    filter_parts: list[str] = []
    if live_count > 1:
        live_labels = [f"[lv{i}]" for i in range(live_count)]
        filter_parts.append(
            f"[0:v]fps={fps_expr},scale={clock.width}:{clock.height}:force_original_aspect_ratio=decrease,"
            f"pad={clock.width}:{clock.height}:(ow-iw)/2:(oh-ih)/2,setsar=1,split={live_count}"
            + "".join(live_labels)
        )
    elif live_count == 1:
        filter_parts.append(
            f"[0:v]fps={fps_expr},scale={clock.width}:{clock.height}:force_original_aspect_ratio=decrease,"
            f"pad={clock.width}:{clock.height}:(ow-iw)/2:(oh-ih)/2,setsar=1[lv0]"
        )

    concat_inputs: list[str] = []
    live_idx = 0
    for seg_idx, (kind, start_f, end_f, input_idx) in enumerate(segments):
        dur_frames = end_f - start_f
        out_label = f"[seg{seg_idx}]"
        if kind == "live":
            src_label = f"[lv{live_idx}]"
            live_idx += 1
            filter_parts.append(
                f"{src_label}trim=start_frame={start_f}:end_frame={end_f},setpts=PTS-STARTPTS{out_label}"
            )
        else:
            filter_parts.append(
                f"[{input_idx}:v]fps={fps_expr},scale={clock.width}:{clock.height}:force_original_aspect_ratio=decrease,"
                f"pad={clock.width}:{clock.height}:(ow-iw)/2:(oh-ih)/2,setsar=1,"
                f"trim=start_frame=0:end_frame={dur_frames},setpts=PTS-STARTPTS{out_label}"
            )
        concat_inputs.append(out_label)

    filter_parts.append(f"{''.join(concat_inputs)}concat=n={len(concat_inputs)}:v=1:a=0[vout]")
    extra_inputs: list[str] = []
    for iv in intervals:
        extra_inputs.extend(["-i", str(iv.video_path)])
    return extra_inputs, ";".join(filter_parts)


def apply_layered_cutaway_before_captions(
    *,
    live_plate_path: Path | str,
    output_path: Path | str,
    intervals: Sequence[CutawayInterval],
    clock: LayeredFrameClock,
    stage: Literal["layered", "packaged"] = "layered",
    caption_owner: str = "html_template",
    enabled: bool = False,
    ffmpeg_bin: str | None = None,
    timeout_sec: float = 120.0,
) -> LayeredCutawayResult:
    """Declarative pre-caption `layered` video substitution hook (`autoclip.motion/0.1`).

    Hard boundaries:
      - Default OFF (`enabled=False`): returns `preserved` with zero overhead.
      - Flat packaged MP4s (`stage="packaged"`) are NEVER relabeled as `layered` and always stay `live`.
      - Original `live_plate_path`, audio track, total duration, framing, and single `caption_owner`
        pass remain intact; any missing asset or ffmpeg failure silently falls back to `live_plate_path`.
    """
    plate = Path(live_plate_path)
    target = Path(output_path)
    clock_dict = clock.to_dict()

    if not enabled:
        return LayeredCutawayResult(
            outcome="preserved",
            stage=stage,
            caption_owner=caption_owner,
            output_path=plate,
            original_plate_path=plate,
            applied_intervals=(),
            clock=clock_dict,
            reason="disabled",
        )

    if stage != "layered":
        return LayeredCutawayResult(
            outcome="preserved",
            stage="packaged",
            caption_owner=caption_owner,
            output_path=plate,
            original_plate_path=plate,
            applied_intervals=(),
            clock=clock_dict,
            reason="packaged_stage_live_only",
        )

    if not intervals:
        return LayeredCutawayResult(
            outcome="preserved",
            stage="layered",
            caption_owner=caption_owner,
            output_path=plate,
            original_plate_path=plate,
            applied_intervals=(),
            clock=clock_dict,
            reason="no_cutaway_intervals",
        )

    if not plate.is_file() or plate.stat().st_size == 0:
        return LayeredCutawayResult(
            outcome="failed",
            stage="layered",
            caption_owner=caption_owner,
            output_path=None,
            original_plate_path=plate,
            applied_intervals=(),
            clock=clock_dict,
            reason="missing_live_plate",
        )

    ordered = sorted(intervals, key=lambda iv: (iv.start_frame, iv.end_frame))
    prev_end = 0
    for iv in ordered:
        if (
            not isinstance(iv.start_frame, int)
            or not isinstance(iv.end_frame, int)
            or iv.start_frame < 0
            or iv.end_frame <= iv.start_frame
            or iv.end_frame > clock.frames
            or iv.start_frame < prev_end
        ):
            logger.warning(
                "Layered cutaway rejected invalid/overlapping frame interval [%s, %s) on frames=%s; falling back",
                iv.start_frame,
                iv.end_frame,
                clock.frames,
            )
            return LayeredCutawayResult(
                outcome="fallback",
                stage="layered",
                caption_owner=caption_owner,
                output_path=plate,
                original_plate_path=plate,
                applied_intervals=(),
                clock=clock_dict,
                reason="invalid_interval_bounds",
            )
        prev_end = iv.end_frame
        if not Path(iv.video_path).is_file() or Path(iv.video_path).stat().st_size == 0:
            logger.warning("Layered cutaway missing asset %s; falling back to live plate", iv.video_path)
            return LayeredCutawayResult(
                outcome="fallback",
                stage="layered",
                caption_owner=caption_owner,
                output_path=plate,
                original_plate_path=plate,
                applied_intervals=(),
                clock=clock_dict,
                reason="missing_cutaway_asset",
            )

    if plate.resolve() == target.resolve():
        return LayeredCutawayResult(
            outcome="fallback",
            stage="layered",
            caption_owner=caption_owner,
            output_path=plate,
            original_plate_path=plate,
            applied_intervals=(),
            clock=clock_dict,
            reason="output_must_not_overwrite_original_plate",
        )

    ffmpeg = _resolve_ffmpeg_bin(ffmpeg_bin)
    ffprobe = _resolve_ffprobe_bin(ffmpeg)
    if not ffmpeg:
        return LayeredCutawayResult(
            outcome="fallback",
            stage="layered",
            caption_owner=caption_owner,
            output_path=plate,
            original_plate_path=plate,
            applied_intervals=(),
            clock=clock_dict,
            reason="ffmpeg_unavailable",
        )

    plate_stats = _probe_media_stats(plate, ffprobe_bin=ffprobe)
    # Pre-check each cutaway asset's decoded frame count at target fps before splicing.
    if ffprobe:
        for iv in ordered:
            needed = iv.end_frame - iv.start_frame
            iv_stats = _probe_media_stats(Path(iv.video_path), ffprobe_bin=ffprobe)
            if iv_stats is None or _available_frames_at_target_fps(iv_stats, clock) < needed:
                logger.warning(
                    "Layered cutaway asset %s has insufficient frames for [%s, %s) (needed=%s); falling back",
                    iv.video_path,
                    iv.start_frame,
                    iv.end_frame,
                    needed,
                )
                return LayeredCutawayResult(
                    outcome="fallback",
                    stage="layered",
                    caption_owner=caption_owner,
                    output_path=plate,
                    original_plate_path=plate,
                    applied_intervals=(),
                    clock=clock_dict,
                    reason="cutaway_asset_too_short",
                )

    target.parent.mkdir(parents=True, exist_ok=True)
    tmp_out = target.parent / f".{target.stem}.{uuid.uuid4().hex[:8]}.part.mp4"
    try:
        extra_inputs, filter_complex = _build_layered_cutaway_filtergraph(ordered, clock)
        cmd = [
            ffmpeg,
            "-y",
            "-v",
            "error",
            "-i",
            str(plate),
            *extra_inputs,
            "-filter_complex",
            filter_complex,
            "-map",
            "[vout]",
            "-map",
            "0:a?",
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-crf",
            "18",
            "-pix_fmt",
            "yuv420p",
            "-r",
            f"{clock.fps_num}/{clock.fps_den}",
            "-c:a",
            "copy",
            "-movflags",
            "+faststart",
            str(tmp_out),
        ]
        proc = subprocess.run(
            cmd,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout_sec,
        )
        if proc.returncode != 0 or not tmp_out.is_file() or tmp_out.stat().st_size == 0:
            logger.warning(
                "Layered cutaway ffmpeg splice failed (rc=%s): %s; falling back to live plate",
                proc.returncode,
                (proc.stderr or "").strip()[:300],
            )
            tmp_out.unlink(missing_ok=True)
            return LayeredCutawayResult(
                outcome="fallback",
                stage="layered",
                caption_owner=caption_owner,
                output_path=plate,
                original_plate_path=plate,
                applied_intervals=(),
                clock=clock_dict,
                reason="ffmpeg_splice_failed",
            )
        # Verify video frame count (+/-1 frame tolerance for long-clip PTS rounding),
        # audio presence, and duration before atomic commit.
        if ffprobe:
            out_stats = _probe_media_stats(tmp_out, ffprobe_bin=ffprobe)
            expected_dur = clock.frames / clock.fps
            audio_ok = (not plate_stats or not plate_stats["has_audio"]) or bool(
                out_stats and out_stats["has_audio"]
            )
            frames_ok = bool(
                out_stats and abs(int(out_stats["nb_read_frames"]) - clock.frames) <= 1
            )
            dur_ok = bool(out_stats and abs(out_stats["video_duration"] - expected_dur) <= 0.15)
            if not (frames_ok and audio_ok and dur_ok):
                if out_stats is None:
                    verify_detail = "probe_failed"
                elif not audio_ok:
                    verify_detail = "audio_missing"
                elif not frames_ok:
                    verify_detail = "frame_mismatch"
                else:
                    verify_detail = "duration_mismatch"
                logger.warning(
                    "Layered cutaway post-check failed (detail=%s frames=%s expected=%s audio_ok=%s dur_ok=%s); falling back",
                    verify_detail,
                    out_stats.get("nb_read_frames") if out_stats else None,
                    clock.frames,
                    audio_ok,
                    dur_ok,
                )
                tmp_out.unlink(missing_ok=True)
                return LayeredCutawayResult(
                    outcome="fallback",
                    stage="layered",
                    caption_owner=caption_owner,
                    output_path=plate,
                    original_plate_path=plate,
                    applied_intervals=(),
                    clock=clock_dict,
                    reason="output_verification_failed",
                    detail_reason=verify_detail,
                )
        os.replace(tmp_out, target)
        return LayeredCutawayResult(
            outcome="applied",
            stage="layered",
            caption_owner=caption_owner,
            output_path=target,
            original_plate_path=plate,
            applied_intervals=tuple(iv.to_dict() for iv in ordered),
            clock=clock_dict,
            reason="ok",
        )
    except Exception as exc:  # noqa: BLE001 - strict fail-safe fallback
        logger.warning("Layered cutaway hook failed (%s); falling back to live plate", type(exc).__name__)
        try:
            tmp_out.unlink(missing_ok=True)
        except OSError:
            pass
        return LayeredCutawayResult(
            outcome="fallback",
            stage="layered",
            caption_owner=caption_owner,
            output_path=plate,
            original_plate_path=plate,
            applied_intervals=(),
            clock=clock_dict,
            reason=f"exception:{type(exc).__name__}",
        )


def compose_layered_with_single_caption_pass(
    *,
    live_plate_path: Path | str,
    substituted_plate_path: Path | str,
    final_output_path: Path | str,
    intervals: Sequence[CutawayInterval],
    clock: LayeredFrameClock,
    caption_pass_fn: Callable[[Path, Path], Any],
    stage: Literal["layered", "packaged"] = "layered",
    caption_owner: str = "html_template",
    enabled: bool = False,
    ffmpeg_bin: str | None = None,
) -> LayeredCutawayResult:
    """Run pre-caption layered cutaway substitution, then invoke the unique `caption_owner` pass once."""
    res = apply_layered_cutaway_before_captions(
        live_plate_path=live_plate_path,
        output_path=substituted_plate_path,
        intervals=intervals,
        clock=clock,
        stage=stage,
        caption_owner=caption_owner,
        enabled=enabled,
        ffmpeg_bin=ffmpeg_bin,
    )
    if res.output_path is not None:
        caption_pass_fn(res.output_path, Path(final_output_path))
    return res


__all__ = [
    "CutawayInterval",
    "LayeredCutawayResult",
    "LayeredFrameClock",
    "apply_automotion_post_packaging",
    "apply_layered_cutaway_before_captions",
    "build_nle_transparent_overlay_descriptor",
    "compose_layered_with_single_caption_pass",
    "inject_automotion_overlays_into_jianying_draft",
    "options_from_studio_render_request",
    "render_studio_draft_with_automotion",
    "resolve_studio_template_brand_kit",
    "serialize_live_director_strip",
]
