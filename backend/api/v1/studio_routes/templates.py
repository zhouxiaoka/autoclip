"""Studio template catalog, recommendation, and AI style cloning routes."""

import asyncio
from pathlib import Path
import uuid
from urllib.parse import urlparse

from fastapi import APIRouter, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel, Field

from backend.core.failure_codes import UserFacingError

router = APIRouter()

_ALLOWED_URL_DOMAINS = ("youtube.com", "youtu.be", "bilibili.com", "b23.tv")


def _infer_recommend_locale(locale: str | None, url: str | None, accept_language: str | None) -> str | None:
    cleaned = locale.strip() if isinstance(locale, str) else ""
    if cleaned:
        return cleaned[:32]
    if isinstance(url, str) and url:
        host = (urlparse(url).hostname or "").lower()
        if host in ("bilibili.com", "b23.tv") or host.endswith(".bilibili.com") or host.endswith(".b23.tv"):
            return "zh"
    if isinstance(accept_language, str) and accept_language:
        first = accept_language.split(",", 1)[0].split(";", 1)[0].strip()
        if first and first != "*":
            return first[:32]
    return None


@router.post("/template-recommend")
async def template_recommend(
    url: str | None = Form(None),
    header: UploadFile | None = File(None),
    locale: str | None = Form(None),
    aspect: str | None = Form(None),
    request: Request = None,
):
    """Recommend an editing style from a link or a file header. No download."""
    raw_aspect = aspect.strip().lower() if isinstance(aspect, str) else ""
    resolved_aspect = raw_aspect or "portrait"
    if resolved_aspect not in ("portrait", "landscape"):
        raise HTTPException(422, "仅支持 portrait 或 landscape 画幅")
    if url:
        parsed = urlparse(url)
        host = (parsed.hostname or "").lower()
        if (
            parsed.scheme != "https"
            or parsed.username
            or parsed.password
            or not any(host == domain or host.endswith("." + domain) for domain in _ALLOWED_URL_DOMAINS)
        ):
            raise HTTPException(422, "仅支持 HTTPS 的 B 站或 YouTube 视频链接")
    blob = None
    if header is not None:
        try:
            blob = await header.read(1024 * 1024)
        finally:
            await header.close()
    if not url and not blob:
        raise HTTPException(422, "请提供一个视频链接或文件")
    accept_lang = request.headers.get("accept-language") if request is not None else None
    resolved_locale = _infer_recommend_locale(locale, url, accept_lang)
    import inspect
    from starlette.concurrency import run_in_threadpool
    from backend.services.studio.template_recommend import recommend_template

    kwargs = {"url": url, "header": blob}
    try:
        sig = inspect.signature(recommend_template)
        has_var_kw = any(p.kind == inspect.Parameter.VAR_KEYWORD for p in sig.parameters.values())
        if "locale" in sig.parameters or has_var_kw:
            kwargs["locale"] = resolved_locale
        if "aspect" in sig.parameters or has_var_kw:
            kwargs["aspect"] = resolved_aspect
    except (TypeError, ValueError):
        kwargs["locale"] = resolved_locale
        kwargs["aspect"] = resolved_aspect
    return await run_in_threadpool(recommend_template, **kwargs)


@router.get("/templates")
def list_templates(include_remote: bool = True, locale: str | None = None):
    """Return built-in, user-installed, and cached remote packaging templates."""
    from backend.services.studio.templates import catalog

    if include_remote:
        catalog.trigger_background_sync(locale=locale)
    return catalog.list_template_items(include_remote=include_remote, locale=locale)


@router.post("/templates/sync")
def sync_templates(force: bool = True, locale: str | None = None):
    """Refresh remote template catalog metadata from GitHub Releases / configured URL."""
    from backend.services.studio.templates import catalog

    try:
        catalog.sync_catalog(force=force, locale=locale)
    except catalog.TemplateCatalogError as error:
        raise HTTPException(502, str(error)) from None
    return catalog.list_template_items(include_remote=True, locale=locale)


@router.post("/templates/import")
async def import_template_archive(archive: UploadFile = File(...)):
    """Install a local .autoclip-style.zip style pack or .zip template pack into the user template directory."""
    from backend.services.studio.templates import catalog, style_pack

    try:
        blob = await archive.read(catalog.MAX_ARCHIVE_BYTES + 1)
    finally:
        await archive.close()
    if not blob:
        raise HTTPException(422, "请上传有效的模板 ZIP 文件")
    filename_lower = (archive.filename or "").lower()
    is_pack = filename_lower.endswith(style_pack.STYLE_PACK_EXTENSION) or style_pack.is_style_pack_archive(blob)
    try:
        if is_pack:
            installed = await asyncio.to_thread(
                style_pack.import_style_pack, blob, source_url="style-pack-upload"
            )
        else:
            installed = await asyncio.to_thread(
                catalog.install_from_archive, blob, source_url="local-upload"
            )
    except catalog.TemplateCatalogLockedError as error:
        raise HTTPException(409, {"detail": str(error), "error_code": "file_locked"}) from None
    except (catalog.TemplateCatalogError, style_pack.StylePackError) as error:
        raise HTTPException(422, str(error)) from None
    catalog_payload = await asyncio.to_thread(catalog.list_template_items, include_remote=True)
    return {
        "installed": installed.spec.id,
        "version": installed.spec.effective_meta().package_version,
        "format": style_pack.STYLE_PACK_FORMAT if is_pack else "template-archive",
        **catalog_payload,
    }


@router.get("/templates/clone/readiness")
def template_clone_readiness():
    """Report whether the configured AI model supports vision frame analysis for style cloning."""
    from backend.services.studio.templates import cloner

    return cloner.vision_readiness()


@router.post("/templates/clone")
async def start_template_clone(
    reference_url: str = Form(default=""),
    prompt_hint: str = Form(default=""),
    depth_mode: str = Form(default="auto"),
    file: UploadFile | None = File(default=None),
    preview_file: UploadFile | None = File(default=None),
):
    """Start an async in-app AI style cloning job from a reference URL, local video, or prompt."""
    from backend.services.studio.templates import cloner

    mode = depth_mode if depth_mode in ("auto", "on", "off") else "auto"
    ref_url = reference_url.strip()
    if ref_url:
        from backend.services.studio.templates.cloner_parts.media_and_vision import validate_public_reference_url

        try:
            ref_url = await asyncio.to_thread(validate_public_reference_url, ref_url)
        except UserFacingError as error:
            raise HTTPException(422, str(error)) from None
    ref_path = None
    prev_path = None
    if file is not None:
        raw = await file.read(52 * 1024 * 1024)
        await file.close()
        if raw:
            def _write_ref(data: bytes) -> Path:
                tmp_dir = cloner.clone_jobs_root() / f"_upload_{uuid.uuid4().hex[:8]}"
                tmp_dir.mkdir(parents=True, exist_ok=True)
                target = tmp_dir / "upload.mp4"
                target.write_bytes(data)
                return target
            ref_path = await asyncio.to_thread(_write_ref, raw)
    if preview_file is not None:
        praw = await preview_file.read(52 * 1024 * 1024)
        await preview_file.close()
        if praw:
            def _write_prev(data: bytes) -> Path:
                pdir = cloner.clone_jobs_root() / f"_preview_{uuid.uuid4().hex[:8]}"
                pdir.mkdir(parents=True, exist_ok=True)
                target = pdir / "preview_src.mp4"
                target.write_bytes(data)
                return target
            prev_path = await asyncio.to_thread(_write_prev, praw)
    if not ref_url and ref_path is None and not prompt_hint.strip():
        raise HTTPException(422, "请粘贴参考视频链接、上传本地视频或输入风格描述")
    try:
        return await asyncio.to_thread(
            cloner.start_clone_job,
            reference_url=ref_url,
            reference_file=ref_path,
            preview_file=prev_path,
            prompt_hint=prompt_hint.strip(),
            depth_mode=mode,  # type: ignore[arg-type]
        )
    except UserFacingError as error:
        raise HTTPException(422, str(error)) from None


@router.post("/templates/{template_id}/edit-copy")
def edit_template_copy(template_id: str):
    """Create an independent clone job from the saved source without model inference."""
    from backend.services.studio.templates import cloner

    try:
        return cloner.reopen_clone_job(template_id)
    except UserFacingError as error:
        raise HTTPException(422, str(error)) from None


@router.get("/templates/clone/{job_id}")
def get_template_clone_status(job_id: str):
    """Poll status, extracted frames, blueprint, and 3s preview URLs for a style clone job."""
    from backend.services.studio.templates import cloner

    try:
        return cloner.get_clone_job(job_id)
    except UserFacingError as error:
        raise HTTPException(404, str(error)) from None


class TemplateCloneRefineRequest(BaseModel):
    variable_overrides: dict | None = None
    instruction: str = ""


@router.post("/templates/clone/{job_id}/refine")
def refine_template_clone(job_id: str, body: TemplateCloneRefineRequest):
    """Apply instant variable overrides or a 1-line natural-language tweak and refresh 3s preview."""
    from backend.services.studio.templates import cloner

    try:
        return cloner.refine_clone_job(
            job_id,
            variable_overrides=body.variable_overrides,
            instruction=body.instruction,
        )
    except UserFacingError as error:
        raise HTTPException(422, str(error)) from None


@router.post("/templates/clone/{job_id}/revert")
def revert_template_clone(job_id: str):
    """Undo the last refinement revision on an active style clone job."""
    from backend.services.studio.templates import cloner

    try:
        return cloner.revert_clone_job(job_id)
    except UserFacingError as error:
        raise HTTPException(422, str(error)) from None


class TemplateCloneSaveRequest(BaseModel):
    name_zh: str | None = None
    name_en: str | None = None


@router.post("/templates/clone/{job_id}/save")
def save_template_clone(job_id: str, body: TemplateCloneSaveRequest):
    """Persist the cloned template into user_templates and return the refreshed catalog."""
    from backend.services.studio.templates import catalog, cloner

    try:
        saved = cloner.save_clone_job(job_id, name_zh=body.name_zh, name_en=body.name_en)
    except UserFacingError as error:
        raise HTTPException(422, str(error)) from None
    return {**saved, **catalog.list_template_items(include_remote=True)}


@router.get("/templates/clone/{job_id}/assets/{rel_path:path}")
def template_clone_asset(job_id: str, rel_path: str):
    """Serve temporary keyframes or 3s preview video for an active clone job."""
    from backend.services.studio.templates import cloner

    try:
        asset = cloner.resolve_clone_asset(job_id, rel_path)
    except UserFacingError:
        raise HTTPException(404, "预览文件不存在") from None
    media_type = {
        ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg",
        ".webp": "image/webp",
        ".mp4": "video/mp4",
        ".webm": "video/webm",
    }.get(asset.suffix.lower(), "application/octet-stream")
    return FileResponse(asset, media_type=media_type)


@router.get("/templates/{template_id}/export")
def export_template(template_id: str):
    """Export an installed template as a shareable .zip package."""
    from backend.services.studio.templates import cloner

    try:
        filename, payload = cloner.export_template_zip(template_id)
    except UserFacingError as error:
        raise HTTPException(404, str(error)) from None
    return Response(
        content=payload,
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/templates/{template_id}/export-pack")
def export_style_pack(template_id: str):
    """Export a cloned StyleDocument v2 template as a portable .autoclip-style.zip pack."""
    from backend.services.studio.templates import style_pack

    try:
        filename, payload = style_pack.export_style_pack(template_id)
    except style_pack.StylePackError as error:
        raise HTTPException(404, str(error)) from None
    return Response(
        content=payload,
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


class TemplateVarsUpdateRequest(BaseModel):
    vars: dict = Field(default_factory=dict)


@router.put("/templates/{template_id}/vars")
def update_template_vars(template_id: str, body: TemplateVarsUpdateRequest):
    """Save per-template brand variable overrides (accent_color, font_scale, depth_enabled, etc.)."""
    from backend.services.studio.templates import registry, user_vars

    loaded = registry.get_loaded(template_id)
    if loaded is None:
        raise HTTPException(404, f"未找到模板: {template_id}")
    merged = user_vars.write_user_vars(loaded.spec, body.vars)
    return {"template_id": template_id, "vars": merged}


@router.post("/templates/{template_id}/ensure")
def ensure_template(template_id: str):
    """Ensure a template is ready locally (auto-installs from remote catalog if needed)."""
    from backend.services.studio.templates import catalog, registry
    from backend.services.studio.templates.spec import is_valid_template_slug

    slug = (template_id or "").strip().lower()
    if not is_valid_template_slug(slug):
        raise HTTPException(422, f"无效的模板标识: {template_id}")

    try:
        existing = registry.get_loaded(slug)
    except registry.TemplateRegistryError:
        existing = None
    if existing is not None:
        return {
            "id": existing.spec.id,
            "status": "ready",
            "auto_installed": False,
            "name": {"zh": existing.spec.name.zh, "en": existing.spec.name.en},
        }

    # Check remote catalog; sync once if the requested slug is not yet cached.
    remote_entry = catalog.get_remote_entry(slug)
    if remote_entry is None:
        try:
            catalog.sync_catalog(force=False)
        except catalog.TemplateCatalogError:
            pass
        remote_entry = catalog.get_remote_entry(slug)

    if remote_entry is None:
        raise HTTPException(404, f"未找到模板: {slug}")

    try:
        installed = catalog.install_remote_template(slug)
    except catalog.TemplateCatalogLockedError as error:
        raise HTTPException(409, {"detail": str(error), "error_code": "file_locked"}) from None
    except catalog.TemplateCatalogError as error:
        raise HTTPException(422, str(error)) from None

    return {
        "id": installed.spec.id,
        "status": "installed",
        "auto_installed": True,
        "name": {"zh": installed.spec.name.zh, "en": installed.spec.name.en},
    }


@router.post("/templates/{template_id}/install")
def install_template(template_id: str):
    """Download, verify SHA-256 + security contract, and hot-install a remote template."""
    from backend.services.studio.templates import catalog

    try:
        installed = catalog.install_remote_template(template_id)
    except catalog.TemplateCatalogLockedError as error:
        raise HTTPException(409, {"detail": str(error), "error_code": "file_locked"}) from None
    except catalog.TemplateCatalogError as error:
        raise HTTPException(422, str(error)) from None
    return {
        "installed": installed.spec.id,
        "version": installed.spec.effective_meta().package_version,
        **catalog.list_template_items(include_remote=True),
    }


@router.delete("/templates/{template_id}")
def uninstall_template(template_id: str):
    """Remove a user-installed template (built-in templates cannot be removed)."""
    from backend.services.studio.templates import catalog

    try:
        catalog.uninstall_template(template_id)
    except catalog.TemplateCatalogError as error:
        raise HTTPException(404, str(error)) from None
    return {"removed": template_id, **catalog.list_template_items(include_remote=True)}


@router.get("/templates/{template_id}/assets/{filename}")
def template_preview_asset(template_id: str, filename: str):
    """Serve local or cached remote preview poster/video with proper media_type and byte-range support."""
    from backend.services.studio.templates import catalog

    asset = catalog.resolve_or_fetch_preview_asset(template_id, filename)
    if asset is None:
        raise HTTPException(404, "模板预览资源不存在")
    media_type = {
        "poster.webp": "image/webp",
        "preview.mp4": "video/mp4",
        "preview.webm": "video/webm",
    }.get(filename, "application/octet-stream")
    return FileResponse(
        asset,
        media_type=media_type,
        headers={
            "Cache-Control": "public, max-age=86400",
            "Accept-Ranges": "bytes",
        },
    )
