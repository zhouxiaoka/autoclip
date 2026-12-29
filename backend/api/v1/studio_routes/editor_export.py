"""Studio draft editing, subtitles, framing, silence trimming, and video/NLE export routes."""

import hashlib
import json
import logging
import re
import subprocess
import uuid
from typing import Annotated, Any, Literal
from urllib.parse import quote

from fastapi import APIRouter, Body, Depends, HTTPException, Query
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel, ConfigDict, ValidationError
from sqlalchemy.orm import Session

from backend.core.database import get_db
from backend.core.failure_attribution import ModelResponseInvalid
from backend.core.failure_codes import UserFacingError, sentence
from backend.core.quota_precheck import QuotaExhausted
from backend.models.clip import Clip
from backend.services.studio import quote_remix
from backend.services.studio.models import (
    ApplyCaptionStyleRequest,
    CreateDraft,
    Draft,
    DuplicateDraft,
    ExportDraftRequest,
    Preferences,
    RewriteRequest,
    Scene,
    sanitize_draft_dict,
)
from backend.services.studio.render_parts.preflight_and_probe import check_remix_duration

logger = logging.getLogger(__name__)
router = APIRouter()


def _validate_editor_draft_payload(raw_body: dict[str, Any], *, stored_draft: dict[str, Any] | None = None) -> Draft:
    """Validate an incoming editor Draft payload while tolerating benign persisted extras & offline remote slugs."""
    if not isinstance(raw_body, dict):
        raise HTTPException(422, "草稿数据格式无效")
    # Preserve omitted or empty title so intentional invalid-title requests still return 422.
    missing_title = "title" not in raw_body
    explicit_empty_title = not missing_title and (
        not isinstance(raw_body.get("title"), str) or not str(raw_body.get("title") or "").strip()
    )
    cleaned = sanitize_draft_dict(raw_body)
    if missing_title:
        cleaned.pop("title", None)
    elif explicit_empty_title:
        cleaned["title"] = ""
    try:
        return Draft.model_validate(cleaned)
    except ValidationError as exc:
        # Offline resilience: allow saving an already-persisted remote template slug when catalog cache is cold.
        errs = exc.errors()
        stored_tpl = stored_draft.get("html_template") if isinstance(stored_draft, dict) else None
        req_tpl = cleaned.get("html_template")
        if (
            len(errs) == 1
            and errs[0].get("loc") == ("html_template",)
            and isinstance(req_tpl, str)
            and req_tpl == stored_tpl
        ):
            from backend.services.studio.templates.spec import is_valid_template_slug

            if is_valid_template_slug(req_tpl):
                try:
                    fallback = Draft.model_validate({**cleaned, "html_template": None})
                    return fallback.model_copy(update={"html_template": req_tpl})
                except ValidationError as fb_exc:
                    raise HTTPException(422, fb_exc.errors()) from None
                except UserFacingError as fb_err:
                    raise HTTPException(422, str(fb_err)) from None
        summary = [(e.get("loc"), e.get("type")) for e in errs[:5]]
        logger.warning("Studio editor draft validation failed (422): %s", summary)
        raise HTTPException(422, errs) from None
    except UserFacingError as error:
        raise HTTPException(422, str(error)) from None


def _studio():
    from backend.api.v1 import studio

    return studio


@router.post("/{project_id}/drafts")
def create_draft(project_id: str, body: CreateDraft, db: Session = Depends(get_db)):
    s = _studio()
    s.project_or_404(project_id, db)
    clips = db.query(Clip).filter(Clip.project_id == project_id, Clip.id.in_(body.clip_ids)).all()
    by_id = {str(c.id): c for c in clips}
    if any(cid not in by_id for cid in body.clip_ids):
        raise HTTPException(404, "所选片段不属于当前项目")
    scenes = [
        Scene(id=uuid.uuid4().hex, label=by_id[cid].title, start=by_id[cid].start_time, end=by_id[cid].end_time)
        for cid in body.clip_ids
    ]
    project = s.project_or_404(project_id, db)
    prefs = (project.processing_config or {}).get("creative", {})
    aspect = prefs.get("aspect") or "original"
    draft = Draft(
        id=uuid.uuid4().hex,
        title=body.title,
        scenes=scenes,
        origin="legacy",
        language=prefs.get("language", "source"),
        aspect=aspect,
        layout="blur" if aspect == "portrait" else "fit",
    )
    s.call(s.validate_draft, project_id, draft)
    s.store.directory(project_id).mkdir(parents=True, exist_ok=True)
    source_key = hashlib.sha256(json.dumps(body.clip_ids).encode()).hexdigest()
    return s.call(s.store.open_legacy_editor, project_id, draft, source_key, reuse_existing=body.reuse_existing)


@router.post("/{project_id}/events/{event_id}/draft")
def event_draft(project_id: str, event_id: str, db: Session = Depends(get_db)):
    s = _studio()
    project = s.project_or_404(project_id, db)
    prefs = Preferences.model_validate((project.processing_config or {}).get("creative", {}))
    event = next((e for e in s.store.read(project_id)["events"] if e["id"] == event_id), None)
    if not event:
        raise HTTPException(404, "片段不存在")
    draft = Draft(
        id=uuid.uuid4().hex,
        title=event["label"],
        scenes=[Scene.model_validate(event)],
        aspect=prefs.aspect,
        layout="crop" if prefs.aspect == "portrait" else "fit",
        language=prefs.language,
        subtitles=False,
        origin="visual-highlight",
    )
    s.call(s.validate_draft, project_id, draft)
    return s.call(s.store.save_draft, project_id, draft, create=True)


@router.put("/{project_id}/drafts/{draft_id}")
def save(project_id: str, draft_id: str, raw_body: dict[str, Any] = Body(...), db: Session = Depends(get_db)):
    s = _studio()
    s.project_or_404(project_id, db)
    stored = next((d for d in s.store.read(project_id).get("drafts", []) if d.get("id") == draft_id), None)
    body = _validate_editor_draft_payload(raw_body, stored_draft=stored)
    if draft_id != body.id:
        raise HTTPException(422, "草稿 ID 不匹配")
    s.call(s.validate_draft, project_id, body)
    return s.call(s.store.save_draft, project_id, body)


@router.post("/{project_id}/apply-caption-style")
def apply_caption_style(project_id: str, body: ApplyCaptionStyleRequest, db: Session = Depends(get_db)):
    """Apply caption appearance and/or subtitle settings across other drafts in the project."""
    s = _studio()
    s.project_or_404(project_id, db)
    return s.call(
        s.store.apply_caption_style_to_project,
        project_id,
        source_draft_id=body.source_draft_id,
        caption_appearance=body.caption_appearance,
        subtitle_mode=body.subtitle_mode,
        subtitles=body.subtitles,
        strip_caption_punctuation=body.strip_caption_punctuation,
        draft_ids=body.draft_ids,
    )


@router.post("/{project_id}/drafts/{draft_id}/duplicate")
def duplicate(project_id: str, draft_id: str, body: DuplicateDraft, db: Session = Depends(get_db)):
    s = _studio()
    project = s.project_or_404(project_id, db)
    if draft_id != body.draft.id:
        raise HTTPException(422, "来源草稿 ID 不匹配")
    s.call(s.validate_draft, project_id, body.draft)
    result = s.call(s.store.duplicate_draft, project_id, body)
    project.processing_config = {
        **(project.processing_config or {}),
        "studio_draft_count": len(s.store.read(project_id)["drafts"]),
    }
    db.commit()
    return result


@router.post("/{project_id}/drafts/{draft_id}/quote-remix/suggest")
def suggest_quote_remix(
    project_id: str, draft_id: str, body: quote_remix.QuoteRemixRequest, db: Annotated[Session, Depends(get_db)]
) -> quote_remix.QuoteRemixSuggestion:
    s = _studio()
    s.project_or_404(project_id, db)
    if not any(d["id"] == draft_id for d in s.store.read(project_id)["drafts"]):
        raise HTTPException(404, "草稿不存在")
    try:
        return quote_remix.suggest(body)
    except QuotaExhausted:
        raise HTTPException(422, {"code": "insufficient_quota", "message": sentence("insufficient_quota")}) from None
    except Exception as error:  # noqa: BLE001 - never echo raw provider errors or transcript text
        s.capture_studio_exception(error, "quote_remix")
        raise HTTPException(502, "原话选句失败，请检查模型设置后重试；原稿未改动") from None


@router.post("/{project_id}/rewrite")
def rewrite(project_id: str, body: RewriteRequest, db: Session = Depends(get_db)):
    s = _studio()
    s.project_or_404(project_id, db)
    if not any(d["id"] == body.draft.id for d in s.store.read(project_id)["drafts"]):
        raise HTTPException(404, "草稿不存在")
    try:
        result = s.intelligence.text_json(
            '你是剪辑文案编辑。按用户要求优化 title 和 hook，保持事实；依据仅限原文与镜头证据。不能声称已修改镜头、声音或视频，也不能承诺投放效果。返回 {"title":"...","hook":"..."}。',
            {
                "instruction": body.instruction,
                "language": body.draft.language,
                "title": body.draft.title,
                "hook": body.draft.hook,
                "scenes": [sc.model_dump() for sc in body.draft.scenes],
            },
        )
        # (11:09): the model's own reply failed our checks -> MODEL / invalid_response, no raw text.
        # only the reply's own shape is judged (not a dict, a missing key, a field the schema
        # rejects); a TypeError from our own code is not caught here and stays local/unexpected.
        if not isinstance(result, dict):
            raise ModelResponseInvalid("模型返回的改写文案格式无效，请重试")
        try:
            candidate = s.Draft.model_validate(
                {**body.draft.model_dump(), "title": result["title"], "hook": result["hook"]}
            )
        except (KeyError, ValueError):  # pydantic's ValidationError is a ValueError
            raise ModelResponseInvalid("模型返回的改写文案格式无效，请重试") from None
    except Exception as error:  # noqa: BLE001 - report provider/format errors as HTTP 502
        s.capture_studio_exception(error, "rewrite")
        raise HTTPException(502, "生成文案失败，请检查模型设置后重试；原稿未改动") from None
    return candidate


@router.post("/{project_id}/hook-variants")
def hook_variants(project_id: str, body: Draft, db: Session = Depends(get_db)):
    """Generate 3 orthogonal opening hook headlines + grounded highlight lead-in candidates. Pure analysis."""
    s = _studio()
    s._require_feature("studio_hook_studio_v1", "开场实验室暂未开启")
    from backend.pipeline.quality import to_seconds
    from backend.services.publish_export import _load_srt_entries
    from backend.services.studio import hooks

    s.project_or_404(project_id, db)
    state = s.store.read(project_id)
    if not any(d["id"] == body.id for d in state.get("drafts", [])):
        raise HTTPException(404, "草稿不存在")

    cues: list[tuple[float, float, str]] = []
    if body.packaging and body.packaging.cues:
        for c in body.packaging.cues:
            txt = (c.text or "").strip()
            if txt and c.end > c.start:
                cues.append((float(c.start), float(c.end), txt))
    else:
        try:
            for entry in _load_srt_entries(project_id):
                start = to_seconds(entry.get("start_time"))
                end = to_seconds(entry.get("end_time"))
                txt = (entry.get("text") or "").strip()
                if txt and end > start:
                    cues.append((start, end, txt))
        except Exception:  # noqa: BLE001 - cues optional when no SRT exists
            cues = []

    variant_match = next(
        (v for v in state.get("output_variants", []) if v.get("draft_id") == body.id),
        None,
    )
    strategy_id = (variant_match or {}).get("strategy_id")
    try:
        return hooks.generate_hook_package(body, cues, strategy_id=strategy_id)
    except QuotaExhausted:
        raise HTTPException(422, {"code": "insufficient_quota", "message": sentence("insufficient_quota")}) from None
    except Exception as error:  # noqa: BLE001 - report provider errors as HTTP 502
        s.capture_studio_exception(error, "hook_variants")
        raise HTTPException(502, "生成开场方案失败，请检查模型设置后重试") from None


@router.get("/{project_id}/subtitles")
def subtitles(
    project_id: str,
    db: Session = Depends(get_db),
    draft_id: str | None = None,
    width: int = Query(1080, ge=1, le=32768),
    height: int = Query(1920, ge=1, le=32768),
    style: Literal["clean", "box", "bold", "accent"] = "clean",
    line_limit: int | None = Query(None, ge=1, le=24),
):
    """Preview readable pages on the source clock, including saved translated captions."""
    from backend.pipeline.quality import to_seconds
    from backend.services.publish_export import _load_srt_entries, subtitle_line_limit
    from backend.services.studio.caption_layout import (
        source_caption_pages,
        source_captions_with_edits,
    )
    from backend.services.studio.models import PackagingCue

    s = _studio()
    s.project_or_404(project_id, db)
    package = None
    draft_subtitle_mode = "single"
    if draft_id:
        draft = next((d for d in s.store.read(project_id)["drafts"] if d["id"] == draft_id), None)
        package = (draft or {}).get("packaging")
        draft_subtitle_mode = (draft or {}).get("subtitle_mode") or "single"
    stored_limit = (package or {}).get("source_cue_line_limit")
    limit = stored_limit or line_limit or subtitle_line_limit(width, height, style)
    source_entries = _load_srt_entries(project_id) if not (package and package.get("cues") and not stored_limit) else []
    secondary_spans: list[tuple[float, float, str]] = []
    if package and package.get("cues") and not stored_limit:
        rows = [(c["start"], c["end"], c["text"]) for c in package["cues"]]
        for c in package["cues"]:
            sec = str(c.get("source_text") or (c.get("original") if draft_subtitle_mode == "bilingual" else "") or "").strip()
            if sec:
                secondary_spans.append((float(c["start"]), float(c["end"]), sec))
    else:
        rows = []
        for e in source_entries:
            st, en = to_seconds(e["start_time"]), to_seconds(e["end_time"])
            rows.append((st, en, e.get("text") or ""))
            sec = str(e.get("source_text") or "").strip()
            if sec:
                secondary_spans.append((st, en, sec))

    def _secondary_for_span(start: float, end: float) -> str:
        for orig_s, orig_e, sec in secondary_spans:
            if orig_s - 1e-6 <= start and end <= orig_e + 1e-6:
                return sec
        return ""

    pages = (
        (
            (
                cue.start,
                cue.end,
                cue.text,
                cue.source_page_id,
                cue.source_text or (cue.original if draft_subtitle_mode == "bilingual" else ""),
            )
            for cue in source_captions_with_edits(
                rows,
                stored_limit,
                [PackagingCue.model_validate(c) for c in package["cues"]],
            )
        )
        if stored_limit and package
        else (
            (start, end, text, page_id, _secondary_for_span(start, end))
            for start, end, text, page_id in source_caption_pages(rows, limit)
        )
    )
    return {
        "cues": [
            {
                "start": start,
                "end": end,
                "text": text,
                **({"source_page_id": page_id} if page_id else {}),
                **({"source_text": sec} if sec else {}),
            }
            for start, end, text, page_id, sec in pages
        ],
        "line_limit": limit,
    }


@router.get("/framing/status")
def framing_status():
    from backend.services.studio import framing

    return framing.get_status()


@router.post("/framing/install")
def framing_install():
    from backend.services.studio import framing

    return {**framing.start_install(manual=True), **framing.get_status()}


@router.get("/packaging/status")
def packaging_status():
    from backend.services import packaging_runtime

    return packaging_runtime.public_status()


@router.post("/packaging/install")
def packaging_install():
    from backend.services import packaging_runtime

    res = packaging_runtime.start_install()
    snapshot = packaging_runtime.public_status()
    return {
        **snapshot,
        "started": bool(res.get("started", False)),
        **({"message": res["message"]} if res.get("message") and not snapshot.get("message") else {}),
    }


@router.post("/{project_id}/auto-frame")
def auto_frame(project_id: str, raw_body: dict[str, Any] = Body(...), db: Session = Depends(get_db)):
    """Centre each scene's crop window on the speaker. Pure analysis: nothing is saved."""
    from backend.services.publish_export import _probe
    from backend.services.studio import framing

    s = _studio()
    s.project_or_404(project_id, db)
    stored = next((d for d in s.store.read(project_id).get("drafts", []) if d.get("id") == raw_body.get("id")), None)
    body = _validate_editor_draft_payload(raw_body, stored_draft=stored)
    if not framing.is_installed():
        raise HTTPException(409, framing.unavailable_reason())
    video = s.call(s.jobs.source, project_id)
    info = _probe(video)
    if not info.get("width") or not info.get("height"):
        raise HTTPException(422, "无法读取原视频尺寸")
    try:
        return framing.auto_frame(video, body, int(info["width"]), int(info["height"]))
    except subprocess.TimeoutExpired as error:
        s.capture_studio_exception(error, "auto_frame")
        raise HTTPException(504, "自动取景超时，可手动调整取景位置或缩短片段后再试") from None
    except Exception as error:  # noqa: BLE001 - report framing failures as HTTP 502
        s.capture_studio_exception(error, "auto_frame")
        raise HTTPException(502, "自动取景失败，可手动调整取景位置") from None


@router.post("/{project_id}/trim-silences")
def trim_silences(
    project_id: str,
    raw_body: dict[str, Any] = Body(...),
    min_silence_sec: float = Query(0.70, ge=0.3, le=3.0),
    keep_pad_sec: float = Query(0.14, ge=0.04, le=0.5),
    db: Session = Depends(get_db),
):
    """Detect and trim long silent pauses in the draft's scenes. Pure analysis: nothing is saved."""
    from backend.pipeline.quality import to_seconds
    from backend.services.publish_export import _load_srt_entries
    from backend.services.studio import silence_trim

    s = _studio()
    s.project_or_404(project_id, db)
    stored = next((d for d in s.store.read(project_id).get("drafts", []) if d.get("id") == raw_body.get("id")), None)
    body = _validate_editor_draft_payload(raw_body, stored_draft=stored)
    video = s.call(s.jobs.source, project_id)
    extra_cues: list[tuple[float, float]] = []
    if not (body.packaging and body.packaging.cues):
        try:
            for entry in _load_srt_entries(project_id):
                start = to_seconds(entry.get("start_time"))
                end = to_seconds(entry.get("end_time"))
                if end > start:
                    extra_cues.append((start, end))
        except Exception:  # noqa: BLE001 - speech guard is optional when no SRT exists
            extra_cues = []
    try:
        return silence_trim.trim_draft_silences(
            video,
            body,
            extra_cues=extra_cues,
            min_silence_sec=min_silence_sec,
            keep_pad_sec=keep_pad_sec,
        )
    except Exception as error:  # noqa: BLE001 - report audio analysis failures as HTTP 502
        s.capture_studio_exception(error, "trim_silences")
        raise HTTPException(502, "去停顿分析失败，请稍后重试") from None


def _variant_template_supports_aspect(template_kwargs: dict, aspect: str) -> bool:
    """Reject portrait-only HTML templates when the editor explicitly switched the draft to landscape."""
    template = template_kwargs.get("html_template")
    if not template or aspect == "original":
        return True
    from backend.services.studio.templates import registry as template_registry

    if not template_registry.is_html_template(template):
        return True
    try:
        aspects = set(template_registry.get(template).canvas.aspects or ())
    except Exception:  # noqa: BLE001 - fall back to allowing export if template metadata fails
        return True
    return not aspects or aspect in aspects


@router.post("/{project_id}/cancel")
def cancel_studio_project(project_id: str, db: Session = Depends(get_db)):
    """Stop active analysis/generation/render work for a project without deleting finished exports (#838)."""
    s = _studio()
    s.project_or_404(project_id, db)
    return s.call(s.jobs.cancel_project, project_id)


@router.post("/{project_id}/drafts/{draft_id}/export")
def export(project_id: str, draft_id: str, body: ExportDraftRequest | None = None, db: Session = Depends(get_db)):
    s = _studio()
    s.project_or_404(project_id, db)
    state = s.store.read(project_id)
    raw = next((d for d in state["drafts"] if d["id"] == draft_id), None)
    if not raw:
        raise HTTPException(404, "草稿不存在")
    if body and body.revision != raw["revision"]:
        raise HTTPException(409, "草稿已在另一窗口更新，请重新加载后再导出")
    draft = _validate_stored_draft(raw)
    s.call(s.validate_draft, project_id, draft)
    if body and body.clean_source:
        clean_draft = draft.model_copy(
            update={
                "aspect": "original",
                "layout": "fit",
                "title_style": "plain",
                "title_template_version": 1,
                "title_motion": False,
                "hook": "",
                "subtitles": False,
                "html_template": None,
                "creator_pack": None,
                "packaging": None,
                "caption_mask": None,
                "audio_tracks": None,
                "caption_appearance": None,
            }
        )
        return s.call(s.jobs.export, project_id, clean_draft, brand_outro=False, clean_source=True)
    variant = s.jobs.export_variant(
        state.get("output_variants", []),
        draft_id,
        variant_id=body.variant_id if body else None,
        revision=draft.revision,
        aspect=draft.aspect,
    )
    if variant:
        template_kwargs = s.jobs.template_export_kwargs(variant)
        if draft.html_template is not None:
            if draft.html_template == "classic":
                template_kwargs = {}
            elif template_kwargs.get("html_template") != draft.html_template:
                from backend.services.studio.overlay_fill import SAFE_AREAS

                strategy = variant.get("strategy_id")
                template_kwargs = {
                    "html_template": draft.html_template,
                    "safe_area": strategy if strategy in SAFE_AREAS else "xiaohongshu",
                }
        if not _variant_template_supports_aspect(template_kwargs, draft.aspect):
            template_kwargs = {
                "html_fallback": "aspect_mismatch",
                "requested_template": template_kwargs["html_template"],
            }
        return s.call(
            s.jobs.export,
            project_id,
            draft,
            brand_outro=bool(variant.get("branding", {}).get("outro_enabled", True)),
            **template_kwargs,
        )
    if draft.html_template and not any(item.get("draft_id") == draft_id for item in state.get("output_variants", [])):
        if _variant_template_supports_aspect({"html_template": draft.html_template}, draft.aspect):
            return s.call(s.jobs.export, project_id, draft, html_template=draft.html_template)
        from backend.services.studio.templates import registry as template_registry

        if template_registry.is_html_template(draft.html_template):
            return s.call(
                s.jobs.export,
                project_id,
                draft,
                html_fallback="aspect_mismatch",
                requested_template=draft.html_template,
            )
    return s.call(s.jobs.export, project_id, draft)


class ExportNleRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    format: Literal["premiere_xml", "fcpxml", "edl", "jianying", "capcut"]
    delivery: Literal["zip", "local_draft"] = "zip"
    revision: int | None = None


@router.get("/nle/destinations")
def nle_destinations():
    """Detect local desktop NLE draft folders (JianyingPro / CapCut)."""
    s = _studio()
    s._require_feature("studio_nle_export_v1", "剪辑工程导出暂未开启")
    from backend.core.path_utils import is_desktop_mode
    from backend.services.studio import nle_export

    desktop = is_desktop_mode()
    if not desktop:
        return {
            "desktop": False,
            "jianying": {"detected": False, "path": ""},
            "capcut": {"detected": False, "path": ""},
        }
    dirs = nle_export.detect_local_nle_draft_dirs()
    return {
        "desktop": True,
        "jianying": dirs.get("jianying", {"detected": False, "path": ""}),
        "capcut": dirs.get("capcut", {"detected": False, "path": ""}),
    }


@router.post("/{project_id}/drafts/{draft_id}/export-nle")
def export_nle(project_id: str, draft_id: str, body: ExportNleRequest, db: Session = Depends(get_db)):
    """Export a Studio draft as a native NLE project (Premiere/Resolve/FCP/EDL/Jianying/CapCut)."""
    s = _studio()
    s._require_feature("studio_nle_export_v1", "剪辑工程导出暂未开启")
    from backend.core.path_utils import is_desktop_mode
    from backend.pipeline.quality import to_seconds
    from backend.services.publish_export import _load_srt_entries, _probe
    from backend.services.studio import nle_export

    s.project_or_404(project_id, db)
    state = s.store.read(project_id)
    raw = next((d for d in state["drafts"] if d["id"] == draft_id), None)
    if not raw:
        raise HTTPException(404, "草稿不存在")
    if body.revision is not None and body.revision != raw["revision"]:
        raise HTTPException(409, "草稿已在另一窗口更新，请重新加载后再导出")

    draft = _validate_stored_draft(raw)
    s.call(s.validate_draft, project_id, draft)
    video = s.call(s.jobs.source, project_id)
    probe_info = _probe(video)

    fallback_cues: list[tuple[float, float, str]] = []
    if not draft.packaging or not draft.packaging.cues or draft.packaging.source_cue_line_limit:
        try:
            bilingual_fallback = draft.subtitle_mode == "bilingual" and not (
                draft.packaging and draft.packaging.source_cue_line_limit
            )
            for entry in _load_srt_entries(project_id):
                start = to_seconds(entry.get("start_time"))
                end = to_seconds(entry.get("end_time"))
                text = (entry.get("text") or "").strip()
                if bilingual_fallback:
                    sec = str(entry.get("source_text") or entry.get("original") or "").strip()
                    if sec and sec != text:
                        text = f"{text}\n{sec}"
                if end > start and text:
                    fallback_cues.append((start, end, text))
        except Exception:  # noqa: BLE001 - subtitles are optional for NLE export
            fallback_cues = []

    ir = s.call(nle_export.build_nle_ir, project_id, draft, video, probe_info, fallback_cues)

    if body.delivery == "local_draft":
        if not is_desktop_mode():
            raise HTTPException(400, "本地草稿直写仅支持桌面版，请改用 ZIP 下载")
        if body.format not in ("jianying", "capcut"):
            raise HTTPException(422, "仅剪映或 CapCut 草稿支持直接写入本地目录")
        dest = s.call(nle_export.write_local_jianying_draft, ir, body.format)
        return {
            "delivery": "local_draft",
            "format": body.format,
            "written_path": str(dest),
            "draft_name": dest.name,
            "scene_count": len(ir.scenes),
            "cue_count": len(ir.cues),
        }

    filename, payload = s.call(nle_export.package_nle_archive, ir, body.format)
    artifact_id = f"nle-{uuid.uuid4().hex[:16]}"
    nle_dir = s.store.directory(project_id) / "output" / "studio" / "nle"
    nle_dir.mkdir(parents=True, exist_ok=True)
    zip_path = nle_dir / f"{artifact_id}.zip"
    meta_path = nle_dir / f"{artifact_id}.json"
    zip_path.write_bytes(payload)
    meta_path.write_text(json.dumps({"filename": filename}, ensure_ascii=False), encoding="utf-8")
    return {
        "delivery": "zip",
        "format": body.format,
        "artifact_id": artifact_id,
        "filename": filename,
        "size_bytes": len(payload),
        "scene_count": len(ir.scenes),
        "cue_count": len(ir.cues),
    }


@router.get("/{project_id}/nle/{artifact_id}")
def download_nle_archive(project_id: str, artifact_id: str, db: Session = Depends(get_db)):
    """Download a previously packaged NLE project archive."""
    s = _studio()
    s._require_feature("studio_nle_export_v1", "剪辑工程导出暂未开启")
    from backend.services.studio import nle_export

    s.project_or_404(project_id, db)
    safe_id = s.call(nle_export.validate_artifact_id, artifact_id)
    nle_dir = (s.store.directory(project_id) / "output" / "studio" / "nle").resolve()
    zip_path = (nle_dir / f"{safe_id}.zip").resolve()
    if zip_path.parent != nle_dir or not zip_path.is_file():
        raise HTTPException(404, "工程文件不存在或已过期")
    filename = f"{safe_id}.zip"
    meta_path = nle_dir / f"{safe_id}.json"
    if meta_path.is_file():
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
            if isinstance(meta.get("filename"), str) and meta["filename"].strip():
                filename = meta["filename"].strip()
        except Exception:  # noqa: BLE001 - fall back to artifact_id filename
            pass
    return FileResponse(
        zip_path,
        media_type="application/zip",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename)}"},
    )


_INVALID_FILENAME_RE = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_WHITESPACE_RE = re.compile(r"\s+")
_ASCII_SAFE_RE = re.compile(r"[^A-Za-z0-9._-]+")


def _export_download_headers(title: str | None, job_id: str, *, clean_source: bool = False) -> dict[str, str]:
    """Build RFC 5987 Content-Disposition header with sanitized clip title + short job ID (GitHub D#1004)."""
    short_id = re.sub(r"[^A-Za-z0-9_-]", "", str(job_id or ""))[:8] or "export"
    suffix = "_clean" if clean_source else ""
    cleaned = _INVALID_FILENAME_RE.sub("", str(title or ""))
    cleaned = _WHITESPACE_RE.sub(" ", cleaned).strip(" ._-")
    if len(cleaned) > 60:
        cleaned = cleaned[:60].rstrip(" ._-")
    utf8_name = f"{cleaned}{suffix}_{short_id}.mp4" if cleaned else f"clip{suffix}_{short_id}.mp4"
    ascii_stem = _ASCII_SAFE_RE.sub("_", cleaned).strip(" ._-")
    ascii_name = f"{ascii_stem}{suffix}_{short_id}.mp4" if ascii_stem else f"clip{suffix}_{short_id}.mp4"
    return {
        "Content-Disposition": (
            f'attachment; filename="{ascii_name}"; '
            f"filename*=UTF-8''{quote(utf8_name, safe='')}"
        )
    }


def _clean_cut_times(scene: Scene) -> tuple[str, str]:
    """Use exactly the same seek and duration for the cache key and FFmpeg."""
    return f"{scene.start:.3f}", f"{max(0.1, scene.end - scene.start):.3f}"


def _clean_export_timeout_seconds(total_dur: float) -> int:
    """Scale clean-source FFmpeg timeout with total clip duration (180s..900s)."""
    return max(180, min(900, int(max(0.0, float(total_dur)) * 2.5) + 120))


def _render_clean_source_mp4(source_video, scenes: list[Scene], dest, *, limit: int | None = None) -> None:
    """Fast direct-cut of source scenes without templates, overlays, or burned subtitles (#999)."""
    import errno
    import os
    import shutil
    import tempfile
    from pathlib import Path
    from backend.core import project_cancellation
    from backend.utils.ffmpeg_utils import get_ffmpeg_path

    dest_path = Path(dest)
    dest_path.parent.mkdir(parents=True, exist_ok=True)
    # Pre-render disk guard (Wave 6 P1-4): fail fast with ENOSPC before invoking FFmpeg.
    total_dur = sum(max(0.1, float(sc.end) - float(sc.start)) for sc in scenes)
    min_free = max(200 * 1024 * 1024, int(total_dur * 2 * 1024 * 1024))
    try:
        free_bytes = int(shutil.disk_usage(dest_path.parent).free)
    except OSError:
        free_bytes = min_free
    if free_bytes < min_free:
        free_mb = max(0, free_bytes // (1024 * 1024))
        req_mb = max(1, min_free // (1024 * 1024))
        raise OSError(errno.ENOSPC, f"磁盘可用空间不足（剩余约 {free_mb} MB，至少需要 {req_mb} MB），请清理磁盘空间后重试。")
    part_path = dest_path.with_name(f"{dest_path.stem}.{uuid.uuid4().hex}.part.mp4")
    ffmpeg = get_ffmpeg_path()
    timeout_sec = _clean_export_timeout_seconds(total_dur)

    try:
        if len(scenes) == 1:
            start, duration = _clean_cut_times(scenes[0])
            cmd = [
                ffmpeg, "-v", "error", "-y",
                "-ss", start,
                "-i", str(source_video),
                "-t", duration,
                "-map", "0:v:0", "-map", "0:a?",
                "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p",
                "-c:a", "aac", "-b:a", "128k",
                "-movflags", "+faststart",
                str(part_path),
            ]
            project_cancellation.run(cmd, check=True, capture_output=True, timeout=timeout_sec, progress_path=part_path)
        else:
            with tempfile.TemporaryDirectory(prefix="ac-clean-cut-") as tmp:
                tmp_dir = Path(tmp)
                listing_lines: list[str] = []
                for idx, sc in enumerate(scenes):
                    seg = tmp_dir / f"seg_{idx:03d}.mp4"
                    start, duration = _clean_cut_times(sc)
                    cmd = [
                        ffmpeg, "-v", "error", "-y",
                        "-ss", start,
                        "-i", str(source_video),
                        "-t", duration,
                        "-map", "0:v:0", "-map", "0:a?",
                        "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p",
                        "-c:a", "aac", "-b:a", "128k",
                        str(seg),
                    ]
                    project_cancellation.run(cmd, check=True, capture_output=True, timeout=timeout_sec, progress_path=seg)
                    escaped = seg.as_posix().replace("'", "'\\''")
                    listing_lines.append(f"file '{escaped}'\n")
                listing = tmp_dir / "concat.txt"
                listing.write_text("".join(listing_lines), encoding="utf-8")
                concat_cmd = [
                    ffmpeg, "-v", "error", "-y",
                    "-f", "concat", "-safe", "0", "-i", str(listing),
                    "-c", "copy", "-movflags", "+faststart",
                    str(part_path),
                ]
                project_cancellation.run(concat_cmd, check=True, capture_output=True, timeout=180, progress_path=part_path)
        if limit is not None:
            check_remix_duration(part_path, limit)
        os.replace(part_path, dest_path)
    finally:
        if part_path.exists():
            part_path.unlink(missing_ok=True)


def _srt_timestamp(seconds: float) -> str:
    ms = max(0, round(float(seconds) * 1000))
    h, rem = divmod(ms, 3_600_000)
    m, rem = divmod(rem, 60_000)
    s, millis = divmod(rem, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{millis:03d}"


@router.get("/{project_id}/drafts/{draft_id}/subtitles.srt")
def draft_subtitles_srt(project_id: str, draft_id: str, db: Session = Depends(get_db)):
    """Download clip-aligned SRT subtitles for a draft (respecting bilingual mode)."""
    from backend.pipeline.quality import to_seconds
    from backend.services.publish_export import _load_srt_entries
    from backend.services.studio import audio as studio_audio

    s = _studio()
    s.project_or_404(project_id, db)
    if hasattr(db, "close"):
        db.close()
    state = s.store.read(project_id)
    raw = next((d for d in state.get("drafts", []) if d.get("id") == draft_id), None)
    if not raw:
        raise HTTPException(404, "草稿不存在")
    draft = _validate_stored_draft(raw)
    bilingual = draft.subtitle_mode == "bilingual"

    raw_cues: list[tuple[float, float, str]] = []
    if draft.packaging and draft.packaging.cues and not draft.packaging.source_cue_line_limit:
        for cue in draft.packaging.cues:
            txt = (cue.text or "").strip()
            if not txt:
                continue
            if bilingual:
                sec = str(cue.source_text or cue.original or "").strip()
                if sec and sec != txt:
                    txt = f"{txt}\n{sec}"
            raw_cues.append((float(cue.start), float(cue.end), txt))
    elif draft.packaging and draft.packaging.cues and draft.packaging.source_cue_line_limit:
        from backend.services.studio.caption_layout import source_captions_with_edits

        source_entries = _load_srt_entries(project_id)
        source_rows = [
            (to_seconds(e.get("start_time")), to_seconds(e.get("end_time")), (e.get("text") or "").strip())
            for e in source_entries
        ]
        secondary_spans = [
            (
                to_seconds(e.get("start_time")),
                to_seconds(e.get("end_time")),
                str(e.get("source_text") or e.get("original") or "").strip(),
            )
            for e in source_entries
            if str(e.get("source_text") or e.get("original") or "").strip()
        ]
        merged = source_captions_with_edits(
            source_rows,
            draft.packaging.source_cue_line_limit,
            draft.packaging.cues,
        )
        for cue in merged:
            txt = (cue.text or "").strip()
            if not txt:
                continue
            if bilingual:
                sec = str(cue.source_text or cue.original or "").strip()
                if not sec:
                    sec = next(
                        (s_txt for s0, s1, s_txt in secondary_spans if s0 - 1e-6 <= cue.start and cue.end <= s1 + 1e-6),
                        "",
                    )
                if sec and sec != txt:
                    txt = f"{txt}\n{sec}"
            raw_cues.append((float(cue.start), float(cue.end), txt))
    else:
        for entry in _load_srt_entries(project_id):
            st = to_seconds(entry.get("start_time"))
            en = to_seconds(entry.get("end_time"))
            txt = (entry.get("text") or "").strip()
            if bilingual:
                sec = str(entry.get("source_text") or entry.get("original") or "").strip()
                if sec and sec != txt:
                    txt = f"{txt}\n{sec}"
            if txt and en > st:
                raw_cues.append((st, en, txt))

    blocks: list[str] = []
    offset = 0.0
    idx = 1
    for scene in draft.scenes:
        sc_start, sc_end = float(scene.start), float(scene.end)
        for c_start, c_end, txt in raw_cues:
            s0 = max(c_start, sc_start)
            s1 = min(c_end, sc_end)
            if s1 <= s0:
                continue
            out_s0 = offset + (s0 - sc_start)
            out_s1 = offset + (s1 - sc_start)
            blocks.append(f"{idx}\n{_srt_timestamp(out_s0)} --> {_srt_timestamp(out_s1)}\n{txt}\n")
            idx += 1
        offset += studio_audio.scene_duration(scene)

    srt_body = "\n".join(blocks)
    headers = _export_download_headers(draft.title, draft.id)
    headers["Content-Disposition"] = headers["Content-Disposition"].replace(".mp4", ".srt")
    return Response(content=srt_body, media_type="application/x-subrip; charset=utf-8", headers=headers)


def _validate_stored_draft(raw) -> Draft:
    from pydantic import ValidationError
    from backend.services.studio.models import sanitize_draft_dict

    try:
        return Draft.model_validate(sanitize_draft_dict(raw))
    except ValidationError:
        raise HTTPException(
            422,
            "草稿数据不完整或格式已过期，请重新打开草稿编辑后再导出",
        ) from None


@router.get("/{project_id}/drafts/{draft_id}/clean-video")
def clean_source_video(project_id: str, draft_id: str, download: bool = True, db: Session = Depends(get_db)):
    """Direct clean-source clip download (no templates, no burned subtitles; #999)."""
    s = _studio()
    s.project_or_404(project_id, db)
    if hasattr(db, "close"):
        db.close()
    state = s.store.read(project_id)
    raw = next((d for d in state.get("drafts", []) if d.get("id") == draft_id), None)
    if not raw:
        raise HTTPException(404, "草稿不存在")
    draft = _validate_stored_draft(raw)
    s.call(s.validate_draft, project_id, draft)
    source_video = s.call(s.jobs.source, project_id)
    # FileResponse opens the path later. A concurrent miss with a looser cap
    # must never publish into the path of an already checked, limited cut.
    limit = draft.remix_limit_seconds
    cuts = [_clean_cut_times(sc) for sc in draft.scenes]
    scene_sig = hashlib.sha256(json.dumps([limit, cuts]).encode("utf-8")).hexdigest()[:12]
    safe_draft = re.sub(r"[^A-Za-z0-9_-]", "", draft.id)[:32] or "draft"
    dest = s.store.directory(project_id) / "output" / "studio" / "clean" / f"{safe_draft}_{scene_sig}.mp4"
    import errno
    import subprocess

    try:
        if not (dest.is_file() and dest.stat().st_size > 0):
            _render_clean_source_mp4(source_video, draft.scenes, dest, limit=limit)
        elif limit is not None:
            check_remix_duration(dest, limit)
    except UserFacingError as error:
        raise HTTPException(422, str(error)) from None
    except subprocess.TimeoutExpired:
        raise HTTPException(
            504,
            detail={
                "code": "clean_export_timeout",
                "message": "原片片段较长，直出处理超时，请缩短片段时长或稍后重试。",
            },
        ) from None
    except OSError as error:
        if getattr(error, "errno", None) in (errno.ENOSPC, errno.EDQUOT):
            raise HTTPException(
                507,
                detail={
                    "code": "disk_full",
                    "message": str(error.strerror or "磁盘空间不足，请清理硬盘空间后重试。"),
                },
            ) from None
        s.capture_studio_exception(error, "clean_source_video")
        raise HTTPException(502, "纯净原片直出失败，请稍后重试") from None
    except Exception as error:  # noqa: BLE001 - report clean cut failure cleanly
        s.capture_studio_exception(error, "clean_source_video")
        raise HTTPException(502, "纯净原片直出失败，请稍后重试") from None
    headers = _export_download_headers(draft.title, draft.id, clean_source=True) if download else {}
    return FileResponse(dest, media_type="video/mp4", headers=headers)


@router.get("/{project_id}/exports/{job_id}/video")
def rendered_video(project_id: str, job_id: str, download: bool = False, db: Session = Depends(get_db)):
    s = _studio()
    s.project_or_404(project_id, db)
    if hasattr(db, "close"):
        db.close()
    state = s.store.read(project_id)
    job = next((j for j in state["jobs"] if j["job_id"] == job_id), None)
    if not job:
        raise HTTPException(404, "导出不存在")
    if job["status"] != "completed":
        raise HTTPException(409, "导出尚未完成")
    path = s.store.directory(project_id) / "output" / "studio" / f"{job_id}.mp4"
    if not path.is_file():
        raise HTTPException(404, "导出文件已移除")
    if download:
        draft = next((d for d in state.get("drafts", []) if d.get("id") == job.get("draft_id")), None)
        title = (draft or {}).get("title") or job.get("title")
        return FileResponse(
            path,
            media_type="video/mp4",
            headers=_export_download_headers(title, job_id, clean_source=bool(job.get("clean_source"))),
        )
    return FileResponse(path, media_type="video/mp4")
