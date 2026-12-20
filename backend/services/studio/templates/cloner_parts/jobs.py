"""Async clone job lifecycle, refinement, undo, atomic save, and asset resolution for template cloner."""
from __future__ import annotations

import errno
import threading
import time
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Any, Literal

from backend.core.failure_codes import UserFacingError

from .style_document import SOURCE_FILE, StyleDocument


def _cl():
    from backend.services.studio.templates import cloner as m
    return m


_CLONE_TO_STUDIO_CODE: dict[str, str] = {
    'vision_unsupported': 'validation',
    'preview_missing_runtime': 'missing_resource',
    'preview_downgraded': 'unexpected',
    'preview_encode_failed': 'frame_extract_failed',
    'vision_failed': 'provider_error',
    'llm_not_configured': 'llm_not_configured',
    'disk_full': 'disk',
    'disk': 'disk',
    'timeout': 'timeout',
    'download_failed': 'source_blocked',
    'extract_failed': 'frame_extract_failed',
    'invalid_response': 'invalid_response',
    'authentication': 'authentication',
    'rate_limited': 'rate_limited',
    'provider_error': 'provider_error',
    'unexpected': 'unexpected',
}

_SENTRY_SKIP_CLONE_CODES = frozenset({
    'vision_unsupported',
    'llm_not_configured',
    'disk_full',
    'disk',
    'download_failed',
    'authentication',
    'rate_limited',
})

_VISUAL_FALLBACK_ELIGIBLE_CODES = frozenset({
    'vision_failed',
    'vision_unsupported',
    'timeout',
    'rate_limited',
    'provider_error',
    'invalid_response',
    'llm_not_configured',
    'authentication',
    'llm_auth_invalid',
    'insufficient_quota',
})


def _classify_clone_codes(exc: Exception, *, step: str, explicit_clone_code: str | None = None) -> tuple[str, str]:
    """Return (studio_error_code, clone_error_code) enums safe for PostHog & Sentry."""
    from backend.core.sentry_setup import STUDIO_ERROR_CODES, studio_error_code

    raw_code = explicit_clone_code or getattr(exc, 'code', None)
    if isinstance(raw_code, str) and raw_code in _CLONE_TO_STUDIO_CODE:
        clone_code = raw_code
        studio_code = _CLONE_TO_STUDIO_CODE[raw_code]
        return studio_code, clone_code

    studio_code = studio_error_code(exc)
    if isinstance(raw_code, str) and raw_code in STUDIO_ERROR_CODES:
        studio_code = raw_code

    if studio_code in _CLONE_TO_STUDIO_CODE:
        return studio_code, studio_code
    if studio_code in {'llm_auth_invalid'}:
        return studio_code, 'authentication'
    if studio_code in {'source_blocked', 'source_not_found', 'source_unsupported'}:
        return studio_code, 'download_failed'
    if studio_code == 'frame_extract_failed':
        return studio_code, 'extract_failed'
    if step == 'analyze':
        return studio_code, 'vision_failed'
    return studio_code, 'unexpected'


def _capture_clone_exception(
    exc: Exception,
    *,
    step: str,
    source_kind: str,
    error_code: str,
    clone_error_code: str,
) -> None:
    """Report template clone failures to Sentry with structured tags (no PII/URLs)."""
    if clone_error_code in _SENTRY_SKIP_CLONE_CODES:
        return
    try:
        from backend.core import sentry_setup

        if not sentry_setup._initialized or not sentry_setup.crash_reports_enabled():
            return
        import sentry_sdk

        with sentry_sdk.new_scope() as scope:
            scope.set_tag('area', 'template_clone')
            scope.set_tag('phase', f'template_clone_{step}')
            scope.set_tag('clone_step', step)
            scope.set_tag('clone_source_kind', source_kind)
            scope.set_tag('error_code', error_code)
            scope.set_tag('clone_error_code', clone_error_code)
            sentry_sdk.capture_exception(exc)
    except Exception:
        pass


def _render_preview_pair(cl, tpl_dir: Path, tid: str, *, src_vid: Path | None, job_id: str, rev: int) -> tuple[str, str, str | None]:
    """Render zh preview (required) and en preview (best-effort) so optional codec/lang hiccups don't abort."""
    zh_res = cl.render_clone_preview(tpl_dir, tid, lang='zh', source_video=src_vid) or {}
    zh_url = f'/api/v1/studio/templates/clone/{job_id}/assets/tpl/{tid}/preview/preview.mp4?r={rev}'
    en_url = zh_url
    try:
        cl.render_clone_preview(tpl_dir, tid, lang='en', source_video=src_vid)
        en_url = f'/api/v1/studio/templates/clone/{job_id}/assets/tpl/{tid}/preview/preview_en.mp4?r={rev}'
    except Exception as en_exc:
        cl.logger.warning('Template clone job %s secondary en preview failed (falling back to zh): %s', job_id, en_exc)
    poster_path = zh_res.get('poster') if isinstance(zh_res, dict) else None
    has_poster = bool(poster_path and Path(poster_path).is_file()) or (tpl_dir / 'preview' / 'poster.webp').is_file()
    poster_url = f'/api/v1/studio/templates/clone/{job_id}/assets/tpl/{tid}/preview/poster.webp?r={rev}' if has_poster else None
    return zh_url, en_url, poster_url


def _job_dir(job_id: str) -> Path:
    return _cl().clone_jobs_root() / job_id


def start_clone_job(
    *,
    reference_url: str = '',
    reference_file: Path | None = None,
    preview_file: Path | None = None,
    prompt_hint: str = '',
    depth_mode: Literal['auto', 'on', 'off'] = 'auto',
    render_preview: bool = True,
    vision_caller: Callable[..., dict] | None = None,
    sync_run: bool = False,
    source: StyleDocument | None = None,
) -> dict[str, Any]:
    cl = _cl()
    job_id = uuid.uuid4().hex[:12]
    jdir = cl._job_dir(job_id)
    jdir.mkdir(parents=True, exist_ok=True)
    source_kind = (
        'copy'
        if source is not None
        else 'file'
        if reference_file is not None
        else 'link'
        if reference_url.strip()
        else 'none'
    )
    state: dict[str, Any] = {
        'job_id': job_id,
        'status': 'running',
        'step': 'extract',
        'source_kind': source_kind,
        'error': None,
        'error_code': None,
        'clone_error_code': None,
        'extraction_mode': 'copy' if source is not None else 'vision_llm',
        'frames': [],
        'revisions': [],
        'revision': 0,
        'template_id': None,
        'preview_source': str(preview_file) if (preview_file and preview_file.is_file()) else None,
        'preview_zh_url': None,
        'preview_en_url': None,
        'poster_url': None,
        'created_at': cl.time.time(),
    }
    with cl._jobs_lock:
        cl._jobs[job_id] = state

    def _fail(exc: Exception, *, message: str | None = None, explicit_clone_code: str | None = None) -> None:
        with cl._jobs_lock:
            step = str(state.get('step') or 'extract')
            studio_code, clone_code = _classify_clone_codes(exc, step=step, explicit_clone_code=explicit_clone_code)
            state['status'] = 'failed'
            state['error'] = message if message is not None else str(exc)
            state['error_code'] = studio_code
            state['clone_error_code'] = clone_code
        _capture_clone_exception(
            exc,
            step=step,
            source_kind=source_kind,
            error_code=studio_code,
            clone_error_code=clone_code,
        )

    def _run():
        try:
            frames: list[Path] = []
            vid_path = reference_file
            if not vid_path and reference_url.strip():
                vid_path = cl.download_reference_url(reference_url.strip(), jdir / 'ref')
            if vid_path and vid_path.is_file():
                frames = cl.extract_reference_frames(vid_path, jdir / 'frames', count=6)
                with cl._jobs_lock:
                    state['frames'] = [f'/api/v1/studio/templates/clone/{job_id}/assets/frames/{p.name}' for p in frames]

            with cl._jobs_lock:
                state['step'] = 'analyze'
            fit_error = None
            extraction_mode = 'copy' if source is not None else 'vision_llm'
            if source is not None:
                doc = source
            else:
                try:
                    inferred = cl.infer_blueprint(
                        frames=frames, reference_video=vid_path, prompt_hint=prompt_hint, depth_mode=depth_mode, vision_caller=vision_caller,
                    )
                except Exception as vision_exc:
                    _, v_clone_code = _classify_clone_codes(vision_exc, step='analyze')
                    can_visual_fallback = bool(frames) and (
                        v_clone_code in _VISUAL_FALLBACK_ELIGIBLE_CODES
                        or isinstance(vision_exc, (TimeoutError, ValueError))
                    )
                    if not can_visual_fallback:
                        raise
                    cl.logger.warning(
                        'Template clone job %s vision analysis failed (%s/%s); degrading to local visual_rule_fallback',
                        job_id, type(vision_exc).__name__, v_clone_code,
                    )
                    inferred = cl.infer_blueprint_from_visual_rules(
                        frames=frames, prompt_hint=prompt_hint, depth_mode=depth_mode,
                    )
                    extraction_mode = 'visual_rule_fallback'
                fit_error = inferred.fit_error
                doc = StyleDocument.from_blueprint(inferred)
            tid = cl.make_unique_slug(doc.settings.name_en)

            with cl._jobs_lock:
                state['fit_error'] = fit_error
                state['extraction_mode'] = extraction_mode
                state['step'] = 'render'
                state['template_id'] = tid
                state['revisions'] = [doc]
                state['revision'] = 1

            tpl_dir = cl.synthesize_template_dir(tid, doc, jdir / 'tpl' / tid)
            cl.registry.load_folder(tpl_dir)
            zh_url = f'/api/v1/studio/templates/clone/{job_id}/assets/tpl/{tid}/preview/preview.mp4?r=1'
            en_url = f'/api/v1/studio/templates/clone/{job_id}/assets/tpl/{tid}/preview/preview_en.mp4?r=1'
            poster_url: str | None = f'/api/v1/studio/templates/clone/{job_id}/assets/tpl/{tid}/preview/poster.webp?r=1'
            if render_preview:
                src_vid = Path(state['preview_source']) if state.get('preview_source') else None
                zh_url, en_url, poster_url = _render_preview_pair(cl, tpl_dir, tid, src_vid=src_vid, job_id=job_id, rev=1)

            with cl._jobs_lock:
                state['status'] = 'ready'
                state['step'] = 'ready'
                state['preview_zh_url'] = zh_url
                state['preview_en_url'] = en_url
                state['poster_url'] = poster_url
        except UserFacingError as exc:
            cl.logger.warning('Template clone job %s failed (user-facing): %s', job_id, exc)
            _fail(exc)
        except cl.subprocess.TimeoutExpired as exc:
            cl.logger.warning('Template clone job %s timed out', job_id)
            _fail(exc, message='模板克隆渲染超时，请换一条较短的参考视频重试', explicit_clone_code='timeout')
        except OSError as exc:
            if getattr(exc, 'errno', None) in {errno.ENOSPC, errno.EDQUOT, errno.EROFS} or getattr(exc, 'winerror', None) in {112, 39}:
                cl.logger.warning('Template clone job %s failed (disk full): %s', job_id, exc)
                _fail(exc, message='磁盘空间不足，请清理硬盘空间后重试', explicit_clone_code='disk_full')
            else:
                cl.logger.exception('Template clone job %s failed (oserror)', job_id)
                _fail(exc)
        except Exception as exc:
            cl.logger.exception('Template clone job %s failed', job_id)
            _fail(exc)

    if sync_run:
        _run()
    else:
        threading.Thread(target=_run, daemon=True, name=f'tpl-clone-{job_id}').start()
    return cl.get_clone_job(job_id)


def reopen_clone_job(template_id: str, *, render_preview: bool = True, sync_run: bool = False):
    """Start a new editable copy from a local source, never evaluate installed JavaScript."""
    from ..spec import is_valid_template_slug

    root = _cl().registry.user_templates_root().resolve()
    path = root / template_id / SOURCE_FILE
    if not is_valid_template_slug(template_id) or path.parent.is_symlink() or path.is_symlink():
        raise UserFacingError('模板标识无效')
    try:
        if not path.is_file() or path.stat().st_size > 65536:
            raise ValueError
        source = StyleDocument.model_validate_json(path.read_bytes())
    except (ValueError, OSError) as exc:
        raise UserFacingError('模板缺少可编辑源文件或版本不受支持') from exc
    return start_clone_job(source=source, render_preview=render_preview, sync_run=sync_run)


def get_clone_job(job_id: str) -> dict[str, Any]:
    cl = _cl()
    with cl._jobs_lock:
        st = cl._jobs.get(job_id)
        if not st:
            raise UserFacingError('未找到该克隆任务，可能已过期')
        revisions = st['revisions']
        result = {k: v for k, v in st.items() if k != 'revisions'}
        result['blueprint'] = revisions[-1].blueprint().model_dump(mode='json') if revisions else None
        result['can_undo'] = len(revisions) > 1
        return result


def refine_clone_job(
    job_id: str,
    *,
    variable_overrides: dict[str, Any] | None = None,
    instruction: str = '',
    render_preview: bool = True,
    vision_caller: Callable[..., dict] | None = None,
) -> dict[str, Any]:
    cl = _cl()
    with cl._jobs_lock:
        st = cl._jobs.get(job_id)
        if not st or not st.get('revisions'):
            raise UserFacingError('克隆任务尚未就绪')
        current_doc = st['revisions'][-1]
        tid = st['template_id']

    updated_doc = current_doc
    if variable_overrides:
        patch: dict[str, Any] = {}
        for k in ('accent_color', 'font_scale', 'depth_enabled', 'grain_enabled', 'emoji_policy', 'name_zh', 'name_en'):
            if k in variable_overrides and variable_overrides[k] is not None:
                patch[k] = variable_overrides[k]
        if patch:
            try:
                updated_doc = updated_doc.apply(patch)
            except (ValueError, KeyError, TypeError) as exc:
                raise UserFacingError('模板变量格式无效') from exc
    if instruction.strip():
        refined_bp = cl.refine_blueprint_with_instruction(updated_doc.blueprint(), instruction, vision_caller=vision_caller)
        updated_doc = StyleDocument.from_blueprint(refined_bp)

    jdir = cl._job_dir(job_id)
    tpl_dir = cl.synthesize_template_dir(tid, updated_doc, jdir / 'tpl' / tid)
    cl.registry.load_folder(tpl_dir)
    rendered_urls: tuple[str, str, str | None] | None = None
    if render_preview:
        src_vid = Path(st['preview_source']) if st.get('preview_source') else None
        rendered_urls = _render_preview_pair(cl, tpl_dir, tid, src_vid=src_vid, job_id=job_id, rev=len(st.get('revisions') or []) + 1)

    with cl._jobs_lock:
        st['revisions'].append(updated_doc)
        st['revision'] = len(st['revisions'])
        rev = st['revision']
        if rendered_urls is not None:
            zh_url, en_url, poster_url = rendered_urls
            st['preview_zh_url'] = zh_url.split('?')[0] + f'?r={rev}'
            st['preview_en_url'] = en_url.split('?')[0] + f'?r={rev}'
            st['poster_url'] = (poster_url.split('?')[0] + f'?r={rev}') if poster_url else None
        else:
            st['preview_zh_url'] = f'/api/v1/studio/templates/clone/{job_id}/assets/tpl/{tid}/preview/preview.mp4?r={rev}'
            st['preview_en_url'] = f'/api/v1/studio/templates/clone/{job_id}/assets/tpl/{tid}/preview/preview_en.mp4?r={rev}'
            st['poster_url'] = f'/api/v1/studio/templates/clone/{job_id}/assets/tpl/{tid}/preview/poster.webp?r={rev}'
    return cl.get_clone_job(job_id)


def revert_clone_job(job_id: str, *, render_preview: bool = True) -> dict[str, Any]:
    cl = _cl()
    with cl._jobs_lock:
        st = cl._jobs.get(job_id)
        if not st or len(st.get('revisions') or []) <= 1:
            raise UserFacingError('没有可撤销的上一版本')
        expected_len = len(st['revisions'])
        expected_doc = st['revisions'][-2]
        tid = st['template_id']

    jdir = cl._job_dir(job_id)
    tpl_dir = cl.synthesize_template_dir(tid, expected_doc, jdir / 'tpl' / tid)
    cl.registry.load_folder(tpl_dir)
    rendered_urls: tuple[str, str, str | None] | None = None
    if render_preview:
        rendered_urls = _render_preview_pair(cl, tpl_dir, tid, src_vid=None, job_id=job_id, rev=max(1, expected_len - 1))

    with cl._jobs_lock:
        cur_st = cl._jobs.get(job_id)
        revs = (cur_st or {}).get('revisions') or []
        if len(revs) != expected_len or len(revs) <= 1 or revs[-2] is not expected_doc:
            raise UserFacingError('版本历史已变更，请重试撤销')
        revs.pop()
        cur_st['revision'] = len(revs)
        rev = cur_st['revision']
        if rendered_urls is not None:
            zh_url, en_url, poster_url = rendered_urls
            cur_st['preview_zh_url'] = zh_url.split('?')[0] + f'?r={rev}'
            cur_st['preview_en_url'] = en_url.split('?')[0] + f'?r={rev}'
            cur_st['poster_url'] = (poster_url.split('?')[0] + f'?r={rev}') if poster_url else None
        else:
            cur_st['preview_zh_url'] = f'/api/v1/studio/templates/clone/{job_id}/assets/tpl/{tid}/preview/preview.mp4?r={rev}'
            cur_st['preview_en_url'] = f'/api/v1/studio/templates/clone/{job_id}/assets/tpl/{tid}/preview/preview_en.mp4?r={rev}'
            cur_st['poster_url'] = f'/api/v1/studio/templates/clone/{job_id}/assets/tpl/{tid}/preview/poster.webp?r={rev}'
    return cl.get_clone_job(job_id)


_WIN_LOCK_RETRY_DELAYS = (0.1, 0.2, 0.4, 0.8, 1.6)
_WIN_LOCK_ERRNOS = (5, 32, 33)


def _is_win_lock_error(exc: OSError) -> bool:
    if isinstance(exc, PermissionError):
        return True
    return getattr(exc, 'winerror', None) in _WIN_LOCK_ERRNOS


def _rename_with_win_lock_retry(cl, src: Path, dst: Path) -> None:
    """Retry directory publish on transient Windows Defender / indexer locks (WinError 5/32/33)."""
    for attempt in range(len(_WIN_LOCK_RETRY_DELAYS) + 1):
        try:
            cl.os.rename(src, dst)
            return
        except OSError as exc:
            if not _is_win_lock_error(exc):
                raise
            if attempt == len(_WIN_LOCK_RETRY_DELAYS):
                raise UserFacingError('模板目录正被系统占用，请稍后再试', code='disk') from exc
            time.sleep(_WIN_LOCK_RETRY_DELAYS[attempt])


def save_clone_job(
    job_id: str,
    *,
    name_zh: str | None = None,
    name_en: str | None = None,
    user_root: Path | None = None,
) -> dict[str, Any]:
    cl = _cl()
    with cl._jobs_lock:
        st = cl._jobs.get(job_id)
        if not st or st.get('status') != 'ready' or not st.get('revisions'):
            raise UserFacingError('克隆任务尚未就绪，无法保存')
        doc = st['revisions'][-1]
        tid = st['template_id']

    name_patch: dict[str, str] = {}
    if name_zh and name_zh.strip():
        name_patch['name_zh'] = name_zh.strip()[:24]
    if name_en and name_en.strip():
        name_patch['name_en'] = name_en.strip()[:28]
    if name_patch:
        doc = doc.apply(name_patch)

    jdir = cl._job_dir(job_id)
    src_tpl = jdir / 'tpl' / tid
    # synthesize_template_dir refreshes source files in place and preserves src_tpl/preview.
    cl.synthesize_template_dir(tid, doc, src_tpl)

    spec = cl.registry.load_folder(src_tpl)
    target_root = user_root if user_root is not None else cl.registry.user_templates_root()
    target_root.mkdir(parents=True, exist_ok=True)
    final_dir = target_root / tid
    if final_dir.exists():
        raise UserFacingError('模板已存在，请重新创建副本')
    stage_dir = target_root / f'.{tid}.staging-{uuid.uuid4().hex[:8]}'
    try:
        cl.shutil.copytree(src_tpl, stage_dir)
        # Remove secondary _en previews from final installed folder
        for extra in ('preview_en.mp4', 'preview_en.webm', 'poster_en.webp'):
            (stage_dir / 'preview' / extra).unlink(missing_ok=True)
        if final_dir.exists():
            raise FileExistsError(final_dir)
        _rename_with_win_lock_retry(cl, stage_dir, final_dir)
    except FileExistsError as exc:
        cl.shutil.rmtree(stage_dir, ignore_errors=True)
        raise UserFacingError('模板已存在，请重新创建副本') from exc
    except Exception:
        cl.shutil.rmtree(stage_dir, ignore_errors=True)
        raise

    cl.shutil.rmtree(jdir, ignore_errors=True)
    with cl._jobs_lock:
        cl._jobs.pop(job_id, None)
    return {'installed': spec.id, 'version': spec.effective_meta().package_version}


def resolve_clone_asset(job_id: str, rel_path: str) -> Path:
    cl = _cl()
    base = cl._job_dir(job_id).resolve()
    target = (base / rel_path).resolve()
    if not target.is_relative_to(base) or not target.is_file():
        raise UserFacingError('预览文件不存在')
    return target
