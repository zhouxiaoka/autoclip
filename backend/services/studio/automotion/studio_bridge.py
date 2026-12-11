"""Studio Product UX, Template-Fusion (`render_draft`), and Jianying/CapCut NLE Export Bridge."""
from __future__ import annotations

import errno
import json
import logging
import os
import shutil
import tempfile
import uuid
from pathlib import Path
from typing import Any, Literal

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


__all__ = [
    "apply_automotion_post_packaging",
    "build_nle_transparent_overlay_descriptor",
    "inject_automotion_overlays_into_jianying_draft",
    "options_from_studio_render_request",
    "render_studio_draft_with_automotion",
    "resolve_studio_template_brand_kit",
    "serialize_live_director_strip",
]
