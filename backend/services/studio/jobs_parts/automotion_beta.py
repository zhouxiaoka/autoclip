"""AutoMotion AI dynamic diagram (Beta) production worker & state machine.

Implements the Studio Beta handoff (`autoclip.motion/0.2`) documented in
`docs/AUTOMOTION_INK.md`:

1. Never overwrites the original `variant['render_job_id']` or original MP4.
2. Stores versioned state under `output_variant['automotion_beta']` in `studio.json`.
3. Ensures real `ShotFramingState` + `ProtectedRegion` exist for every scene
   (including landscape) before calling `prepare_ink_cutaways(...)`.
4. Uses a single-shot injected `llm_call(prompt, data, *, timeout_s)` with
   retries and failover disabled, strictly within `budget_sec=25.0`.
5. Never treats `plan.receipt.status == "enhanced"` as final success: only
   marks `status="enhanced"` + `active_version="enhanced"` after
   `plan.render(measure=..., folder=private_scratch)` returns `prepared` AND
   `apply_layered_cutaway_hook` (pre-caption layered substitution + single
   HTML caption pass + audio/frame verification) publishes a brand-new
   `enhanced_job_id` MP4.
"""
from __future__ import annotations

import hashlib
import logging
import math
import re
import shutil
import tempfile
import threading
import time
import uuid
from contextlib import suppress
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from backend.core import project_cancellation
from backend.core.failure_codes import UserFacingError
from backend.core.sentry_setup import studio_error_code
from backend.services.studio.jobs_parts._facade import jobs_facade
from backend.services.studio.jobs_parts.state import _tracked
from backend.services.studio.models import Draft

logger = logging.getLogger("backend.services.studio.jobs")

AUTOMOTION_BETA_BUDGET_SEC = 40.0
AUTOMOTION_BETA_FPS = 30
_ACTIVE_RUN_LOCK = threading.Lock()
_ACTIVE_RUN_TOKENS: set[str] = set()
_STALE_SAME_INSTANCE_GRACE_SEC = 30.0


def _register_active_run(run_token: str) -> None:
    if run_token:
        with _ACTIVE_RUN_LOCK:
            _ACTIVE_RUN_TOKENS.add(run_token)


def _unregister_active_run(run_token: str) -> None:
    if run_token:
        with _ACTIVE_RUN_LOCK:
            _ACTIVE_RUN_TOKENS.discard(run_token)


def _is_zombie_running_state(existing: Any, current_instance: str) -> bool:
    """Return True when a persisted `running` state belongs to a dead process or orphaned token."""
    if not isinstance(existing, dict) or existing.get("status") != "running":
        return False
    saved_instance = str(existing.get("instance_id") or existing.get("instance") or "").strip()
    if saved_instance and saved_instance != current_instance:
        return True
    tok = str(existing.get("_run_token") or "").strip()
    with _ACTIVE_RUN_LOCK:
        if tok and tok in _ACTIVE_RUN_TOKENS:
            return False
    updated_raw = str(existing.get("updated_at") or "").strip()
    if not updated_raw:
        return True
    try:
        dt = datetime.fromisoformat(updated_raw.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        age = (datetime.now(timezone.utc) - dt).total_seconds()
        return age >= _STALE_SAME_INSTANCE_GRACE_SEC
    except ValueError:
        return True
AUTOMOTION_BETA_STATUSES = frozenset(
    ("idle", "running", "enhanced", "kept_live", "fallback", "failed")
)
AUTOMOTION_BETA_STAGES = frozenset(("analyzing", "designing", "rendering", ""))
AUTOMOTION_BETA_TRIGGERS = frozenset(("auto", "manual"))
AUTOMOTION_BETA_VERSIONS = frozenset(("original", "enhanced"))
_BUILTIN_CAPTION_ONLY_TEMPLATES = frozenset(("editorial", "editorial_landscape"))
_AUTOMOTION_CONFLICT_TEMPLATES = frozenset(
    (
        "depth_billboard",
        "depth_zen",
        "depth_card_peek",
        "depth_chapter_num",
        "depth_neon_glow",
        "gta_wasted",
        "meme_setup",
    )
)


def automotion_template_compatibility(template_id: str | None) -> tuple[bool, str]:
    """Return ``(supported, reason)`` for overlaying AutoMotion cutaways onto ``template_id``.

    Rejects visually conflicting 3D depth / subject-matte templates and full-screen meme overlays
    while allowing normal 2-layer templates (including ``editorial``, ``editorial_landscape``,
    ``classic``, and Astra 16:9 templates without ``subject_layer``).
    """
    tid = str(template_id or "").strip()
    if not tid or tid in ("classic", "none"):
        return True, ""
    if tid in _AUTOMOTION_CONFLICT_TEMPLATES or tid.startswith("depth_"):
        return False, "incompatible_visual_template"
    try:
        from backend.services.studio.templates import registry as template_registry

        if template_registry.is_html_template(tid):
            spec = template_registry.get(tid)
            if getattr(spec.base, "subject_layer", False):
                return False, "incompatible_depth_template"
    except Exception:  # noqa: BLE001 - unreadable template metadata does not hard-block normal styles
        pass
    return True, ""


def _raw_variant_template_id(variant: dict[str, Any], orig_job: dict[str, Any] | None) -> str:
    candidate = str(variant.get("html_template") or "").strip()
    if not candidate and isinstance(orig_job, dict):
        tr = (orig_job.get("result") or {}).get("template_render") or {}
        t = str(tr.get("template") or tr.get("requested_template") or "").strip()
        if t and t not in ("classic", "none"):
            candidate = t
    return candidate


def default_automotion_beta(template_id: str = "", *, trigger: str = "manual") -> dict[str, Any]:
    supported, unsupported_reason = automotion_template_compatibility(template_id)
    return {
        "status": "idle",
        "stage": "",
        "trigger": trigger if trigger in AUTOMOTION_BETA_TRIGGERS else "manual",
        "active_version": "original",
        "enhanced_job_id": None,
        "reason": "",
        "cutaway_count": 0,
        "elapsed_ms": 0,
        "template_id": str(template_id or ""),
        "supported": supported,
        "unsupported_reason": unsupported_reason,
        "prepare_receipt": {},
        "export_receipt": {},
        "updated_at": "",
    }


def public_automotion_beta(state: dict[str, Any] | None, *, template_id: str | None = None) -> dict[str, Any]:
    """Return a clean public snapshot (strips internal worker tracking fields)."""
    resolved_tid = str(
        template_id
        or (state.get("template_id") if isinstance(state, dict) else "")
        or ""
    )
    base = default_automotion_beta(resolved_tid)
    if isinstance(state, dict):
        for key in base:
            if key in state:
                base[key] = state[key]
    supported, unsupported_reason = automotion_template_compatibility(
        template_id or base.get("template_id")
    )
    base["supported"] = supported
    base["unsupported_reason"] = unsupported_reason
    return base


def _emit_beta_event(event: str, properties: dict[str, Any]) -> None:
    """Validate, log, and asynchronously enqueue a pure-enum/numeric telemetry event (zero PII)."""
    try:
        from backend.core.event_catalog import validate_event

        payload = {k: v for k, v in properties.items() if v is not None}
        errors = validate_event(event, payload)
        if errors:
            logger.debug("AutoMotion Beta telemetry validation skipped (%s): %s", event, errors)
            return
        logger.info("telemetry event=%s props=%s", event, payload)
        from backend.core import llm_emit

        llm_emit._submit_event(event, payload)
    except Exception:  # noqa: BLE001 - telemetry must never break production flow
        pass


def _template_supports_caption_only(template_id: str) -> bool:
    """Return True if `template_id` natively supports `fill.automotion.mode == 'caption_only'`."""
    if template_id in _BUILTIN_CAPTION_ONLY_TEMPLATES:
        return True
    from backend.services.studio.templates import registry as template_registry

    if not template_registry.is_html_template(template_id):
        return False
    try:
        folder = template_registry.resolve_dir(template_id)
        js_file = folder / "template.js"
        if js_file.is_file() and "caption_only" in js_file.read_text(encoding="utf-8", errors="ignore"):
            return True
        yaml_file = folder / "template.yaml"
        if yaml_file.is_file():
            manifest_text = yaml_file.read_text(encoding="utf-8", errors="ignore")
            if "caption_only" in manifest_text:
                return True
    except Exception:  # noqa: BLE001 - unreadable template defaults to unsupported
        return False
    return False


def _resolve_variant_template_id(
    variant: dict[str, Any],
    orig_job: dict[str, Any] | None,
    aspect: str,
    *,
    for_mode2: bool = False,
) -> str:
    from backend.services.studio.automotion import ink_render
    from backend.services.studio.templates import registry as template_registry

    builtin_fallback = "editorial_landscape" if aspect == "landscape" else "editorial"
    candidate = str(variant.get("html_template") or "").strip()
    if not candidate and isinstance(orig_job, dict):
        tr = (orig_job.get("result") or {}).get("template_render") or {}
        t = str(tr.get("template") or "").strip()
        if t and t not in ("classic", "none"):
            candidate = t
    if not candidate or candidate in ("classic", "none"):
        return builtin_fallback
    if for_mode2:
        compatible, _ = automotion_template_compatibility(candidate)
        if compatible and template_registry.is_html_template(candidate):
            return candidate
    expected_aspect = "landscape" if candidate == "editorial_landscape" else "portrait"
    if (
        candidate not in ink_render.THEMES
        or expected_aspect != aspect
        or not _template_supports_caption_only(candidate)
    ):
        logger.info(
            "AutoMotion Beta: template %s is outside ink_render.THEMES or lacks caption_only (%s); using built-in %s for enhanced copy",
            candidate,
            aspect,
            builtin_fallback,
        )
        return builtin_fallback
    return candidate


def _is_llm_ready() -> bool:
    """Return True when a configured text LLM provider is currently available."""
    try:
        from backend.core.llm_manager import get_llm_manager

        route = get_llm_manager()._snapshot_call_route()
        return route.provider is not None
    except Exception:  # noqa: BLE001
        return False


def _is_packaging_runtime_ready() -> bool:
    """Return True when the HTML packaging runtime (Playwright + Chromium) is installed."""
    try:
        from backend.services import packaging_runtime

        return bool(packaging_runtime.is_installed())
    except Exception:  # noqa: BLE001
        return False


def _is_framing_runtime_ready() -> bool:
    """Return True when the local framing detector runtime (OpenCV/YuNet) is installed."""
    try:
        from backend.services.studio import framing

        return bool(framing.is_installed())
    except Exception:  # noqa: BLE001
        return False


def _compute_template_digest(template_id: str) -> str:
    """Compute a deterministic 64-char SHA-256 digest of the installed template package."""
    from backend.services.studio.templates import registry as template_registry

    hasher = hashlib.sha256()
    hasher.update(template_id.encode("utf-8"))
    if template_registry.is_html_template(template_id):
        try:
            folder = template_registry.resolve_dir(template_id)
            for name in ("template.yaml", "index.html", "template.js", "style.css"):
                target = folder / name
                if target.is_file():
                    hasher.update(b"\x00")
                    hasher.update(name.encode("utf-8"))
                    hasher.update(b"\x00")
                    hasher.update(target.read_bytes())
        except Exception:  # noqa: BLE001 - fallback to id digest if folder unavailable
            pass
    return hasher.hexdigest()


def _caption_safe_rect_for_aspect(aspect: str) -> dict[str, float]:
    if aspect == "landscape":
        return {"x": 0.0, "y": 0.84, "w": 1.0, "h": 0.16}
    return {"x": 0.0, "y": 0.74, "w": 1.0, "h": 0.26}


def _find_variant_and_draft(data: dict[str, Any], variant_id: str) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    variant = next(
        (item for item in data.get("output_variants") or [] if isinstance(item, dict) and item.get("id") == variant_id),
        None,
    )
    if variant is None:
        raise FileNotFoundError("成片版本不存在")
    if variant.get("status") != "completed" or not variant.get("render_job_id"):
        raise UserFacingError("请等待原成片渲染完成后再启用 AI 动态图解", code="validation")
    orig_job = next(
        (job for job in data.get("jobs") or [] if isinstance(job, dict) and job.get("job_id") == variant.get("render_job_id")),
        None,
    )
    if orig_job is None:
        raise FileNotFoundError("原成片渲染记录不存在")
    draft_dict = orig_job.get("snapshot")
    if not isinstance(draft_dict, dict):
        draft_dict = next(
            (d for d in data.get("drafts") or [] if isinstance(d, dict) and d.get("id") == variant.get("draft_id")),
            None,
        )
    if not isinstance(draft_dict, dict):
        raise FileNotFoundError("成片草稿不存在")
    return variant, orig_job, draft_dict


def _automotion_flag_enabled(data: dict[str, Any] | None, *, features_override: dict[str, Any] | None = None) -> bool:
    """Enforce ``studio_automotion_beta_v1`` across saved project snapshot, caller snapshot, and live env."""
    from backend.services.studio.features import automotion_beta_enabled

    if isinstance(features_override, dict) and not automotion_beta_enabled(features_override):
        return False
    gen = data.get("generation") if isinstance(data, dict) and isinstance(data.get("generation"), dict) else None
    saved_features = gen.get("features") if isinstance(gen, dict) and isinstance(gen.get("features"), dict) else None
    return automotion_beta_enabled(saved_features)


def request_automotion_beta(
    project_id: str,
    variant_id: str,
    *,
    trigger: str = "manual",
    auto_motion_mode: str | None = None,
    features: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Opt-in trigger for AutoMotion Beta on a completed output variant.

    Idempotent when already running. Never mutates `variant['render_job_id']`.
    """
    _j = jobs_facade()
    pre_data: dict[str, Any] | None = None
    try:
        pre_data = _j.store.read(project_id)
    except Exception:  # noqa: BLE001
        pre_data = None
    if not _automotion_flag_enabled(pre_data, features_override=features):
        raise UserFacingError(
            "AI 动态图解功能当前已关闭，暂不可用",
            code="validation",
        )
    norm_trigger = trigger if trigger in AUTOMOTION_BETA_TRIGGERS else "manual"
    # Validate source video exists before claiming the run.
    source_video = _j.source(project_id)
    if source_video is None or not Path(source_video).is_file():
        raise FileNotFoundError("原素材视频不存在")

    run_token = uuid.uuid4().hex
    started_new = False
    resolved_template = ""
    resolved_aspect = "portrait"

    def claim(data):
        nonlocal started_new, resolved_template, resolved_aspect
        if not _automotion_flag_enabled(data, features_override=features):
            raise UserFacingError(
                "AI 动态图解功能当前已关闭，暂不可用",
                code="validation",
            )
        variant, orig_job, draft_dict = _find_variant_and_draft(data, variant_id)
        aspect = str(draft_dict.get("aspect") or variant.get("aspect") or "portrait")
        if aspect not in ("portrait", "landscape"):
            res = orig_job.get("result") or {}
            aspect = "landscape" if int(res.get("width") or 0) > int(res.get("height") or 0) else "portrait"
        raw_template = _raw_variant_template_id(variant, orig_job)
        compatible, incompat_reason = automotion_template_compatibility(raw_template)
        if not compatible:
            raise UserFacingError(
                "当前模板含 3D 景深或全屏特效，暂不支持叠加 AI 动态图解，请切换常规模板后重试",
                code="validation",
            )
        resolved_aspect = aspect
        resolved_template = _resolve_variant_template_id(variant, orig_job, aspect, for_mode2=True)

        existing = variant.get("automotion_beta")
        if isinstance(existing, dict) and existing.get("status") == "running":
            if not _is_zombie_running_state(existing, _j.store.INSTANCE):
                return public_automotion_beta(existing)
            logger.info(
                "AutoMotion Beta recovering stale running state on %s/%s (saved_instance=%s current=%s)",
                project_id,
                variant_id,
                existing.get("instance_id") or existing.get("instance") or "",
                _j.store.INSTANCE,
            )

        studio_out = _j.store.directory(project_id) / "output" / "studio"
        prev_enhanced = (
            str(existing.get("enhanced_job_id") or "").strip() or None
            if isinstance(existing, dict)
            else None
        )
        has_prev_enhanced_file = bool(prev_enhanced and (studio_out / f"{prev_enhanced}.mp4").is_file())
        prev_status = str(existing.get("status") or "") if isinstance(existing, dict) else ""
        prev_active = (
            existing.get("active_version")
            if isinstance(existing, dict) and existing.get("active_version") in AUTOMOTION_BETA_VERSIONS
            else "original"
        )
        preserved_active = prev_active if has_prev_enhanced_file else "original"
        prev_cutaway_count = max(0, int(existing.get("cutaway_count") or 0)) if isinstance(existing, dict) else 0
        state = {
            "status": "running",
            "stage": "analyzing",
            "trigger": norm_trigger,
            "active_version": preserved_active,
            "enhanced_job_id": prev_enhanced,
            "reason": "",
            "cutaway_count": prev_cutaway_count if has_prev_enhanced_file else 0,
            "elapsed_ms": 0,
            "template_id": resolved_template,
            "prepare_receipt": {},
            "export_receipt": {},
            "updated_at": _j.store.now(),
            "instance": _j.store.INSTANCE,
            "instance_id": _j.store.INSTANCE,
            "_run_token": run_token,
            "_prev_status": prev_status if has_prev_enhanced_file else "",
            "_prev_active_version": preserved_active,
            "_prev_cutaway_count": prev_cutaway_count if has_prev_enhanced_file else 0,
        }
        variant["automotion_beta"] = state
        started_new = True
        return public_automotion_beta(state)

    with _j.store.lock:
        snapshot = _j.store.change(project_id, claim)
        if started_new:
            _register_active_run(run_token)
            req_props: dict[str, Any] = {
                "source_surface": "output_variant_card",
                "template_id": resolved_template,
                "aspect": resolved_aspect,
                "trigger": norm_trigger,
            }
            if auto_motion_mode:
                req_props["auto_motion_mode"] = auto_motion_mode
            _emit_beta_event("automotion_beta_requested", req_props)
            try:
                _j.render_executor.submit(
                    _j._run_automotion_beta_job,
                    project_id,
                    variant_id,
                    run_token,
                    trigger=norm_trigger,
                    auto_motion_mode=auto_motion_mode,
                    _io_receipt=("automotion_beta", variant_id, run_token),
                )
            except Exception as error:  # noqa: BLE001 - preserve original variant on dispatch failure
                _unregister_active_run(run_token)
                _j.store.remember_submission_rejection(
                    project_id,
                    ("automotion_beta", variant_id, run_token),
                    error_code=studio_error_code(error),
                )
                logger.warning("AutoMotion Beta dispatch failed: %s", type(error).__name__)
                _settle_automotion_beta(
                    project_id,
                    variant_id,
                    run_token,
                    status="failed",
                    active_version="original",
                    reason="dispatch_failed",
                    cutaway_count=0,
                    elapsed_ms=0,
                    template_id=resolved_template,
                    prepare_receipt={},
                    export_receipt={},
                    trigger=norm_trigger,
                )
                return {
                    "variant_id": variant_id,
                    "automotion_beta": public_automotion_beta(
                        next(
                            (
                                v.get("automotion_beta")
                                for v in _j.store.read(project_id).get("output_variants") or []
                                if v.get("id") == variant_id
                            ),
                            None,
                        )
                    ),
                }
    return {"variant_id": variant_id, "automotion_beta": snapshot}


def switch_automotion_beta_version(project_id: str, variant_id: str, version: str) -> dict[str, Any]:
    """Persist `active_version` (`original` | `enhanced`) on `output_variant['automotion_beta']`."""
    _j = jobs_facade()
    if version not in AUTOMOTION_BETA_VERSIONS:
        raise UserFacingError("不支持的版本类型，仅支持 original 或 enhanced", code="validation")

    studio_out_dir = _j.store.directory(project_id) / "output" / "studio"

    def update(data):
        variant = next(
            (item for item in data.get("output_variants") or [] if isinstance(item, dict) and item.get("id") == variant_id),
            None,
        )
        if variant is None:
            raise FileNotFoundError("成片版本不存在")
        state = variant.get("automotion_beta")
        if not isinstance(state, dict):
            state = default_automotion_beta()
            variant["automotion_beta"] = state
        if version == "enhanced":
            enhanced_job_id = str(state.get("enhanced_job_id") or "").strip()
            if not enhanced_job_id:
                raise UserFacingError("当前版本尚未生成增强成片，无法切换", code="validation")
            enhanced_mp4 = studio_out_dir / f"{enhanced_job_id}.mp4"
            if not enhanced_mp4.is_file():
                raise FileNotFoundError("增强成片文件不存在，请重新生成")
        state["active_version"] = version
        state["updated_at"] = _j.store.now()
        return public_automotion_beta(state)

    updated = _j.store.change(project_id, update)
    _emit_beta_event("automotion_beta_version_switched", {"version": version})
    return {"variant_id": variant_id, "automotion_beta": updated}


def _update_automotion_beta_stage(
    project_id: str,
    variant_id: str,
    run_token: str,
    stage: str,
) -> None:
    """Persist real-time stage progress (`analyzing` | `designing` | `rendering`) while running."""
    if stage not in AUTOMOTION_BETA_STAGES:
        return
    _j = jobs_facade()

    def mutate(data):
        variant = next(
            (item for item in data.get("output_variants") or [] if isinstance(item, dict) and item.get("id") == variant_id),
            None,
        )
        if variant is None:
            return
        cur = variant.get("automotion_beta")
        if not isinstance(cur, dict) or cur.get("status") != "running":
            return
        if cur.get("_run_token") and cur.get("_run_token") != run_token:
            return
        cur["stage"] = stage
        cur["updated_at"] = _j.store.now()

    _j.store.change(project_id, mutate)


_NO_WINDOW_SUBREASONS = frozenset({
    "shot_states_missing",
    "no_speaking_shot",
    "protected_region_blocked",
    "all_shots_too_short",
    "no_cues_in_window",
    "other",
})

_PROVIDER_TIERS = frozenset({
    "openai",
    "anthropic",
    "gemini",
    "deepseek",
    "dashscope",
    "volcengine",
    "zhipu",
    "moonshot",
    "minimax",
    "xai",
    "openai_compatible",
    "chatgpt_subscription",
    "sponsor",
    "other",
})

_DETAIL_REASON_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9_:-]{0,63}$")


def _sanitize_detail_reason(raw: Any) -> str | None:
    """Return a safe zero-PII machine slug for telemetry, or None if not a clean code."""
    if not isinstance(raw, str):
        return None
    val = raw.strip().lower()
    if not val or "authorization" in val:
        return None
    if _DETAIL_REASON_SLUG_RE.fullmatch(val):
        return val
    # Map common Pydantic validation messages to safe coarse buckets without leaking field values.
    if "extra_forbidden" in val or "extra inputs" in val:
        return "extra_forbidden"
    if "validation error" in val or "field required" in val:
        return "pydantic_validation"
    if "json" in val:
        return "invalid_json"
    return None


def _classify_provider_tier(provider_type: Any) -> str:
    raw = str(provider_type or "").strip().lower()
    if not raw:
        return "other"
    if raw in _PROVIDER_TIERS:
        return raw
    if "chatgpt" in raw or "siwc" in raw:
        return "chatgpt_subscription"
    if "sponsor" in raw:
        return "sponsor"
    if "dashscope" in raw or "qwen" in raw or "aliyun" in raw:
        return "dashscope"
    if "deepseek" in raw:
        return "deepseek"
    if "gemini" in raw or "google" in raw:
        return "gemini"
    if "anthropic" in raw or "claude" in raw:
        return "anthropic"
    if "volc" in raw or "ark" in raw or "doubao" in raw or "seed" in raw:
        return "volcengine"
    if "zhipu" in raw or "glm" in raw:
        return "zhipu"
    if "moonshot" in raw or "kimi" in raw:
        return "moonshot"
    if "minimax" in raw:
        return "minimax"
    if "xai" in raw or "grok" in raw:
        return "xai"
    if "openai" in raw:
        return "openai_compatible" if "compat" in raw or "custom" in raw else "openai"
    return "other"


def _classify_model_family(model_name: Any) -> str:
    """Classify a model name into a strict zero-PII allowlist family (never emits raw endpoints/names)."""
    raw = str(model_name or "").strip().lower()
    if not raw:
        return "other"
    # Strip any provider prefix like "openai/gpt-4o"
    if "/" in raw:
        raw = raw.rsplit("/", 1)[-1]
    rules = (
        ("gpt-5", "gpt-5"),
        ("gpt-4.1", "gpt-4.1"),
        ("gpt-4o", "gpt-4o"),
        ("gpt-4", "gpt-4"),
        ("o4-mini", "o4-mini"),
        ("o3", "o3"),
        ("claude-sonnet-4", "claude-4"),
        ("claude-opus-4", "claude-4"),
        ("claude-4", "claude-4"),
        ("claude-3-7", "claude-3.7"),
        ("claude-3.7", "claude-3.7"),
        ("claude-3-5", "claude-3.5"),
        ("claude-3.5", "claude-3.5"),
        ("gemini-2.5-pro", "gemini-2.5-pro"),
        ("gemini-2.5-flash", "gemini-2.5-flash"),
        ("gemini-2.0-flash", "gemini-2.0-flash"),
        ("deepseek-r1", "deepseek-r1"),
        ("deepseek-reasoner", "deepseek-r1"),
        ("deepseek-v3", "deepseek-v3"),
        ("deepseek-chat", "deepseek-chat"),
        ("qwen-max", "qwen-max"),
        ("qwen-plus", "qwen-plus"),
        ("qwen-turbo", "qwen-turbo"),
        ("qwen3", "qwen3"),
        ("doubao", "doubao"),
        ("glm", "glm"),
        ("kimi", "kimi"),
        ("minimax", "minimax"),
        ("grok", "grok"),
    )
    for token, family in rules:
        if token in raw:
            return family
    return "other"


def _snapshot_llm_telemetry_meta() -> tuple[str | None, str | None]:
    """Read sanitized (llm_provider_tier, model_family) from the active LLM route without network I/O."""
    try:
        from backend.core.llm_manager import get_llm_manager

        route = get_llm_manager()._snapshot_call_route()
        if route is None or getattr(route, "provider", None) is None:
            return None, None
        info = getattr(route, "info", None)
        info_dict = info if isinstance(info, dict) else {}
        ident = getattr(route, "identity", None)
        ident_dict = ident if isinstance(ident, dict) else {}
        provider = getattr(route, "provider", None)
        provider_type = (
            info_dict.get("backend_provider")
            or info_dict.get("provider")
            or ident_dict.get("provider")
            or getattr(route, "provider_type", None)
            or getattr(provider, "provider_type", None)
        )
        model_name = (
            info_dict.get("model_name")
            or info_dict.get("model")
            or getattr(route, "model_name", None)
            or getattr(provider, "model_name", None)
        )
        return _classify_provider_tier(provider_type), _classify_model_family(model_name)
    except Exception:  # noqa: BLE001
        return None, None


def _settle_automotion_beta(
    project_id: str,
    variant_id: str,
    run_token: str,
    *,
    status: str,
    active_version: str,
    reason: str,
    cutaway_count: int,
    elapsed_ms: int,
    template_id: str,
    prepare_receipt: dict[str, Any],
    export_receipt: dict[str, Any],
    enhanced_job_id: str | None = None,
    enhanced_job_record: dict[str, Any] | None = None,
    trigger: str | None = None,
    aspect: str = "portrait",
    auto_motion_mode: str | None = None,
    detail_reason: str | None = None,
    llm_provider_tier: str | None = None,
    model_family: str | None = None,
    stage_timings_ms: dict[str, int] | None = None,
) -> None:
    _j = jobs_facade()
    settled_event: dict[str, Any] | None = None

    def mutate(data):
        nonlocal settled_event
        variant = next(
            (item for item in data.get("output_variants") or [] if isinstance(item, dict) and item.get("id") == variant_id),
            None,
        )
        if variant is None:
            return
        cur = variant.get("automotion_beta")
        if isinstance(cur, dict):
            if cur.get("_settled_run_token") == run_token:
                return
            if cur.get("_run_token") and cur.get("_run_token") != run_token:
                return
        prev_enhanced = (
            str(cur.get("enhanced_job_id") or "").strip() or None
            if isinstance(cur, dict)
            else None
        )
        prev_trigger = cur.get("trigger") if isinstance(cur, dict) else None
        resolved_trigger = trigger if trigger in AUTOMOTION_BETA_TRIGGERS else (
            prev_trigger if prev_trigger in AUTOMOTION_BETA_TRIGGERS else "manual"
        )
        final_enhanced_id = enhanced_job_id if enhanced_job_id is not None else prev_enhanced
        if enhanced_job_record is not None:
            jobs_list = data.setdefault("jobs", [])
            jobs_list[:] = [j for j in jobs_list if j.get("job_id") != enhanced_job_record.get("job_id")]
            jobs_list.append(enhanced_job_record)

        final_status = status if status in AUTOMOTION_BETA_STATUSES else "failed"
        final_active = active_version if active_version in AUTOMOTION_BETA_VERSIONS else "original"
        final_reason = str(reason or "")
        final_cutaway_count = max(0, int(cutaway_count))
        final_prepare_receipt = dict(prepare_receipt or {})
        final_export_receipt = dict(export_receipt or {})

        # Manual/auto re-run failure must not clobber a previously verified enhanced MP4 on disk.
        if enhanced_job_id is None and prev_enhanced and isinstance(cur, dict) and cur.get("_prev_status") == "enhanced":
            studio_out = _j.store.directory(project_id) / "output" / "studio"
            if (studio_out / f"{prev_enhanced}.mp4").is_file():
                restored_active = cur.get("_prev_active_version")
                final_status = "enhanced"
                final_active = restored_active if restored_active in AUTOMOTION_BETA_VERSIONS else "enhanced"
                final_cutaway_count = max(0, int(cur.get("_prev_cutaway_count") or 0))
                final_prepare_receipt["last_retry_status"] = status if status in AUTOMOTION_BETA_STATUSES else "failed"
                final_prepare_receipt["last_retry_reason"] = final_reason
                final_export_receipt["last_retry_status"] = status if status in AUTOMOTION_BETA_STATUSES else "failed"
                final_export_receipt["last_retry_reason"] = final_reason
                final_reason = "preserved_previous_enhanced"

        variant["automotion_beta"] = {
            "status": final_status,
            "stage": "",
            "trigger": resolved_trigger,
            "active_version": final_active,
            "enhanced_job_id": final_enhanced_id,
            "reason": final_reason,
            "cutaway_count": final_cutaway_count,
            "elapsed_ms": max(0, int(elapsed_ms)),
            "template_id": str(template_id or ""),
            "prepare_receipt": final_prepare_receipt,
            "export_receipt": final_export_receipt,
            "updated_at": _j.store.now(),
            "_settled_run_token": run_token,
        }
        outcome_val = status if status in ("enhanced", "kept_live", "fallback", "failed") else "failed"
        resolved_aspect = aspect if aspect in ("auto", "portrait", "landscape", "original") else "portrait"
        fin_props: dict[str, Any] = {
            "outcome": outcome_val,
            "reason": str(reason or "unknown"),
            "cutaway_count": max(0, int(cutaway_count)),
            "duration_ms": max(0, int(elapsed_ms)),
            "aspect": resolved_aspect,
            "template_id": str(template_id or "editorial"),
            "trigger": resolved_trigger,
        }
        if auto_motion_mode in ("top1", "all", "off"):
            fin_props["auto_motion_mode"] = auto_motion_mode
        raw_detail = (
            detail_reason
            or (final_export_receipt.get("detail_reason") if isinstance(final_export_receipt, dict) else None)
            or (final_prepare_receipt.get("detail_reason") if isinstance(final_prepare_receipt, dict) else None)
        )
        safe_detail = _sanitize_detail_reason(raw_detail)
        if safe_detail:
            fin_props["detail_reason"] = safe_detail
        if str(reason or "") == "no_window" and safe_detail in _NO_WINDOW_SUBREASONS:
            fin_props["no_window_subreason"] = safe_detail
        if llm_provider_tier in _PROVIDER_TIERS:
            fin_props["llm_provider_tier"] = llm_provider_tier
        if isinstance(model_family, str) and model_family:
            fin_props["model_family"] = model_family
        if isinstance(stage_timings_ms, dict):
            for key in ("prepare_ms", "render_ms", "splice_ms"):
                val = stage_timings_ms.get(key)
                if isinstance(val, int) and val >= 0:
                    fin_props[key] = val
        if isinstance(final_prepare_receipt, dict):
            if isinstance(final_prepare_receipt.get("repair_attempted"), bool):
                fin_props["repair_attempted"] = final_prepare_receipt["repair_attempted"]
            if isinstance(final_prepare_receipt.get("repair_succeeded"), bool):
                fin_props["repair_succeeded"] = final_prepare_receipt["repair_succeeded"]
        if isinstance(final_export_receipt, dict):
            raw_splice_mode = final_export_receipt.get("splice_mode")
            if raw_splice_mode in ("smart_concat", "single_pass_fallback", "legacy_layered"):
                fin_props["splice_mode"] = raw_splice_mode
            raw_render_mode = final_export_receipt.get("render_mode")
            if raw_render_mode in ("overlay_transparent", "cutaway_fullscreen"):
                fin_props["render_mode"] = raw_render_mode
        settled_event = fin_props

    _j.store.change(project_id, mutate)
    if settled_event is not None:
        _emit_beta_event("automotion_beta_finished", settled_event)


def _shot_states_match_scene(shot_states: Any, duration: float) -> bool:
    """Return True iff `shot_states` is non-empty, monotonic, and matches `duration`."""
    if not isinstance(shot_states, list) or not shot_states or duration <= 0:
        return False
    last = 0.0
    for row in shot_states:
        if not isinstance(row, dict):
            return False
        try:
            lo = float(row["shot_start"])
            hi = float(row["shot_end"])
        except (KeyError, TypeError, ValueError):
            return False
        if not (math.isfinite(lo) and math.isfinite(hi)):
            return False
        if lo < last - 1e-6 or hi <= lo or hi > duration + 1e-3:
            return False
        last = hi
    return True


def _ensure_scene_shot_states(video: Path, draft: Draft, *, width: int, height: int, cues: list[dict[str, Any]] | None = None) -> list[dict[str, Any]]:
    """Ensure every scene carries valid `ShotFramingState` + `ProtectedRegion` matching its duration."""
    scene_dicts = [s.model_dump() for s in draft.scenes]
    valid_flags = [
        _shot_states_match_scene(s.get("shot_states"), max(0.0, float(s["end"]) - float(s["start"])))
        for s in scene_dicts
    ]
    if all(valid_flags):
        return scene_dicts

    # Discard any stale/mismatched shot_states so ink_context never crashes on state_clock
    # and framing.auto_frame recomputes fresh states for the edited scene bounds.
    clean_scene_dicts: list[dict[str, Any]] = []
    clean_scenes = []
    for idx, (s_dict, s_model) in enumerate(zip(scene_dicts, draft.scenes)):
        if valid_flags[idx]:
            clean_scene_dicts.append(s_dict)
            clean_scenes.append(s_model)
        else:
            d_copy = dict(s_dict)
            d_copy["shot_states"] = None
            clean_scene_dicts.append(d_copy)
            clean_scenes.append(s_model.model_copy(update={"shot_states": None}))

    from backend.services.publish_export import _probe
    from backend.services.studio import framing

    if not framing.is_installed():
        return clean_scene_dicts
    info = _probe(video)
    source_w = int(info.get("width") or 0)
    source_h = int(info.get("height") or 0)
    if source_w <= 0 or source_h <= 0:
        return clean_scene_dicts

    draft_for_framing = draft.model_copy(update={"scenes": clean_scenes})
    try:
        scans = framing.scan_speakers(video, draft_for_framing.scenes)
        framed = framing.auto_frame(
            video,
            draft_for_framing,
            source_w,
            source_h,
            window=(width, height),
            scans=scans,
            cues=cues,
        )
    except (
        project_cancellation.JobStopped,
        project_cancellation.ProjectDeleted,
        project_cancellation.ServiceRestarted,
    ):
        raise
    except Exception as error:  # noqa: BLE001 - unknown shots safely stay live
        logger.warning("AutoMotion Beta shot solver failed (%s); preserving live on unknown shots", type(error).__name__)
        return clean_scene_dicts

    by_id = {row["id"]: row for row in (framed.get("scenes") or []) if isinstance(row, dict) and "id" in row}
    enriched: list[dict[str, Any]] = []
    for scene in clean_scene_dicts:
        solved = by_id.get(scene["id"])
        if solved is not None:
            merged = dict(scene)
            duration = max(0.0, float(merged["end"]) - float(merged["start"]))
            if not merged.get("shot_states") and _shot_states_match_scene(solved.get("shot_states"), duration):
                merged["shot_states"] = solved["shot_states"]
            if solved.get("has_demo_slide"):
                merged["has_demo_slide"] = True
            enriched.append(merged)
        else:
            enriched.append(scene)
    return enriched


def _extract_source_cues(project_id: str, draft: Draft) -> list[dict[str, Any]]:
    """Extract ordered source-second cues overlapping `draft.scenes`."""
    cues: list[dict[str, Any]] = []
    if draft.packaging is not None and getattr(draft.packaging, "cues", None):
        for cue in draft.packaging.cues:
            text = str(getattr(cue, "text", "") or "").strip()
            start = float(getattr(cue, "start", 0.0))
            end = float(getattr(cue, "end", 0.0))
            if text and end > start and any(start < scene.end and end > scene.start for scene in draft.scenes):
                cues.append({"start": start, "end": end, "text": text})
    if cues:
        cues.sort(key=lambda r: (r["start"], r["end"]))
        return cues

    from backend.pipeline.quality import to_seconds
    from backend.services.publish_export import _load_srt_entries
    from backend.services.studio.speech_unit import trim_cue_to_window

    entries = _load_srt_entries(project_id)
    for entry in entries or []:
        try:
            start = float(to_seconds(entry["start_time"]))
            end = float(to_seconds(entry["end_time"]))
        except (ValueError, TypeError, KeyError):
            continue
        text = str(entry.get("text") or "").strip()
        if not text or end <= start:
            continue
        words = entry.get("words") if isinstance(entry.get("words"), (list, tuple)) else None
        for scene in draft.scenes:
            if start >= scene.end or end <= scene.start:
                continue
            clipped_start = max(start, scene.start)
            clipped_end = min(end, scene.end)
            if clipped_end <= clipped_start:
                continue
            cue_text = text
            if start < scene.start or end > scene.end:
                cue_text = trim_cue_to_window(
                    text, start, end, scene.start, scene.end, words=words
                )
                if not cue_text:
                    continue
            cues.append({"start": clipped_start, "end": clipped_end, "text": cue_text})
    cues.sort(key=lambda r: (r["start"], r["end"]))
    return cues


def _make_single_shot_llm_call():
    """Build a synchronous single-shot `llm_call(prompt, data, *, timeout_s)` with zero retries/failover."""

    def llm_call(prompt: str, data: Any, *, timeout_s: float = AUTOMOTION_BETA_BUDGET_SEC):
        from backend.core.job_budget import clip_step_budget
        from backend.core.llm_degrade import fail_fast_on_timeout, single_attempt_cap
        from backend.core.llm_manager import get_llm_manager

        mgr = get_llm_manager()
        route = mgr._snapshot_call_route()
        if route.provider is None:
            raise UserFacingError("文字模型未配置", code="llm_not_configured")

        bounded_timeout = max(1.0, min(AUTOMOTION_BETA_BUDGET_SEC, float(timeout_s)))
        with clip_step_budget(bounded_timeout), single_attempt_cap(), fail_fast_on_timeout():
            return mgr.call(
                prompt,
                data,
                _route=route,
                _retry_managed=True,
            )

    return llm_call


def _build_overlay_packaging(project_id: str, draft: Draft, template_id: str) -> Any:
    if draft.packaging is not None:
        return draft.packaging
    from backend.services.publish_export import _load_srt_entries
    from backend.services.studio.packaging import draft_lines
    from backend.services.studio.templates import registry as template_registry

    entries = _load_srt_entries(project_id) if draft.subtitles else []
    burns_header = False
    if template_registry.is_html_template(template_id):
        layout_spec = template_registry.get(template_id).effective_caption_layout()
        burns_header = bool(layout_spec and layout_spec.burn_cover_title)
    raw_title = (draft.title or "").strip()
    raw_hook = (draft.hook or "").strip()
    title_lines = [line.strip() for line in raw_title.splitlines() if line.strip()][:2]
    if not title_lines and raw_hook:
        title_lines = [line.strip() for line in raw_hook.splitlines() if line.strip()][:2]
    deck_line = raw_hook if (burns_header and raw_hook and raw_hook != raw_title) else ""
    return {
        "captions_enabled": draft.subtitles,
        "audience_language": draft.language,
        "cues": draft_lines(entries, [scene.model_dump() for scene in draft.scenes]),
        "title": raw_title,
        "title_lines": title_lines,
        "hook": raw_hook,
        "deck": deck_line,
        "title_enabled": bool(title_lines or raw_hook),
    }


def _render_clean_layered_plate(
    project_id: str,
    video: Path,
    draft: Draft,
    dest_path: Path,
    *,
    width: int,
    height: int,
    fps: int = AUTOMOTION_BETA_FPS,
    total_frames: int,
) -> Path:
    """Render a clean pre-caption `layered` live plate (no burned captions or HTML overlay)."""
    from backend.services import render_limits, video_encoder
    from backend.services.publish_export import ExportRequest, _build_filter, _probe
    from backend.services.studio import audio as studio_audio
    from backend.utils.ffmpeg_utils import get_ffmpeg_path

    info = _probe(video)
    keep_audio = draft.original_audio and studio_audio.has_audio(video)
    ffmpeg_bin = get_ffmpeg_path()
    dest_path.parent.mkdir(parents=True, exist_ok=True)

    # Render each scene cleanly without subtitles/title, then concat if multi-scene.
    scene_files: list[Path] = []
    for idx, scene in enumerate(draft.scenes):
        project_cancellation.checkpoint(project_id)
        scene_out = dest_path.parent / f"plate_scene_{idx:03d}.mp4"
        duration = max(0.04, float(scene.end) - float(scene.start))
        req = ExportRequest(
            project_id,
            draft.id,
            layout=draft.layout if draft.layout in ("crop", "blur", "fit", "keep") else "crop",
        )
        # Build clean picture filter (no srt, no hook, no cover title) matching draft aspect/crop.
        spec = {
            "w": width,
            "h": height,
            "src_w": int(info.get("width") or width),
            "src_h": int(info.get("height") or height),
            "crop_x": scene.crop_x,
            "crop_track": scene.crop_track,
            "aspect": draft.aspect,
        }
        try:
            built = _build_filter(req, spec, None, None, None, draft.subtitle_style)
        except Exception:  # noqa: BLE001
            built = None

        cmd = [
            ffmpeg_bin,
            "-y",
            "-v",
            "error",
            *render_limits.input_args(),
            "-ss",
            f"{float(scene.start):.6f}",
            "-t",
            f"{duration:.6f}",
            "-i",
            str(video),
        ]
        if isinstance(built, tuple) and len(built) == 2 and built[0] and built[1]:
            graph, last = built
            graph = (
                graph.replace(
                    f"[fg]scale={width}:-2,setsar=1[fg2]",
                    f"[fg]scale={width}:{height}:force_original_aspect_ratio=decrease,setsar=1[fg2]",
                )
                .replace(
                    f"[fg]scale={width}:-2[fg2]",
                    f"[fg]scale={width}:{height}:force_original_aspect_ratio=decrease[fg2]",
                )
            )
            if req.layout == "crop":
                from backend.services.studio.framing import layout_filter, on_cut_frames

                lf = layout_filter(on_cut_frames(scene), draft.crop_x, width, height)
                graph = (
                    graph.replace(
                        f"[0:v]scale={width}:{height}:force_original_aspect_ratio=increase,crop={width}:{height},setsar=1[base]",
                        lf,
                    )
                    .replace(
                        f"[0:v]scale={width}:{height}:force_original_aspect_ratio=increase,crop={width}:{height}[base]",
                        lf,
                    )
                )
            cmd.extend(
                [
                    "-filter_complex",
                    f"{graph};[{last}]fps={fps},format=yuv420p[plate_v]",
                    "-map",
                    "[plate_v]",
                ]
            )
            if keep_audio:
                cmd.extend(["-map", "0:a?"])
        else:
            if req.layout in ("fit", "keep"):
                fallback_vf = (
                    f"scale={width}:{height}:force_original_aspect_ratio=decrease,"
                    f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2:black,setsar=1,fps={fps},format=yuv420p"
                )
            else:
                fallback_vf = (
                    f"scale={width}:{height}:force_original_aspect_ratio=increase,"
                    f"crop={width}:{height},setsar=1,fps={fps},format=yuv420p"
                )
            cmd.extend(["-vf", fallback_vf])
        cmd.extend(
            [
                "-r",
                str(fps),
                "-fps_mode",
                "cfr",
                "-c:v",
                "libx264",
                "-preset",
                "veryfast",
                "-crf",
                "16",
                "-pix_fmt",
                "yuv420p",
            ]
        )
        if keep_audio:
            cmd.extend(["-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2"])
        else:
            cmd.append("-an")
        cmd.extend([*render_limits.output_args(), str(scene_out)])
        full_cmd, priority = render_limits.low_priority(cmd)
        project_cancellation.run(full_cmd, check=True, capture_output=True, text=True, timeout=300, **priority)
        scene_files.append(scene_out)

    if len(scene_files) == 1:
        raw_plate = scene_files[0]
    else:
        from backend.services.studio.packaging_html import concat_quote

        concat_list = dest_path.parent / "plate_concat.txt"
        concat_list.write_text(
            "\n".join(f"file {concat_quote(p)}" for p in scene_files) + "\n",
            encoding="utf-8",
        )
        raw_plate = dest_path.parent / "plate_joined.mp4"
        cmd = [
            ffmpeg_bin,
            "-y",
            "-v",
            "error",
            "-f",
            "concat",
            "-safe",
            "0",
            "-i",
            str(concat_list),
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-crf",
            "16",
            "-pix_fmt",
            "yuv420p",
            "-r",
            str(fps),
            "-fps_mode",
            "cfr",
        ]
        if keep_audio:
            cmd.extend(["-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2"])
        else:
            cmd.append("-an")
        cmd.append(str(raw_plate))
        full_cmd, priority = render_limits.low_priority(cmd)
        project_cancellation.run(full_cmd, check=True, capture_output=True, text=True, timeout=300, **priority)

    # Trim/pad video strictly to exact `total_frames` so LayeredFrameClock matches frame-for-frame,
    # and cap audio independently at exact target duration (NEVER `-shortest`) so:
    #   - a short AAC audio track never truncates video tail frames, and
    #   - a long audio track never stretches the container beyond the video frame clock.
    target_sec = total_frames / float(fps)
    trim_cmd = [
        ffmpeg_bin,
        "-y",
        "-v",
        "error",
        "-i",
        str(raw_plate),
        "-vf",
        f"fps={fps},tpad=stop_mode=clone:stop_duration=0.5,trim=end_frame={total_frames},setpts=PTS-STARTPTS,format=yuv420p",
        "-frames:v",
        str(total_frames),
        "-r",
        str(fps),
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-crf",
        "16",
        "-pix_fmt",
        "yuv420p",
    ]
    if keep_audio:
        trim_cmd.extend(
            [
                "-af",
                f"atrim=end={target_sec:.6f},asetpts=PTS-STARTPTS",
                "-c:a",
                "aac",
                "-b:a",
                "192k",
                "-ar",
                "48000",
                "-ac",
                "2",
            ]
        )
    else:
        trim_cmd.append("-an")
    trim_cmd.append(str(dest_path))
    full_cmd, priority = render_limits.low_priority(trim_cmd)
    project_cancellation.run(full_cmd, check=True, capture_output=True, text=True, timeout=300, **priority)
    _ = video_encoder  # keep module reference consistent with render pipeline
    return dest_path


def _composite_single_caption_pass(
    substituted_plate: Path,
    final_output_path: Path,
    *,
    overlay_path: Path,
    expected_frames: int,
    has_audio: bool,
    project_id: str,
) -> dict[str, Any]:
    """Composite the single HTML caption overlay onto the substituted plate and verify via ffprobe."""
    from backend.services import render_limits
    from backend.services.publish_export import _probe
    from backend.services.studio.automotion.studio_bridge import _probe_media_stats
    from backend.utils.ffmpeg_utils import get_ffmpeg_path, get_ffprobe_path

    project_cancellation.checkpoint(project_id)
    ffmpeg_bin = get_ffmpeg_path()
    partial = final_output_path.with_name(final_output_path.name + ".partial.mp4")
    partial.unlink(missing_ok=True)
    final_output_path.parent.mkdir(parents=True, exist_ok=True)

    cmd = [
        ffmpeg_bin,
        "-y",
        "-v",
        "error",
        *render_limits.input_args(),
        "-i",
        str(substituted_plate),
        "-i",
        str(overlay_path),
        "-filter_complex",
        "[0:v][1:v]overlay=0:0:eof_action=repeat,format=yuv420p[v]",
        "-map",
        "[v]",
    ]
    if has_audio:
        cmd.extend(["-map", "0:a?", "-c:a", "copy"])
    else:
        cmd.append("-an")
    cmd.extend(
        [
            "-frames:v",
            str(expected_frames),
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-crf",
            "18",
            "-pix_fmt",
            "yuv420p",
            "-movflags",
            "+faststart",
            *render_limits.output_args(),
            str(partial),
        ]
    )
    full_cmd, priority = render_limits.low_priority(cmd)
    try:
        project_cancellation.run(full_cmd, check=True, capture_output=True, text=True, timeout=300, **priority)
        probed = _probe(partial)
        if not probed or int(probed.get("width") or 0) <= 0 or int(probed.get("height") or 0) <= 0:
            raise RuntimeError("caption_pass_probe_failed")
        stats = _probe_media_stats(partial, ffprobe_bin=get_ffprobe_path())
        if not stats:
            raise RuntimeError("caption_pass_probe_failed")
        if has_audio and not stats["has_audio"]:
            raise RuntimeError("caption_pass_audio_missing")
        actual_frames = int(stats["nb_read_frames"])
        if abs(actual_frames - expected_frames) > 1:
            raise RuntimeError(f"caption_pass_frame_mismatch:{actual_frames}!={expected_frames}")
        partial.replace(final_output_path)
        return {
            "status": "enhanced",
            "width": int(probed.get("width") or 0),
            "height": int(probed.get("height") or 0),
            "duration": float(probed.get("duration") or 0.0),
            "frames": actual_frames,
            "audio": bool(stats["has_audio"]),
        }
    finally:
        with suppress(OSError):
            partial.unlink(missing_ok=True)


def _should_apply_brand_outro(
    data: dict[str, Any],
    orig_job: dict[str, Any],
    orig_res: dict[str, Any],
) -> bool:
    """Return True when the original variant render had brand outro applied/enabled."""
    if "outro_applied" in orig_res:
        return bool(orig_res.get("outro_applied"))
    if "brand_outro" in orig_job:
        return bool(orig_job.get("brand_outro"))
    gen = data.get("generation") if isinstance(data.get("generation"), dict) else {}
    branding = gen.get("branding") if isinstance(gen.get("branding"), dict) else {}
    if "brand_outro" in branding:
        return bool(branding.get("brand_outro"))
    return False


@_tracked("render")
def _run_automotion_beta_job(
    project_id: str,
    variant_id: str,
    run_token: str,
    *,
    trigger: str = "manual",
    auto_motion_mode: str | None = None,
) -> None:
    """Worker entrypoint for AutoMotion Beta enhancement."""
    _j = jobs_facade()
    norm_trigger = trigger if trigger in AUTOMOTION_BETA_TRIGGERS else "manual"
    started = time.monotonic()
    template_id = ""
    aspect = "portrait"
    prepare_receipt: dict[str, Any] = {}
    export_receipt: dict[str, Any] = {}
    llm_provider_tier: str | None = None
    model_family: str | None = None
    stage_timings_ms: dict[str, int] = {}

    def _elapsed_ms() -> int:
        return max(0, int((time.monotonic() - started) * 1000))

    def _finish(
        status: str,
        reason: str,
        *,
        active_version: str = "original",
        cutaway_count: int = 0,
        enhanced_job_id: str | None = None,
        enhanced_job_record: dict[str, Any] | None = None,
        detail_reason: str | None = None,
    ) -> None:
        elapsed = _elapsed_ms()
        _settle_automotion_beta(
            project_id,
            variant_id,
            run_token,
            status=status,
            active_version=active_version,
            reason=reason,
            cutaway_count=cutaway_count,
            elapsed_ms=elapsed,
            template_id=template_id,
            prepare_receipt=prepare_receipt,
            export_receipt=export_receipt,
            enhanced_job_id=enhanced_job_id,
            enhanced_job_record=enhanced_job_record,
            trigger=norm_trigger,
            aspect=aspect,
            auto_motion_mode=auto_motion_mode,
            detail_reason=detail_reason,
            llm_provider_tier=llm_provider_tier,
            model_family=model_family,
            stage_timings_ms=stage_timings_ms,
        )

    scratch_dir = Path(tempfile.mkdtemp(prefix=f"ac-am-beta-{variant_id[:8]}-"))
    enhanced_mp4: Path | None = None
    try:
        project_cancellation.checkpoint(project_id)
        data = _j.store.read(project_id)
        variant, orig_job, draft_dict = _find_variant_and_draft(data, variant_id)
        from backend.services.studio.models import sanitize_draft_dict

        draft = Draft.model_validate(sanitize_draft_dict(draft_dict))
        video = Path(_j.source(project_id))

        orig_res = orig_job.get("result") or {}
        if draft.aspect in ("portrait", "landscape"):
            aspect = draft.aspect
        else:
            aspect = "landscape" if int(orig_res.get("width") or 0) > int(orig_res.get("height") or 0) else "portrait"
        width, height = (1920, 1080) if aspect == "landscape" else (1080, 1920)
        raw_template_candidate = _raw_variant_template_id(variant, orig_job)

        from backend.services.studio.automotion.smart_splice import (
            SpliceCutaway,
            composite_window_caption,
            probe_source_stream,
            smart_splice_cutaways,
        )
        from backend.services.studio.automotion.studio_bridge import _resolve_ffprobe_bin
        from backend.utils.ffmpeg_utils import get_ffmpeg_path

        ffmpeg_bin = get_ffmpeg_path()
        ffprobe_bin = _resolve_ffprobe_bin(ffmpeg_bin)
        orig_job_id = str(variant.get("render_job_id") or "").strip()
        studio_out_dir = _j.store.directory(project_id) / "output" / "studio"
        orig_mp4 = (studio_out_dir / f"{orig_job_id}.mp4") if orig_job_id else None
        orig_stream_raw = (
            probe_source_stream(orig_mp4, ffprobe_bin=ffprobe_bin, ffmpeg_bin=ffmpeg_bin)
            if orig_mp4 is not None and orig_mp4.is_file()
            else None
        )
        # Only use smart-splice when `orig_mp4` matches the expected output canvas dimensions;
        # mismatched or synthetic stub dimensions fall back safely to the legacy layered path.
        orig_stream = (
            orig_stream_raw
            if orig_stream_raw is not None
            and orig_stream_raw.width == width
            and orig_stream_raw.height == height
            else None
        )

        # In Mode 2 (transparent in-frame overlay on `orig_mp4`), we NEVER re-render the
        # original template's captions, so V3 templates (e.g. roundtable_air_16x9,
        # polar_press_9x16) natively keep their own layout, occupancy measurement, and
        # extracted palette/fonts instead of being forced back to built-in editorial.
        from backend.services.studio.automotion import ink_render as _ink_render
        from backend.services.studio.templates import registry as _tpl_registry

        builtin_plan_tpl = "editorial_landscape" if aspect == "landscape" else "editorial"
        if (
            orig_stream is not None
            and orig_mp4 is not None
            and raw_template_candidate
            and raw_template_candidate not in ("classic", "none")
            and _tpl_registry.is_html_template(raw_template_candidate)
        ):
            template_id = raw_template_candidate
            expected_theme_aspect = "landscape" if template_id == "editorial_landscape" else "portrait"
            plan_template_id = (
                template_id
                if (template_id in _ink_render.THEMES and expected_theme_aspect == aspect)
                else builtin_plan_tpl
            )
        else:
            template_id = _resolve_variant_template_id(variant, orig_job, aspect)
            plan_template_id = template_id
        template_digest = _compute_template_digest(template_id)

        total_duration = sum(max(0.0, float(s.end) - float(s.start)) for s in draft.scenes)
        want_outro = _should_apply_brand_outro(data, orig_job, orig_res)
        if orig_stream is not None:
            effective_fps_num, effective_fps_den = orig_stream.fps_num, orig_stream.fps_den
            effective_fps = effective_fps_num / effective_fps_den
            outro_seconds = float(orig_res.get("outro_seconds") or 0.0)
            if outro_seconds <= 0.0 and want_outro and orig_stream.duration > total_duration + 0.5:
                outro_seconds = round(orig_stream.duration - total_duration, 3)
        else:
            effective_fps_num, effective_fps_den = AUTOMOTION_BETA_FPS, 1
            effective_fps = float(AUTOMOTION_BETA_FPS)
            outro_seconds = 0.0
        total_frames = max(1, int(round(total_duration * effective_fps)))

        # 0. Zero-cost preflight checks before spending any LLM call or shot-solver work.
        _update_automotion_beta_stage(project_id, variant_id, run_token, "analyzing")
        if not _is_llm_ready():
            _finish("fallback", "llm_not_configured")
            return
        if not _is_packaging_runtime_ready():
            _finish("fallback", "missing_packaging_runtime")
            return
        if any(
            not _shot_states_match_scene(s.shot_states, max(0.0, float(s.end) - float(s.start)))
            for s in draft.scenes
        ) and not _is_framing_runtime_ready():
            _finish("fallback", "missing_framing_runtime")
            return

        # 1. Ensure real ShotFramingState + ProtectedRegion (including landscape!).
        source_cues = _extract_source_cues(project_id, draft)
        enriched_scenes = _ensure_scene_shot_states(video, draft, width=width, height=height, cues=source_cues)

        # 2. Prepare AutoMotion Ink cutaways (side-effect free, <= 25s).
        _update_automotion_beta_stage(project_id, variant_id, run_token, "designing")
        from backend.services.studio.automotion import prepare_ink_cutaways
        from backend.services.studio import packaging_html

        caption_safe_rect = _caption_safe_rect_for_aspect(aspect)
        base_revision = hashlib.sha256(
            f"{project_id}:{variant_id}:{variant.get('render_job_id')}:{template_id}".encode("utf-8")
        ).hexdigest()
        clip_context = {
            "base": {
                "revision": base_revision,
                "aspect": aspect,
                "width": width,
                "height": height,
                "fps_num": effective_fps_num,
                "fps_den": effective_fps_den,
                "frames": total_frames,
                "stage": "layered",
                "capabilities": ["live", "cutaway"],
                "plate_ref": f"plate_{variant_id}"[:80],
                "matte_ref": None,
                "caption_owner": "html_template",
                "caption_enabled": bool(draft.subtitles),
                "motion_allowed": True,
                "locked_template": plan_template_id,
                "timing": "cue",
            },
            "scenes": enriched_scenes,
            "source_cues": source_cues,
            "template_id": plan_template_id,
            "template_digest": template_digest,
            "caption_safe_rect": caption_safe_rect,
            "language": draft.language or "zh",
            "clip_title": draft.title or "",
            "llm_policy": {
                "max_calls": 2,
                "timeout_s": AUTOMOTION_BETA_BUDGET_SEC,
                "allow_cloud_llm": True,
            },
        }
        llm_provider_tier, model_family = _snapshot_llm_telemetry_meta()
        prepare_started = time.monotonic()
        llm_call = _make_single_shot_llm_call()
        norm_aspect = "landscape" if aspect == "landscape" else "portrait"
        raw_tid = raw_template_candidate or template_id
        from backend.services.studio.automotion.overlay_layout import (
            build_signed_design_tokens,
            extract_framing_geometry,
            extract_template_slot_blockers,
            extract_template_style_tokens,
            solve_safe_overlay_box,
        )

        overlay_style_tokens = extract_template_style_tokens(raw_tid, norm_aspect)
        prepare_design_tokens: dict[str, Any] | None = None
        if raw_tid and raw_tid != plan_template_id and raw_tid not in ("classic", "none"):
            try:
                prepare_design_tokens = build_signed_design_tokens(
                    plan_template_id, overlay_style_tokens, norm_aspect
                )
            except Exception:  # noqa: BLE001 - fall back to built-in tokens if signing fails
                prepare_design_tokens = None
        plan = prepare_ink_cutaways(
            clip_context,
            prepare_design_tokens,
            llm_call,
            budget_sec=AUTOMOTION_BETA_BUDGET_SEC,
        )
        stage_timings_ms["prepare_ms"] = max(0, int((time.monotonic() - prepare_started) * 1000))
        prepare_receipt = plan.receipt.to_dict()
        if template_id and template_id != plan_template_id:
            prepare_receipt["template_id"] = template_id
        if plan.receipt.status != "enhanced":
            _finish(plan.receipt.status, plan.receipt.reason, detail_reason=getattr(plan.receipt, "detail_reason", None))
            return

        # 3. Measure actual template occupancy in caption_only mode & render Ink cutaways.
        _update_automotion_beta_stage(project_id, variant_id, run_token, "rendering")
        render_started = time.monotonic()
        project_cancellation.checkpoint(project_id)
        safe_area = _j.template_export_kwargs(variant).get("safe_area") or "xiaohongshu"
        overlay_packaging = _build_overlay_packaging(project_id, draft, template_id)
        from backend.services.studio.overlay_fill import build_fill, paint_fill

        base_fill = paint_fill(
            build_fill(
                overlay_packaging,
                total_duration,
                fps=max(1, int(round(effective_fps))),
                safe_area=safe_area,
                scenes=draft.scenes,
                template=template_id,
                word_timing=packaging_html.load_project_word_timing(project_id),
                transcript=packaging_html.load_project_transcript(project_id),
                strip_caption_punctuation=draft.strip_caption_punctuation,
                subtitle_mode=draft.subtitle_mode,
                caption_appearance=draft.caption_appearance,
            ),
            overlay_packaging,
            template_id,
        )
        base_fill = {
            **base_fill,
            "canvas": {"width": width, "height": height},
            "aspect": aspect,
        }

        measured_occupied: list[dict[str, float]] = []
        is_mode2_path = orig_stream is not None and orig_mp4 is not None

        def measure(direction):
            import inspect as _inspect

            windows = [
                (int(a.start), int(a.end))
                for a in direction.plan.actions
                if getattr(a, "mode", None) != "live"
            ]
            measure_kwargs: dict[str, Any] = {
                "fps": effective_fps,
                "caption_safe_rect": caption_safe_rect,
            }
            if is_mode2_path and "automotion_mode" in _inspect.signature(
                packaging_html.measure_template_occupancy
            ).parameters:
                # Mode 2 composites onto the full rendered plate (which keeps persistent
                # titles/kickers/badges), so measure in `normal` mode instead of `caption_only`.
                measure_kwargs["automotion_mode"] = "normal"
            rows = packaging_html.measure_template_occupancy(
                template_id,
                base_fill,
                windows,
                **measure_kwargs,
            )
            for row in rows or ():
                if isinstance(row, dict):
                    for key in ("title_bounds", "caption_bounds", "occupied_rects"):
                        for rect in row.get(key) or ():
                            if isinstance(rect, dict):
                                measured_occupied.append(rect)
            return rows

        # Mode 2 (transparent in-frame overlay): default on real-media fast-path when a
        # guaranteed non-overlapping safe zone exists after measuring real template occupancy;
        # otherwise cleanly preserve live (`kept_live` / `unsafe_composition`).
        overlay_box_dict: dict[str, Any] | None = None
        if is_mode2_path:
            import inspect
            from backend.services.publish_export import _probe as _probe_source

            has_framing_state = any(
                _shot_states_match_scene(
                    sc.get("shot_states"),
                    max(0.0, float(sc["end"]) - float(sc["start"])),
                )
                for sc in enriched_scenes
            )
            cutaway_span_sec: tuple[float, float] | None = None
            if getattr(plan, "windows", None):
                try:
                    win_lo = min(int(a) for a, _ in plan.windows) / max(1e-6, effective_fps)
                    win_hi = max(int(b) for _, b in plan.windows) / max(1e-6, effective_fps)
                    if win_hi > win_lo:
                        cutaway_span_sec = (win_lo, win_hi)
                except (TypeError, ValueError):
                    cutaway_span_sec = None
            src_size: tuple[int, int] | None = None
            try:
                src_info = _probe_source(video) if video.is_file() else {}
                sw = int((src_info or {}).get("width") or 0)
                sh = int((src_info or {}).get("height") or 0)
                if sw > 0 and sh > 0:
                    src_size = (sw, sh)
            except Exception:  # noqa: BLE001
                src_size = None
            effective_picture_layout = draft.layout
            if raw_tid and _tpl_registry.is_html_template(raw_tid):
                try:
                    tpl_spec = _tpl_registry.get(raw_tid)
                    locked_layout = getattr(getattr(tpl_spec, "base", None), "picture_layout", "auto")
                    burned_captions = bool(draft.packaging and draft.packaging.burned_captions)
                    if locked_layout == "crop" and (getattr(draft, "preserve_full_frame", False) or burned_captions):
                        locked_layout = "auto"
                    if locked_layout not in ("auto", effective_picture_layout):
                        effective_picture_layout = locked_layout
                except Exception:  # noqa: BLE001
                    pass
            face_boxes, protected_boxes = extract_framing_geometry(
                enriched_scenes,
                layout=effective_picture_layout,
                src_size=src_size,
                out_size=(width, height),
                default_crop_x=float(draft.crop_x if draft.crop_x is not None else 0.5),
                window_sec=cutaway_span_sec,
                preserve_full_frame=bool(getattr(draft, "preserve_full_frame", False)),
            )
            raw_slot_blockers = extract_template_slot_blockers(
                raw_tid,
                norm_aspect,
                window_sec=cutaway_span_sec,
            )

            def _solve_after_measure(occ_rects: list[dict[str, Any]]) -> dict[str, Any] | None:
                nonlocal overlay_box_dict
                solved = solve_safe_overlay_box(
                    aspect=norm_aspect,
                    face_boxes=face_boxes,
                    caption_safe_rect=caption_safe_rect,
                    occupied_rects=[*occ_rects, *protected_boxes, *raw_slot_blockers],
                    has_framing_state=has_framing_state,
                )
                overlay_box_dict = solved.to_dict() if solved is not None else None
                return overlay_box_dict

            render_params = inspect.signature(plan.render).parameters
            if "overlay_box_solver" in render_params:
                prepared = plan.render(
                    measure=measure,
                    folder=scratch_dir / "ink_cuts",
                    render_mode="overlay_transparent",
                    overlay_box_solver=_solve_after_measure,
                    style_override=overlay_style_tokens,
                )
            else:
                prepared = plan.render(measure=measure, folder=scratch_dir / "ink_cuts")
        else:
            prepared = plan.render(measure=measure, folder=scratch_dir / "ink_cuts")
        if prepared.status != "prepared" or not prepared.intervals:
            stage_timings_ms["render_ms"] = max(0, int((time.monotonic() - render_started) * 1000))
            export_receipt = {"status": prepared.status, "applied": False}
            final_status = "kept_live" if prepared.status == "unsafe_composition" else "fallback"
            _finish(final_status, prepared.status)
            return

        # Fail-fast guard: verify every cutaway asset exists and meets frame budget BEFORE
        # spending time on full-clip plate rendering or overlay capture.
        from backend.services.studio.automotion.studio_bridge import (
            CutawayInterval,
            LayeredFrameClock,
            _available_frames_at_target_fps,
            _probe_media_stats,
        )

        if ffprobe_bin:
            iv_clock = LayeredFrameClock(
                fps_num=effective_fps_num,
                fps_den=effective_fps_den,
                frames=total_frames,
                width=width,
                height=height,
            )
            for iv in prepared.intervals:
                iv_raw_path = getattr(iv, "video_path", None)
                if not iv_raw_path:
                    continue
                iv_path = Path(iv_raw_path)
                needed = int(iv.end_frame) - int(iv.start_frame)
                if not iv_path.is_file() or iv_path.stat().st_size == 0:
                    if not isinstance(iv, CutawayInterval):
                        continue
                    stage_timings_ms["render_ms"] = max(0, int((time.monotonic() - render_started) * 1000))
                    export_receipt = {"status": "missing_cutaway_asset", "applied": False}
                    _finish("fallback", "missing_cutaway_asset")
                    return
                iv_stats = _probe_media_stats(iv_path, ffprobe_bin=ffprobe_bin)
                if iv_stats is not None and _available_frames_at_target_fps(iv_stats, iv_clock) < needed:
                    stage_timings_ms["render_ms"] = max(0, int((time.monotonic() - render_started) * 1000))
                    export_receipt = {"status": "cutaway_asset_too_short", "applied": False}
                    _finish("fallback", "cutaway_asset_too_short", detail_reason="preflight_frame_short")
                    return

        # 4 & 5. Splice cutaways into a brand-new enhanced_job_id MP4.
        # Fast path: when `orig_mp4` is a real probeable video, capture `caption_only`
        # overlays ONLY for cutaway windows (~90-150 frames) and GOP-aligned smart-splice
        # directly onto `orig_mp4` (preserving untouched template segments, brand outro,
        # native FPS, and continuous original audio).
        # Legacy path: when `orig_mp4` is absent or non-video (e.g. unit-test stubs),
        # fall back cleanly to the full layered plate + hook pipeline.
        project_cancellation.checkpoint(project_id)
        enhanced_job_id = uuid.uuid4().hex
        studio_out = _j.store.directory(project_id) / "output" / "studio"
        studio_out.mkdir(parents=True, exist_ok=True)
        enhanced_mp4 = studio_out / f"{enhanced_job_id}.mp4"

        if orig_stream is not None and orig_mp4 is not None:
            all_overlay = bool(prepared.intervals) and all(
                bool(getattr(iv, "overlay_mode", False)) for iv in prepared.intervals
            )
            effective_render_mode = "overlay_transparent" if all_overlay else "cutaway_fullscreen"
            caption_windows = [
                (int(iv.start_frame), int(iv.end_frame))
                for iv in prepared.intervals
                if int(iv.end_frame) > int(iv.start_frame) and not getattr(iv, "overlay_mode", False)
            ]
            window_overlays: dict[tuple[int, int], Path] = {}
            if draft.subtitles and caption_windows:
                try:
                    window_overlays = packaging_html.prepare_caption_window_overlays(
                        template_id,
                        base_fill,
                        caption_windows,
                        fps_num=effective_fps_num,
                        fps_den=effective_fps_den,
                        caption_safe_rect=caption_safe_rect,
                        folder=scratch_dir / "caption_windows",
                    )
                except (
                    project_cancellation.JobStopped,
                    project_cancellation.ProjectDeleted,
                    project_cancellation.ServiceRestarted,
                ):
                    raise
                except Exception as ov_err:  # noqa: BLE001
                    err_msg = str(ov_err).strip()
                    err_summary = f"{type(ov_err).__name__}: {err_msg[:180]}" if err_msg else type(ov_err).__name__
                    logger.warning("AutoMotion caption window overlay capture failed (%s)", err_summary)
                    stage_timings_ms["render_ms"] = max(0, int((time.monotonic() - render_started) * 1000))
                    export_receipt = {
                        "status": "overlay_failed",
                        "applied": False,
                        "error_detail": err_summary,
                    }
                    _finish("fallback", "overlay_capture_failed")
                    return

            captioned_dir = scratch_dir / "captioned_cuts"
            splice_cutaways: list[SpliceCutaway] = []
            for idx, iv in enumerate(prepared.intervals):
                s_frame = int(iv.start_frame)
                e_frame = int(iv.end_frame)
                if e_frame <= s_frame:
                    continue
                iv_video = Path(iv.video_path)
                is_ov = bool(getattr(iv, "overlay_mode", False))
                win_ov = None if is_ov else window_overlays.get((s_frame, e_frame))
                if win_ov is not None:
                    cap_mp4 = captioned_dir / f"cut_{idx:02d}.mp4"
                    iv_video = composite_window_caption(
                        iv_video,
                        win_ov,
                        cap_mp4,
                        width=width,
                        height=height,
                        fps_num=effective_fps_num,
                        fps_den=effective_fps_den,
                        ffmpeg_bin=ffmpeg_bin,
                    )
                splice_cutaways.append(
                    SpliceCutaway(
                        start_sec=s_frame * effective_fps_den / effective_fps_num,
                        end_sec=e_frame * effective_fps_den / effective_fps_num,
                        video_path=iv_video,
                        overlay_mode=is_ov,
                    )
                )

            stage_timings_ms["render_ms"] = max(0, int((time.monotonic() - render_started) * 1000))
            splice_started = time.monotonic()
            splice_res = smart_splice_cutaways(
                orig_mp4,
                splice_cutaways,
                enhanced_mp4,
                outro_seconds=outro_seconds,
                ffmpeg_bin=ffmpeg_bin,
                ffprobe_bin=ffprobe_bin,
                stream_info=orig_stream,
            )
            stage_timings_ms["splice_ms"] = max(0, int((time.monotonic() - splice_started) * 1000))
            export_receipt = {
                "status": "enhanced" if splice_res.applied else "preserved",
                "applied": splice_res.applied,
                "outcome": "applied" if splice_res.applied else "fallback",
                "reason": splice_res.reason,
                "splice_mode": splice_res.splice_mode,
                "render_mode": effective_render_mode,
                **({"overlay_box": overlay_box_dict} if all_overlay and overlay_box_dict else {}),
                **({"detail_reason": splice_res.detail_reason} if splice_res.detail_reason else {}),
                "interval_count": len(prepared.intervals),
                "width": splice_res.width or width,
                "height": splice_res.height or height,
                "duration": splice_res.duration or orig_stream.duration,
                "frames": splice_res.frames,
                "audio": splice_res.has_audio,
            }
            if not splice_res.applied or not enhanced_mp4.is_file():
                with suppress(OSError):
                    enhanced_mp4.unlink(missing_ok=True)
                _finish(
                    "fallback",
                    splice_res.reason or "smart_splice_failed",
                    detail_reason=splice_res.detail_reason or None,
                )
                return

            enhanced_w = int(splice_res.width or width)
            enhanced_h = int(splice_res.height or height)
            enhanced_duration = float(splice_res.duration or orig_stream.duration)
            # `orig_mp4` already includes the brand outro (preserved untouched by smart_splice).
            outro_applied = bool(want_outro)
            if outro_applied:
                export_receipt["outro_applied"] = True
                if outro_seconds > 0:
                    export_receipt["outro_seconds"] = outro_seconds
        else:
            live_plate = _render_clean_layered_plate(
                project_id,
                video,
                draft,
                scratch_dir / "live_plate.mp4",
                width=width,
                height=height,
                fps=AUTOMOTION_BETA_FPS,
                total_frames=total_frames,
            )

            automotion_intervals = [
                {
                    "start_frame": int(iv.start_frame),
                    "end_frame": int(iv.end_frame),
                    "caption_safe_rect": caption_safe_rect,
                }
                for iv in prepared.intervals
            ]
            features = dict((data.get("generation") or {}).get("features") or {})
            features["pkg_templates_v1"] = True
            overlay_job = packaging_html.prepare_overlay(
                project_id,
                template_id,
                overlay_packaging,
                total_duration,
                features=features,
                safe_area=safe_area,
                scenes=draft.scenes,
                strip_caption_punctuation=draft.strip_caption_punctuation,
                subtitle_mode=draft.subtitle_mode,
                caption_appearance=draft.caption_appearance,
                canvas_size=(width, height),
                automotion_intervals=automotion_intervals,
            )
            if overlay_job.path is None or not Path(overlay_job.path).is_file():
                export_receipt = {
                    "status": "overlay_failed",
                    "applied": False,
                    "downgrade_reason": overlay_job.downgrade_reason,
                    "failure_reason": overlay_job.failure_reason,
                }
                if overlay_job.error_detail:
                    export_receipt["error_detail"] = overlay_job.error_detail
                _finish("fallback", "overlay_capture_failed")
                return

            substituted_plate = scratch_dir / "substituted_plate.mp4"

            from backend.services.studio import audio as studio_audio

            has_audio = bool(draft.original_audio and studio_audio.has_audio(video))
            caption_meta: dict[str, Any] = {}

            def caption_pass(plate_in: Path, out_mp4: Path) -> None:
                # If the layered cutaway hook fell back to live_plate, short-circuit immediately
                # so we never waste work or mask the real layered-hook fallback reason.
                if Path(plate_in).resolve() == Path(live_plate).resolve():
                    return
                caption_meta.update(
                    _composite_single_caption_pass(
                        plate_in,
                        out_mp4,
                        overlay_path=Path(overlay_job.path),
                        expected_frames=total_frames,
                        has_audio=has_audio,
                        project_id=project_id,
                    )
                )

            stage_timings_ms["render_ms"] = max(0, int((time.monotonic() - render_started) * 1000))
            splice_started = time.monotonic()

            hook_result = _j.apply_layered_cutaway_hook(
                live_plate_path=live_plate,
                output_path=substituted_plate,
                final_output_path=enhanced_mp4,
                intervals=prepared.intervals,
                clock={
                    "fps_num": AUTOMOTION_BETA_FPS,
                    "fps_den": 1,
                    "frames": total_frames,
                    "width": width,
                    "height": height,
                },
                stage="layered",
                caption_owner="html_template",
                enabled=True,
                ffmpeg_bin=ffmpeg_bin,
                caption_pass_fn=caption_pass,
            )
            stage_timings_ms["splice_ms"] = max(0, int((time.monotonic() - splice_started) * 1000))
            hook_applied = str(getattr(hook_result, "outcome", "") or "") == "applied"
            hook_detail = str(getattr(hook_result, "detail_reason", "") or "")
            export_receipt = {
                "status": "enhanced" if hook_applied else "preserved",
                "applied": hook_applied,
                "outcome": str(getattr(hook_result, "outcome", "") or ""),
                "reason": str(getattr(hook_result, "reason", "") or ""),
                "splice_mode": "legacy_layered",
                **({"detail_reason": hook_detail} if hook_detail else {}),
                "interval_count": len(prepared.intervals),
                **caption_meta,
            }
            if not hook_applied or not enhanced_mp4.is_file():
                with suppress(OSError):
                    enhanced_mp4.unlink(missing_ok=True)
                _finish(
                    "fallback",
                    str(getattr(hook_result, "reason", "") or "hook_not_applied"),
                    detail_reason=hook_detail or None,
                )
                return

            enhanced_w = int(caption_meta.get("width") or width)
            enhanced_h = int(caption_meta.get("height") or height)
            enhanced_duration = float(caption_meta.get("duration") or total_duration)
            outro_applied = False
            if want_outro:
                from backend.services import output_branding

                outro_source = enhanced_mp4.with_name(f"{enhanced_job_id}.body.mp4")
                outro_report: dict[str, Any] = {}
                try:
                    enhanced_mp4.replace(outro_source)
                    outro_applied = bool(
                        output_branding.append_outro(
                            outro_source,
                            enhanced_mp4,
                            width=enhanced_w,
                            height=enhanced_h,
                            enabled=True,
                            report=outro_report,
                        )
                    )
                except (
                    project_cancellation.JobStopped,
                    project_cancellation.ProjectDeleted,
                    project_cancellation.ServiceRestarted,
                ):
                    raise
                except Exception as outro_err:  # noqa: BLE001 - never lose a valid enhanced MP4 to outro failure
                    logger.warning("AutoMotion Beta brand outro skipped: %s", type(outro_err).__name__)
                    if not enhanced_mp4.is_file() and outro_source.is_file():
                        outro_source.replace(enhanced_mp4)
                    outro_applied = False
                finally:
                    with suppress(OSError):
                        outro_source.unlink(missing_ok=True)
                if outro_applied:
                    outro_sec = float(outro_report.get("outro_seconds") or 0.0)
                    if outro_sec > 0:
                        enhanced_duration = round(enhanced_duration + outro_sec, 3)
                    export_receipt["outro_applied"] = True
                    if outro_sec > 0:
                        export_receipt["outro_seconds"] = outro_sec

        enhanced_title = draft.title or orig_res.get("title") or ""
        enhanced_job_record = {
            "title": enhanced_title,
            "revision": draft.revision,
            "job_id": enhanced_job_id,
            "draft_id": draft.id,
            "status": "completed",
            "automotion_beta": True,
            "parent_variant_id": variant_id,
            "source_job_id": variant.get("render_job_id"),
            "snapshot": draft.model_dump(),
            "result": {
                "title": enhanced_title,
                "duration": enhanced_duration,
                "width": enhanced_w,
                "height": enhanced_h,
                "outro_applied": outro_applied,
                "warnings": [],
                "template_render": {
                    "template": template_id,
                    "outcome": "completed",
                    "downgraded": False,
                },
            },
            "created_at": _j.store.now(),
            "finished_at": _j.store.now(),
        }
        _finish(
            "enhanced",
            "ok",
            active_version="enhanced",
            cutaway_count=len(prepared.intervals),
            enhanced_job_id=enhanced_job_id,
            enhanced_job_record=enhanced_job_record,
        )
    except (
        project_cancellation.JobStopped,
        project_cancellation.ProjectDeleted,
        project_cancellation.ServiceRestarted,
    ):
        if enhanced_mp4 is not None:
            with suppress(OSError):
                enhanced_mp4.unlink(missing_ok=True)
        _finish("fallback", "cancelled")
        raise
    except Exception as error:  # noqa: BLE001 - never leave running or corrupt original variant
        if enhanced_mp4 is not None:
            with suppress(OSError):
                enhanced_mp4.unlink(missing_ok=True)
        raw_msg = str(error).strip()
        err_detail = f"{type(error).__name__}: {raw_msg}"[:240] if raw_msg else type(error).__name__
        logger.warning("AutoMotion Beta failed on %s/%s: %s", project_id, variant_id, err_detail)
        caption_detail: str | None = None
        if raw_msg.startswith("caption_pass_frame_mismatch"):
            caption_detail = "frame_mismatch"
        elif raw_msg == "caption_pass_audio_missing":
            caption_detail = "audio_missing"
        elif raw_msg == "caption_pass_probe_failed":
            caption_detail = "probe_failed"
        export_receipt = {
            "status": "failed",
            "applied": False,
            "error": err_detail,
            **({"detail_reason": caption_detail} if caption_detail else {}),
        }
        _finish(
            "failed",
            studio_error_code(error) or "automotion_failed",
            detail_reason=caption_detail,
        )
    finally:
        _unregister_active_run(run_token)
        shutil.rmtree(scratch_dir, ignore_errors=True)


def _project_auto_motion_mode(
    project_id: str,
    data: dict[str, Any],
    mode_override: Any = None,
) -> str:
    """Resolve effective `auto_motion_mode` (`top1` | `all` | `off`) for a project."""
    if not _automotion_flag_enabled(data):
        return "off"

    from backend.services import automotion_settings

    if mode_override is not None and str(mode_override).strip() != "":
        return automotion_settings.effective_mode(mode_override)

    # Check per-project override saved in studio.json (generation / plan.preferences).
    for container in (
        data.get("generation") if isinstance(data.get("generation"), dict) else None,
        (data.get("plan") or {}).get("preferences") if isinstance(data.get("plan"), dict) else None,
        data.get("plan") if isinstance(data.get("plan"), dict) else None,
    ):
        if isinstance(container, dict) and container.get("auto_motion_mode") is not None:
            return automotion_settings.effective_mode(container.get("auto_motion_mode"))

    # Also check project processing_config.smart_import.auto_motion_mode in DB when available.
    try:
        from backend.core.database import SessionLocal
        from backend.models.project import Project

        db = SessionLocal()
        try:
            proj = db.query(Project).filter(Project.id == project_id).first()
            cfg = (proj.processing_config or {}) if proj is not None else {}
            smart = cfg.get("smart_import") if isinstance(cfg, dict) else None
            if isinstance(smart, dict) and smart.get("auto_motion_mode") is not None:
                return automotion_settings.effective_mode(smart.get("auto_motion_mode"))
        finally:
            db.close()
    except Exception:  # noqa: BLE001 - DB lookup is optional in unit/isolated tests
        pass

    return automotion_settings.effective_mode(None)


def _variant_has_usable_speech(
    project_id: str,
    draft_dict: dict[str, Any],
) -> tuple[bool, bool]:
    """Return `(has_subtitles, is_speaking_non_demo)` for progressive candidate ranking."""
    try:
        from backend.services.studio.models import sanitize_draft_dict

        draft = Draft.model_validate(sanitize_draft_dict(draft_dict))
    except Exception:  # noqa: BLE001
        return False, False
    if not draft.subtitles:
        return False, False
    cues = _extract_source_cues(project_id, draft)
    if not cues:
        return False, False

    has_demo_only = True
    any_states = False
    for scene in draft.scenes:
        states = scene.shot_states or []
        if states:
            any_states = True
            for st in states:
                role = str(st.get("narrative_role") or "") if isinstance(st, dict) else ""
                if role not in ("demo_slide", "screen_recording", "ppt", "slide", "screen"):
                    has_demo_only = False
                    break
        else:
            has_demo_only = False
    is_speaking_non_demo = not (any_states and has_demo_only)
    return True, is_speaking_non_demo


def _select_progressive_candidates(
    data: dict[str, Any],
    project_id: str,
    mode: str,
) -> list[dict[str, Any]]:
    """Select eligible completed variants for progressive auto-enhancement.

    - ``off`` -> []
    - ``top1`` -> [best_speaking_variant] ranked by (non_demo_speaking, score, display_order)
    - ``all`` -> all eligible variants in display order
    """
    if mode == "off" or not _automotion_flag_enabled(data):
        return []

    _j = jobs_facade()
    studio_out = _j.store.directory(project_id) / "output" / "studio"
    jobs_by_id = {
        j.get("job_id"): j
        for j in (data.get("jobs") or [])
        if isinstance(j, dict) and j.get("job_id")
    }
    drafts_by_id = {
        d.get("id"): d
        for d in (data.get("drafts") or [])
        if isinstance(d, dict) and d.get("id")
    }

    eligible: list[tuple[int, bool, float, dict[str, Any], dict[str, Any]]] = []
    for idx, variant in enumerate(data.get("output_variants") or []):
        if not isinstance(variant, dict):
            continue
        if variant.get("status") != "completed":
            continue
        render_job_id = str(variant.get("render_job_id") or "").strip()
        if not render_job_id:
            continue
        if not (studio_out / f"{render_job_id}.mp4").is_file():
            continue
        am = variant.get("automotion_beta")
        if isinstance(am, dict):
            if am.get("status") == "enhanced":
                continue
            if am.get("status") == "running" and not _is_zombie_running_state(am, _j.store.INSTANCE):
                continue
        orig_job = jobs_by_id.get(render_job_id) or {}
        if not automotion_template_compatibility(_raw_variant_template_id(variant, orig_job))[0]:
            continue
        draft_dict = orig_job.get("snapshot") or drafts_by_id.get(variant.get("draft_id"))
        if not isinstance(draft_dict, dict):
            continue
        has_subs, non_demo = _variant_has_usable_speech(project_id, draft_dict)
        if not has_subs:
            continue
        raw_score = variant.get("score")
        if raw_score is None:
            raw_score = draft_dict.get("score")
        try:
            score = float(raw_score) if raw_score is not None else 0.0
        except (TypeError, ValueError):
            score = 0.0
        eligible.append((idx, non_demo, score, variant, draft_dict))

    if not eligible:
        return []
    if mode == "top1":
        # Prefer non-demo speaking clips, then highest score, then earliest display order.
        ranked = sorted(eligible, key=lambda row: (not row[1], -row[2], row[0]))
        return [{"variant": ranked[0][3], "draft": ranked[0][4]}]
    # `all`: preserve display order.
    return [{"variant": row[3], "draft": row[4]} for row in eligible]


def _clear_automotion_auto_pending(
    project_id: str,
    *,
    remove_ids: tuple[str, ...] | list[str] = (),
) -> None:
    """Clear `automotion_auto_pending` and remove finished/failed IDs from `automotion_auto_pending_ids`."""
    _j = jobs_facade()
    drop = set(remove_ids)

    def _mutate(d):
        g = d.get("generation")
        if not isinstance(g, dict):
            return
        if g.get("automotion_auto_pending"):
            g["automotion_auto_pending"] = False
        if drop and isinstance(g.get("automotion_auto_pending_ids"), list):
            g["automotion_auto_pending_ids"] = [
                vid for vid in g["automotion_auto_pending_ids"] if vid not in drop
            ]

    try:
        _j.store.change(project_id, _mutate)
    except Exception:  # noqa: BLE001 - project may have been deleted
        pass


def _remove_automotion_auto_pending_id(project_id: str, variant_id: str) -> None:
    """Remove a single processed variant_id from `generation.automotion_auto_pending_ids`."""
    _j = jobs_facade()

    def _mutate(d):
        g = d.get("generation")
        if not isinstance(g, dict):
            return
        pending = g.get("automotion_auto_pending_ids")
        if isinstance(pending, list) and variant_id in pending:
            g["automotion_auto_pending_ids"] = [vid for vid in pending if vid != variant_id]

    try:
        _j.store.change(project_id, _mutate)
    except Exception:  # noqa: BLE001 - project may have been deleted
        pass


def schedule_progressive_automotion(
    project_id: str,
    *,
    mode_override: Any = None,
) -> bool:
    """Silently schedule background AutoMotion progressive enhancement after originals finish.

    Zero-cost silent preflight: if mode is ``off`` or runtime/LLM preflight fails,
    clears any ``automotion_auto_pending`` flag and returns ``False`` without writing
    any ``automotion_beta`` state or error to any variant.
    """
    _j = jobs_facade()
    try:
        data = _j.store.read(project_id)
    except Exception:  # noqa: BLE001
        _clear_automotion_auto_pending(project_id)
        return False

    def _bail() -> bool:
        gen_now = data.get("generation") if isinstance(data.get("generation"), dict) else None
        if isinstance(gen_now, dict) and gen_now.get("automotion_auto_pending"):
            _clear_automotion_auto_pending(project_id)
        return False

    if not _automotion_flag_enabled(data):
        return _bail()

    # Fast zero-DB, zero-subprocess check: must have source video and at least one real MP4 on disk.
    try:
        src = _j.source(project_id)
        if src is None or not Path(src).is_file():
            return _bail()
    except Exception:  # noqa: BLE001
        return _bail()

    studio_out = _j.store.directory(project_id) / "output" / "studio"
    has_rendered_mp4 = any(
        isinstance(v, dict)
        and v.get("status") == "completed"
        and str(v.get("render_job_id") or "").strip()
        and (studio_out / f"{str(v.get('render_job_id')).strip()}.mp4").is_file()
        for v in (data.get("output_variants") or [])
    )
    if not has_rendered_mp4:
        return _bail()

    mode = _project_auto_motion_mode(project_id, data, mode_override=mode_override)
    if mode == "off":
        return _bail()

    # Never duplicate dispatch for the same completed generation.
    gen = data.get("generation") if isinstance(data.get("generation"), dict) else None
    expected_created_at = gen.get("created_at") if isinstance(gen, dict) else None
    if isinstance(gen, dict) and mode == "top1" and gen.get("automotion_auto_dispatched"):
        return _bail()
    already_queued = set(gen.get("automotion_auto_queued_ids") or []) if isinstance(gen, dict) else set()

    # Zero-cost silent preflight BEFORE touching any variant state.
    if not _is_llm_ready() or not _is_packaging_runtime_ready():
        return _bail()

    candidates = _select_progressive_candidates(data, project_id, mode)
    if not candidates:
        return _bail()

    # If any selected candidate lacks shot_states and framing runtime is missing, skip silently.
    framing_ready = _is_framing_runtime_ready()
    ready_ids: list[str] = []
    for item in candidates:
        raw_tpl = _raw_variant_template_id(item["variant"], item.get("job"))
        if not automotion_template_compatibility(raw_tpl)[0]:
            continue
        scenes = item["draft"].get("scenes") or []
        needs_framing = any(not bool((s or {}).get("shot_states")) for s in scenes if isinstance(s, dict))
        if needs_framing and not framing_ready:
            continue
        vid = str(item["variant"].get("id") or "").strip()
        if vid and vid not in already_queued:
            ready_ids.append(vid)
    if not ready_ids:
        return _bail()

    # Atomically claim dispatch flag on the exact same generation (created_at guard).
    claimed = False

    def _claim(d):
        nonlocal claimed
        g = d.get("generation")
        if isinstance(g, dict):
            if g.get("created_at") != expected_created_at:
                return
            if mode == "top1" and g.get("automotion_auto_dispatched"):
                g["automotion_auto_pending"] = False
                return
            queued = list(g.get("automotion_auto_queued_ids") or [])
            new_ids = [vid for vid in ready_ids if vid not in queued]
            if not new_ids:
                g["automotion_auto_pending"] = False
                return
            queued.extend(new_ids)
            pending = list(g.get("automotion_auto_pending_ids") or [])
            for vid in new_ids:
                if vid not in pending:
                    pending.append(vid)
            g["automotion_auto_queued_ids"] = queued
            g["automotion_auto_pending_ids"] = pending
            g["automotion_auto_pending"] = False
            g["automotion_auto_dispatched"] = True
            g["automotion_auto_instance"] = _j.store.INSTANCE
            ready_ids[:] = new_ids
        else:
            if expected_created_at is not None:
                return
            d["generation"] = {
                "status": "completed",
                "automotion_auto_dispatched": True,
                "automotion_auto_pending": False,
                "automotion_auto_queued_ids": list(ready_ids),
                "automotion_auto_pending_ids": list(ready_ids),
                "automotion_auto_instance": _j.store.INSTANCE,
            }
        claimed = True

    _j.store.change(project_id, _claim)
    if not claimed:
        return False

    try:
        _j.automotion_auto_executor.submit(
            _j._run_progressive_automotion_batch,
            project_id,
            tuple(ready_ids),
            mode,
        )
        return True
    except Exception as exc:  # noqa: BLE001 - never fail delivered originals
        logger.debug("Progressive AutoMotion submit failed on %s (%s)", project_id, type(exc).__name__)
        _clear_automotion_auto_pending(project_id, remove_ids=tuple(ready_ids))
        return False


def _run_progressive_automotion_batch(
    project_id: str,
    variant_ids: tuple[str, ...] | list[str],
    mode: str,
) -> None:
    """Serially execute AutoMotion enhancement for queued variants (strict concurrency=1)."""
    _j = jobs_facade()
    try:
        with project_cancellation.bind(project_id):
            for variant_id in variant_ids:
                try:
                    # Check cancellation & project existence between every clip.
                    try:
                        project_cancellation.checkpoint(project_id)
                        if not (_j.store.directory(project_id) / "metadata" / "studio.json").is_file():
                            return
                    except (
                        project_cancellation.JobStopped,
                        project_cancellation.ProjectDeleted,
                        project_cancellation.ServiceRestarted,
                    ):
                        return
                    except Exception:  # noqa: BLE001
                        return

                    run_token = uuid.uuid4().hex
                    claimed_template = ""
                    claimed_aspect = "portrait"
                    should_run = False

                    def _claim_variant(data):
                        nonlocal claimed_template, claimed_aspect, should_run
                        if not _automotion_flag_enabled(data):
                            return
                        try:
                            variant, orig_job, draft_dict = _find_variant_and_draft(data, variant_id)
                        except Exception:  # noqa: BLE001
                            return
                        existing = variant.get("automotion_beta")
                        if isinstance(existing, dict):
                            if existing.get("status") == "enhanced":
                                return
                            if existing.get("status") == "running" and not _is_zombie_running_state(existing, _j.store.INSTANCE):
                                return
                        aspect = str(draft_dict.get("aspect") or variant.get("aspect") or "portrait")
                        if aspect not in ("portrait", "landscape"):
                            res = orig_job.get("result") or {}
                            aspect = "landscape" if int(res.get("width") or 0) > int(res.get("height") or 0) else "portrait"
                        claimed_aspect = aspect
                        claimed_template = _resolve_variant_template_id(variant, orig_job, aspect, for_mode2=True)
                        prev_enhanced = existing.get("enhanced_job_id") if isinstance(existing, dict) else None
                        variant["automotion_beta"] = {
                            "status": "running",
                            "stage": "analyzing",
                            "trigger": "auto",
                            "active_version": "original",
                            "enhanced_job_id": prev_enhanced,
                            "reason": "",
                            "cutaway_count": 0,
                            "elapsed_ms": 0,
                            "template_id": claimed_template,
                            "prepare_receipt": {},
                            "export_receipt": {},
                            "updated_at": _j.store.now(),
                            "instance": _j.store.INSTANCE,
                            "instance_id": _j.store.INSTANCE,
                            "_run_token": run_token,
                        }
                        should_run = True

                    try:
                        _j.store.change(project_id, _claim_variant)
                    except Exception:  # noqa: BLE001 - project may have been deleted
                        return
                    if not should_run:
                        continue
                    _register_active_run(run_token)

                    _emit_beta_event(
                        "automotion_beta_requested",
                        {
                            "source_surface": "output_variant_card",
                            "template_id": claimed_template,
                            "aspect": claimed_aspect,
                            "trigger": "auto",
                            "auto_motion_mode": mode,
                        },
                    )
                    try:
                        _j._run_automotion_beta_job(
                            project_id,
                            variant_id,
                            run_token,
                            trigger="auto",
                            auto_motion_mode=mode,
                        )
                    except (
                        project_cancellation.JobStopped,
                        project_cancellation.ProjectDeleted,
                        project_cancellation.ServiceRestarted,
                    ):
                        _settle_automotion_beta(
                            project_id,
                            variant_id,
                            run_token,
                            status="fallback",
                            active_version="original",
                            reason="cancelled",
                            cutaway_count=0,
                            elapsed_ms=0,
                            template_id=claimed_template,
                            prepare_receipt={},
                            export_receipt={},
                            trigger="auto",
                        )
                        return
                    except Exception as exc:  # noqa: BLE001 - isolate single-clip failure & avoid stuck running
                        logger.debug(
                            "Progressive AutoMotion skipped failed variant %s/%s (%s)",
                            project_id,
                            variant_id,
                            type(exc).__name__,
                        )
                        with suppress(Exception):
                            _settle_automotion_beta(
                                project_id,
                                variant_id,
                                run_token,
                                status="fallback",
                                active_version="original",
                                reason="automotion_failed",
                                cutaway_count=0,
                                elapsed_ms=0,
                                template_id=claimed_template,
                                prepare_receipt={},
                                export_receipt={},
                                trigger="auto",
                            )
                        continue
                finally:
                    _remove_automotion_auto_pending_id(project_id, variant_id)
    finally:
        # Run outside project_cancellation.bind(project_id) so a user stop never blocks pending cleanup.
        _clear_automotion_auto_pending(project_id, remove_ids=tuple(variant_ids))


def _project_has_active_automotion(data: dict[str, Any], instance_id: str) -> bool:
    """Return True if progressive or active AutoMotion Beta work is still pending/running."""
    gen = data.get("generation")
    if isinstance(gen, dict):
        gen_inst = gen.get("automotion_auto_instance")
        same_instance = not gen_inst or gen_inst == instance_id
        if same_instance and (
            bool(gen.get("automotion_auto_pending"))
            or bool(gen.get("automotion_auto_pending_ids"))
        ):
            return True
    for variant in data.get("output_variants") or []:
        if not isinstance(variant, dict):
            continue
        am = variant.get("automotion_beta")
        if (
            isinstance(am, dict)
            and am.get("status") == "running"
            and not _is_zombie_running_state(am, instance_id)
        ):
            return True
    return False


def wait_for_project_automotion(
    project_id: str,
    timeout_sec: float = 180.0,
    *,
    poll_interval: float = 0.25,
) -> bool:
    """Block until progressive/running AutoMotion tasks for `project_id` settle.

    Returns immediately (0ms) when no AutoMotion work is pending or running for
    the project. Used by one-shot CLI entrypoints (e.g. `cmd_produce`) so the
    Python interpreter does not begin shutting down while background
    `automotion_auto_executor` Playwright/asyncio tasks are still in flight.
    Returns True if all tasks settled (or project is absent), False on timeout.
    """
    _j = jobs_facade()
    deadline = time.monotonic() + max(0.0, float(timeout_sec))
    interval = max(0.02, float(poll_interval))
    while True:
        try:
            data = _j.store.read(project_id)
        except FileNotFoundError:
            return True
        except Exception:  # noqa: BLE001 - retry transient read errors until deadline
            remaining = deadline - time.monotonic()
            if remaining <= 0.0:
                return False
            time.sleep(min(interval, remaining))
            continue
        if not isinstance(data, dict) or not _project_has_active_automotion(data, _j.store.INSTANCE):
            return True
        remaining = deadline - time.monotonic()
        if remaining <= 0.0:
            return False
        time.sleep(min(interval, remaining))
