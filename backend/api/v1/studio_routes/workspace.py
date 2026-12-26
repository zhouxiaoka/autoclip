"""Studio project workspace, media previews, plan/retry, and output-variant cover/kit routes."""

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session
from starlette.background import BackgroundTask

from backend.core.database import get_db
from backend.models.clip import Clip
from backend.services.cover_brief import Options as CoverOptions
from backend.services.studio.models import (
    AppendPlatformsRequest,
    ConfirmPlan,
    Draft,
    ImportOptions,
    PostCopy,
    Preferences,
    RegeneratePostCopyRequest,
    Scene,
)

router = APIRouter()


def _studio():
    from backend.api.v1 import studio

    return studio


@router.get("/{project_id}")
def workspace(project_id: str, db: Session = Depends(get_db)):
    s = _studio()
    project = s.project_or_404(project_id, db)
    from backend.services.studio import (
        attempts,
        legacy_migration,
        pipeline_resume,
        publishing,
    )

    data = attempts.public_workspace(s.call(legacy_migration.ensure_legacy_migrated, project_id, db))
    resume_point = pipeline_resume.resume_point_for_project(project_id)
    config = project.processing_config or {}
    origin = "obs" if config.get("import_source") == "obs" else "sample" if config.get("example") else "user"
    return {
        **data,
        "resume_point": resume_point,
        "material_origin": origin,
        "import_source": config.get("import_source"),
        "example_version": config.get("example_version"),
        "jobs": publishing.public_jobs(project_id, data["jobs"]),
    }


@router.get("/{project_id}/source-preview")
def source_preview_status(project_id: str, db: Session = Depends(get_db)):
    s = _studio()
    s.project_or_404(project_id, db)
    db.close()
    from backend.services.studio import preview

    return s.call(preview.status, project_id)


@router.post("/{project_id}/source-preview")
def prepare_source_preview(project_id: str, automatic: bool = False, db: Session = Depends(get_db)):
    s = _studio()
    s.project_or_404(project_id, db)
    db.close()
    from backend.services.studio import preview

    return s.call(preview.start, project_id, automatic=automatic)


@router.get("/{project_id}/source-preview/video")
def source_preview_video(project_id: str, db: Session = Depends(get_db)):
    s = _studio()
    s.project_or_404(project_id, db)
    db.close()
    from backend.services.studio import preview

    return FileResponse(s.call(preview.ready_file, project_id), media_type="video/mp4")


@router.get("/{project_id}/source")
def source_video(project_id: str, db: Session = Depends(get_db)):
    s = _studio()
    s.project_or_404(project_id, db)
    db.close()
    path = s.call(s.jobs.source, project_id)
    return FileResponse(path)


@router.get("/{project_id}/frame")
def source_frame(project_id: str, t: float = Query(0.0, ge=0.0), db: Session = Depends(get_db)):
    from backend.services.studio.thumbnails import source_frame_at

    s = _studio()
    s.project_or_404(project_id, db)
    db.close()
    data = s.call(source_frame_at, project_id, t)
    return Response(data, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=3600"})


@router.get("/{project_id}/drafts/{draft_id}/thumbnail")
def draft_thumbnail(
    project_id: str,
    draft_id: str,
    revision: int = Query(..., ge=1),
    job_id: str | None = Query(None, pattern=r"^[a-f0-9]{32}$"),
    db: Session = Depends(get_db),
):
    from backend.services.studio.thumbnails import draft_frame

    s = _studio()
    s.project_or_404(project_id, db)
    db.close()
    data = s.call(draft_frame, project_id, draft_id, revision, job_id)
    # Server memory cache is keyed by actual source stats. Revalidate on navigation.
    return Response(data, media_type="image/jpeg", headers={"Cache-Control": "private, no-cache"})


@router.post("/{project_id}/title-preview")
def title_preview(
    project_id: str,
    body: Draft,
    db: Session = Depends(get_db),
    layer: Literal["artwork", "backdrop"] = "artwork",
):
    from backend.services.studio import title_art

    s = _studio()
    s.project_or_404(project_id, db)
    info = s.call(s.intelligence._probe, s.call(s.jobs.source, project_id))
    w, h = {"portrait": (1080, 1920), "landscape": (1920, 1080)}.get(
        body.aspect,
        (info.get("width"), info.get("height")),
    )
    if not w or not h:
        raise HTTPException(422, "无法读取原视频尺寸")
    # Use the same output resolution/font metrics as export; no LLM call or draft mutation.
    w, h = int(w) // 2 * 2, int(h) // 2 * 2
    if layer == "backdrop":
        from backend.services.studio.title_materials import backdrop_png

        data = s.call(backdrop_png, body.hook, body.title_style, w, h, **title_art.options_for(body))
    else:
        data = s.call(title_art.png_bytes, body.hook, body.title_style, w, h, **title_art.options_for(body))
    return Response(data, media_type="image/png", headers={"Cache-Control": "no-store"})


@router.get("/{project_id}/candidates")
def candidates(project_id: str, db: Session = Depends(get_db)):
    """Only offer ranges from this project's actual source video."""
    s = _studio()
    s.project_or_404(project_id, db)
    info = s.call(s.intelligence._probe, s.call(s.jobs.source, project_id))
    duration = info.get("duration", 0)
    rows = []
    skipped = 0
    raw_events = s.call(s.store.read, project_id)["events"]
    raw_clips = db.query(Clip).filter(Clip.project_id == project_id).order_by(Clip.start_time).all()
    sources = [("visual", e) for e in raw_events]
    sources.extend(
        (
            "legacy",
            {
                "id": str(c.id),
                "label": c.title[:120],
                "start": c.start_time,
                "end": c.end_time,
                "evidence": (c.recommendation_reason or "")[:1000],
            },
        )
        for c in raw_clips
    )
    for kind, raw in sources:
        try:
            scene = Scene.model_validate(raw)
            s.intelligence.validate_scenes([scene], duration)
        except ValueError:
            skipped += 1
            continue
        rows.append({**scene.model_dump(), "id": f"{kind}-{scene.id}", "kind": kind})
    return {
        "duration": duration,
        "candidates": rows,
        "warnings": [f"{skipped} 个片段时间无效，已从候选中排除"] if skipped else [],
    }


@router.post("/{project_id}/analyze")
def analyze_again(project_id: str, db: Session = Depends(get_db)):
    s = _studio()
    project = s.project_or_404(project_id, db)
    config = project.processing_config or {}
    # Legacy visual projects must enter the same screening/confirmation boundary.
    # A stored creative goal describes output, not permission for a new paid scan.
    prefs = (
        ImportOptions.model_validate(config["smart_import"])
        if "smart_import" in config
        else ImportOptions.model_validate(Preferences.model_validate(config.get("creative", {})).model_dump())
    )
    url = None
    from backend.services.studio import source_resolver

    try:
        s.jobs.source(project_id)
    except (FileNotFoundError, source_resolver.SourceReferenceError):
        url = (project.project_metadata or {}).get("source_url")
        if not url:
            raise HTTPException(404, "原素材不存在，请重新导入") from None
    if not url:
        from backend.services.studio import preflight, source_resolver

        video = s.jobs.source(project_id)
        subtitle = source_resolver.resolve_subtitle(project_id, video)
        s.call(preflight.check, preflight.ResolvedInputs(video, subtitle, entry="studio", goal=prefs.goal))
    run_id = s.call(s.jobs.inspect_project, project_id, prefs, url, (project.processing_config or {}).get("creative_browser"))
    return {"ok": True, "analysis_run_id": run_id}


class RetryCommand(BaseModel):
    """The one retry command (#419): the backend validates the parent and creates the attempt."""

    model_config = ConfigDict(extra="forbid")
    scope: Literal["analysis", "variant", "project", "failed_variants"]
    variant_id: str | None = Field(default=None, min_length=1, max_length=100)
    parent_attempt_id: str | None = Field(default=None, pattern=r"^t-[a-z0-9-]{10,100}$")
    idempotency_key: str = Field(min_length=8, max_length=100, pattern=r"^[A-Za-z0-9_.:-]+$")
    fresh: bool = False  # 「从头重做」clears pipeline cache before resume


@router.post("/{project_id}/retry")
def retry_command(project_id: str, body: RetryCommand, db: Session = Depends(get_db)):
    """Returns the attempt receipt. Same idempotency_key -> same receipt, dispatched once."""
    from backend.services.studio import attempts

    s = _studio()
    project = s.project_or_404(project_id, db)
    retry = {
        "parent_attempt_id": body.parent_attempt_id,
        "key": body.idempotency_key,
        "fresh": bool(body.fresh),
        "scope": body.scope,
    }
    if body.scope == "variant":
        if not body.variant_id:
            raise HTTPException(422, "缺少成片版本")
        variant = s.call(s.jobs.retry_variant, project_id, body.variant_id, retry)
        receipt = attempts.by_key(s.call(s.store.read, project_id), body.idempotency_key) or attempts.current(
            s.call(s.store.read, project_id)
        )
        return {"attempt": attempts.public(receipt) if receipt else None, "variant": variant}
    if body.scope == "failed_variants":
        run_id, variants = s.call(s.jobs.retry_failed_variants, project_id, retry)
        receipt = attempts.by_key(s.call(s.store.read, project_id), body.idempotency_key) or attempts.current(
            s.call(s.store.read, project_id)
        )
        return {
            "ok": True,
            "analysis_run_id": run_id,
            "attempt": attempts.public(receipt) if receipt else None,
            "variants": variants,
        }
    config = project.processing_config or {}
    prefs = (
        ImportOptions.model_validate(config["smart_import"])
        if "smart_import" in config
        else ImportOptions.model_validate(Preferences.model_validate(config.get("creative", {})).model_dump())
    )
    url = None
    video = None
    try:
        video = s.jobs.source(project_id)
    except FileNotFoundError:
        url = (project.project_metadata or {}).get("source_url")
        if not url:
            raise HTTPException(404, "原素材不存在，请重新导入") from None
    if url is None and not body.fresh:
        recovered = s.call(s.store.recover, project_id)
        if s.jobs.resumable_failed_variants(recovered):
            run_id, variants = s.call(s.jobs.retry_failed_variants, project_id, retry)
            receipt = attempts.by_key(s.call(s.store.read, project_id), body.idempotency_key) or attempts.current(
                s.call(s.store.read, project_id)
            )
            return {
                "ok": True,
                "analysis_run_id": run_id,
                "attempt": attempts.public(receipt) if receipt else None,
                "variants": variants,
            }
    if url is None:
        recovered = s.call(s.store.recover, project_id)
        confirmed_visual = not prefs.auto_start and (recovered.get("plan") or {}).get("confirmed_analysis") == "visual"
        if not confirmed_visual and not attempts.by_key(recovered, body.idempotency_key):
            from backend.services.studio import preflight, source_resolver

            video = s.jobs.source(project_id)
            subtitle = source_resolver.resolve_subtitle(project_id, video)
            s.call(preflight.check, preflight.ResolvedInputs(video, subtitle, entry="studio", goal=prefs.goal))
    run_id = s.call(s.jobs.inspect_project, project_id, prefs, url, config.get("creative_browser"), retry=retry)
    receipt = attempts.by_key(s.call(s.store.read, project_id), body.idempotency_key)
    return {"ok": True, "analysis_run_id": run_id, "attempt": attempts.public(receipt) if receipt else None}


class RescreenRange(BaseModel):
    model_config = ConfigDict(extra="forbid")
    start: float = Field(ge=0.0)
    end: float = Field(gt=0.0)


class RescreenRequest(BaseModel):
    """Fast deduplicated clip re-selection reusing existing transcript (0 Whisper, 0 download)."""

    model_config = ConfigDict(extra="forbid")
    exclude_ranges: list[RescreenRange] | None = Field(default=None, max_length=64)
    angle_hint: Literal[
        "",
        "sharper_hook",
        "golden_quote",
        "practical_takeaway",
        "different_topic",
        "shorter_punchy",
    ] = ""
    direction: str = Field(default="", max_length=200)
    max_clips: int | None = Field(default=None, ge=1, le=12)


@router.post("/{project_id}/rescreen")
def rescreen_clips(project_id: str, body: RescreenRequest | None = None, db: Session = Depends(get_db)):
    """Select a fresh batch of clips reusing the persisted transcript and excluding prior ranges."""
    s = _studio()
    s.project_or_404(project_id, db)
    req = body or RescreenRequest()
    excludes = [(r.start, r.end) for r in req.exclude_ranges] if req.exclude_ranges else None
    return s.call(
        s.jobs.rescreen_project,
        project_id,
        exclude_ranges=excludes,
        angle_hint=req.angle_hint,
        direction=req.direction,
        max_clips=req.max_clips,
    )


@router.put("/{project_id}/plan")
def correct_plan(project_id: str, body: ImportOptions, db: Session = Depends(get_db)):
    s = _studio()
    project = s.project_or_404(project_id, db)
    # Keep the check, requested preferences and job reservation atomic with other submissions.
    with s.store.lock:
        recovered = s.store.recover(project_id)
        url = None
        from backend.services.studio import source_resolver

        try:
            s.jobs.source(project_id)
        except (FileNotFoundError, source_resolver.SourceReferenceError):
            url = (project.project_metadata or {}).get("source_url")
            if not url:
                raise HTTPException(404, "原素材不存在，请重新导入") from None
        if (recovered.get("analysis") or {}).get("status") == "running":
            # Cleanly supersede the active run instead of throwing HTTP 409 lock conflicts.
            s.jobs.cancel_project(project_id)
        if not url:
            from backend.services.studio import preflight, source_resolver

            video = s.jobs.source(project_id)
            subtitle = source_resolver.resolve_subtitle(project_id, video)
            s.call(preflight.check, preflight.ResolvedInputs(video, subtitle, entry="studio", goal=body.goal))
        previous_config = dict(project.processing_config or {})
        saved = previous_config.get("smart_import") or {}
        retained = {}
        if "html_template" not in body.model_fields_set:
            # Editing another preference must keep the previous template. Explicit null clears it.
            for key in ("html_template", "recommended_template"):
                if key not in body.model_fields_set and saved.get(key):
                    retained[key] = saved[key]
        if "landscape_template" not in body.model_fields_set and saved.get("landscape_template"):
            retained["landscape_template"] = saved["landscape_template"]
        if "replay_source" not in body.model_fields_set and saved.get("replay_source"):
            retained["replay_source"] = saved["replay_source"]
        if retained:
            body = ImportOptions.model_validate({**body.model_dump(), **retained})
        from backend.api.v1.studio_routes.intake import _resolve_or_install_import_template
        from backend.services.studio.templates import registry as template_registry

        resolved_updates = {}
        for field_name in ("html_template", "landscape_template"):
            val = getattr(body, field_name, None)
            if val is not None and not template_registry.is_valid_style(val):
                resolved_updates[field_name] = _resolve_or_install_import_template(val)
        if resolved_updates:
            body = ImportOptions.model_validate({**body.model_dump(), **resolved_updates})
        project.processing_config = {**previous_config, "smart_import": body.model_dump()}
        db.commit()
        try:
            run_id = s.call(s.jobs.inspect_project, project_id, body, url, previous_config.get("creative_browser"))
        except Exception:
            # A rejected submission must not persist preferences for a plan
            # that was never produced. inspect_project restores the JSON state.
            project.processing_config = previous_config
            db.commit()
            raise
    return {"ok": True, "analysis_run_id": run_id}


@router.post("/{project_id}/start")
def confirm_and_start(project_id: str, body: ConfirmPlan, db: Session = Depends(get_db)):
    s = _studio()
    s.project_or_404(project_id, db)
    run_id = s.call(s.jobs.confirm_project, project_id, body)
    return {"ok": True, "analysis_run_id": run_id}


class EtaReport(BaseModel):
    """First ETA from the desktop progress bar (minutes)."""

    model_config = ConfigDict(extra="forbid")
    eta_initial_min: float = Field(gt=0, le=24 * 60)


@router.put("/{project_id}/eta")
def report_eta(project_id: str, body: EtaReport, db: Session = Depends(get_db)):
    """Persist eta_initial_min onto the open generation so the finished event can carry it."""
    s = _studio()
    s.project_or_404(project_id, db)
    minutes = round(float(body.eta_initial_min), 2)
    with s.store.lock:
        data = s.call(s.store.recover, project_id)
        generation = data.get("generation") if isinstance(data.get("generation"), dict) else None
        analysis = data.get("analysis") if isinstance(data.get("analysis"), dict) else None
        running = (
            generation and generation.get("status") in ("screening", "production", "rendering", "awaiting_confirmation")
        ) or (analysis and analysis.get("status") == "running")
        if not running or generation is None:
            return {"ok": False, "reason": "not_running"}
        if (
            isinstance(generation.get("eta_initial_min"), (int, float))
            and not isinstance(generation.get("eta_initial_min"), bool)
            and generation.get("eta_initial_min") > 0
        ):
            return {"ok": True, "eta_initial_min": generation["eta_initial_min"], "kept": True}
        generation["eta_initial_min"] = minutes
        s.call(s.store.write, project_id, data)
    return {"ok": True, "eta_initial_min": minutes, "kept": False}


@router.post("/{project_id}/platforms")
def append_platforms(project_id: str, body: AppendPlatformsRequest, db: Session = Depends(get_db)):
    s = _studio()
    s.project_or_404(project_id, db)
    return s.call(
        s.jobs.append_platform_variants,
        project_id,
        body.platforms,
        body.branding.model_dump(),
    )  # 1.5.7: always refused, no attempt


def _variant_job(project_id: str, variant_id: str):
    s = _studio()
    state = s.call(s.store.read, project_id)
    variant = next((item for item in state.get("output_variants", []) if item["id"] == variant_id), None)
    if not variant:
        raise HTTPException(404, "成片版本不存在")
    job = next((j for j in state["jobs"] if j["job_id"] == variant.get("render_job_id")), None)
    if not job or job["status"] != "completed":
        raise HTTPException(409, "成片尚未生成")
    return variant, job


@router.get("/{project_id}/output-variants/{variant_id}/cover")
def output_variant_cover(project_id: str, variant_id: str, db: Session = Depends(get_db)):
    from backend.services.studio import publish_kit

    s = _studio()
    s.project_or_404(project_id, db)
    db.close()
    variant, job = _variant_job(project_id, variant_id)
    path, _ = publish_kit.cover_file(project_id, job["job_id"], variant["strategy_id"], variant_id)
    if path is None:
        raise HTTPException(404, "封面尚未生成")
    return FileResponse(
        path,
        media_type="image/jpeg",
        filename=f"{job['job_id']}-cover.jpg",
        content_disposition_type="inline",
        headers={"Cache-Control": "no-store"},
    )


@router.post("/{project_id}/output-variants/{variant_id}/cover/ai")
def redesign_output_variant_cover(project_id: str, variant_id: str, db: Session = Depends(get_db)):
    from backend.services import cover

    s = _studio()
    s.project_or_404(project_id, db)
    _variant_job(project_id, variant_id)
    cfg = cover.load_config()
    if not (cfg.enabled and cfg.configured):
        raise HTTPException(409, "请先在设置里开启 AI 封面并选择图像模型")
    job = s.call(s.jobs.request_ai_cover, project_id, variant_id)
    if job is None:
        raise HTTPException(409, "请先检查 AI 封面设置")
    return job


class CoverRedesignBody(BaseModel):
    title: str | None = None
    design: CoverOptions | None = None
    allow_reference_once: bool = False


@router.get("/{project_id}/output-variants/{variant_id}/cover/design")
def get_variant_cover_design(project_id: str, variant_id: str, db: Session = Depends(get_db)):
    from backend.services.studio import publish_kit

    s = _studio()
    s.project_or_404(project_id, db)
    variant, job = _variant_job(project_id, variant_id)
    meta = publish_kit._metadata(
        publish_kit.cd_meta_path(project_id, job["job_id"], variant["strategy_id"], variant_id)
    )
    brief = meta.get("brief") or {}
    return {
        "frame_locked": brief.get("source", {}).get("allow_alternate_frame") is False,
        "options": meta.get("options"),
        "headline": brief.get("copy", {}).get("exact_text"),
        "candidate_times": [c["time"] for c in brief.get("source", {}).get("candidates", [])],
        "warning": meta.get("fallback_reason"),
    }


@router.post("/{project_id}/output-variants/{variant_id}/cover/regenerate")
def regenerate_output_variant_cover(
    project_id: str,
    variant_id: str,
    body: CoverRedesignBody | None = None,
    db: Session = Depends(get_db),
):
    s = _studio()
    s.project_or_404(project_id, db)
    _, job = _variant_job(project_id, variant_id)
    task = s.call(
        s.jobs.request_ai_cover,
        project_id,
        variant_id,
        job["job_id"],
        allow_local=True,
        options=body.design if body else None,
        title=body.title if body else None,
        allow_reference_once=bool(body.allow_reference_once) if body else False,
    )
    if task is None:
        raise HTTPException(409, "成片版本已更新，请刷新重试")
    return task


@router.get("/{project_id}/output-variants/{variant_id}/cover/ai")
def output_variant_cover_job(project_id: str, variant_id: str, db: Session = Depends(get_db)):
    s = _studio()
    s.project_or_404(project_id, db)
    _variant_job(project_id, variant_id)
    return s.call(s.jobs.ai_cover_status, project_id, variant_id)


@router.put("/{project_id}/output-variants/{variant_id}/post")
def update_output_variant_post(project_id: str, variant_id: str, body: PostCopy, db: Session = Depends(get_db)):
    s = _studio()
    s.project_or_404(project_id, db)
    return s.call(s.jobs.update_post, project_id, variant_id, body)


@router.post("/{project_id}/output-variants/{variant_id}/post/regenerate")
def regenerate_output_variant_post(
    project_id: str,
    variant_id: str,
    body: RegeneratePostCopyRequest,
    db: Session = Depends(get_db),
):
    from backend.services.studio import publishing

    s = _studio()
    s.project_or_404(project_id, db)
    return s.call(publishing.regenerate_variant_post, project_id, variant_id, body)


@router.put("/{project_id}/jobs/{job_id}/post")
def update_export_post(project_id: str, job_id: str, body: PostCopy, db: Session = Depends(get_db)):
    from backend.services.studio import publishing

    s = _studio()
    s.project_or_404(project_id, db)
    return s.call(publishing.save_export_post, project_id, job_id, body)


@router.get("/{project_id}/jobs/{job_id}/kit")
def export_job_kit(project_id: str, job_id: str, db: Session = Depends(get_db)):
    from backend.services.studio import publishing

    s = _studio()
    s.project_or_404(project_id, db)
    job = s.call(publishing.completed_job, s.call(s.store.read, project_id), job_id)
    cover = publishing.export_cover_file(project_id, job)
    return _kit_response(
        project_id,
        job,
        cover if cover.is_file() else None,
        publishing.export_post(job),
        "Studio",
        english=(job.get("snapshot") or {}).get("language") == "en",
    )


@router.get("/{project_id}/output-variants/{variant_id}/kit")
def output_variant_kit(project_id: str, variant_id: str, db: Session = Depends(get_db)):
    from backend.services.platform_strategy import platform_strategy
    from backend.services.studio import publish_kit, publishing

    s = _studio()
    s.project_or_404(project_id, db)
    db.close()
    state = s.call(s.store.read, project_id)
    variant, orig_job = _variant_job(project_id, variant_id)
    active_job_id = publishing.active_variant_job_id(project_id, state, variant)
    video_job = next((j for j in state.get("jobs", []) if j.get("job_id") == active_job_id), orig_job)
    cover, _ = publish_kit.cover_file(project_id, orig_job["job_id"], variant["strategy_id"], variant_id)
    post = variant.get("post") or {"title": (orig_job.get("result") or {}).get("title", "")}
    strategy = platform_strategy(variant["strategy_id"])
    return _kit_response(project_id, video_job, cover, post, strategy.label, english=strategy.audience_language == "en")


def _kit_response(project_id, job, cover, post, label, *, english):
    from urllib.parse import quote

    from backend.services.studio import publish_kit

    s = _studio()
    video = s.store.directory(project_id) / "output" / "studio" / f"{job['job_id']}.mp4"
    if not video.is_file():
        raise HTTPException(404, "成片文件已移除")
    path, name = publish_kit.kit_file(video, cover, post, label, english=english)
    return FileResponse(
        path,
        media_type="application/zip",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(name)}"},
        background=BackgroundTask(path.unlink, missing_ok=True),
    )


@router.post("/{project_id}/output-variants/{variant_id}/produce")
def produce_output_variant(project_id: str, variant_id: str, db: Session = Depends(get_db)):
    s = _studio()
    s.project_or_404(project_id, db)
    return s.call(s.jobs.produce_variant, project_id, variant_id)


@router.post("/{project_id}/output-variants/{variant_id}/retry")
def retry_output_variant(project_id: str, variant_id: str, db: Session = Depends(get_db)):
    s = _studio()
    s.project_or_404(project_id, db)
    return s.call(s.jobs.retry_variant, project_id, variant_id)


class AutomotionVersionRequest(BaseModel):
    version: Literal["original", "enhanced"]


@router.post("/{project_id}/output-variants/{variant_id}/automotion")
def trigger_output_variant_automotion(project_id: str, variant_id: str, db: Session = Depends(get_db)):
    s = _studio()
    s.project_or_404(project_id, db)
    return s.call(s.jobs.request_automotion_beta, project_id, variant_id)


@router.put("/{project_id}/output-variants/{variant_id}/automotion/version")
def switch_output_variant_automotion_version(
    project_id: str,
    variant_id: str,
    body: AutomotionVersionRequest,
    db: Session = Depends(get_db),
):
    s = _studio()
    s.project_or_404(project_id, db)
    return s.call(s.jobs.switch_automotion_beta_version, project_id, variant_id, body.version)
