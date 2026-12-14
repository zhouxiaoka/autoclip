"""Async clone job lifecycle, refinement, undo, atomic save, and asset resolution for template cloner."""
from __future__ import annotations

import errno
import threading
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Any, Literal

from backend.core.failure_codes import UserFacingError

from .style_document import SOURCE_FILE, StyleDocument


def _cl():
    from backend.services.studio.templates import cloner as m
    return m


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
    state: dict[str, Any] = {
        'job_id': job_id,
        'status': 'running',
        'step': 'extract',
        'error': None,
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
            bp = source.blueprint() if source else cl.infer_blueprint(
                frames=frames, reference_video=vid_path, prompt_hint=prompt_hint, depth_mode=depth_mode, vision_caller=vision_caller,
            )
            tid = cl.make_unique_slug(bp.name_en)

            with cl._jobs_lock:
                state['fit_error'] = bp.fit_error
                state['step'] = 'render'
                state['template_id'] = tid
                state['revisions'] = [StyleDocument.from_blueprint(bp)]
                state['revision'] = 1

            tpl_dir = cl.synthesize_template_dir(tid, bp, jdir / 'tpl' / tid)
            cl.registry.load_folder(tpl_dir)
            if render_preview:
                src_vid = Path(state['preview_source']) if state.get('preview_source') else None
                cl.render_clone_preview(tpl_dir, tid, lang='zh', source_video=src_vid)
                cl.render_clone_preview(tpl_dir, tid, lang='en', source_video=src_vid)

            with cl._jobs_lock:
                state['status'] = 'ready'
                state['step'] = 'ready'
                state['preview_zh_url'] = f'/api/v1/studio/templates/clone/{job_id}/assets/tpl/{tid}/preview/preview.mp4?r=1'
                state['preview_en_url'] = f'/api/v1/studio/templates/clone/{job_id}/assets/tpl/{tid}/preview/preview_en.mp4?r=1'
                state['poster_url'] = f'/api/v1/studio/templates/clone/{job_id}/assets/tpl/{tid}/preview/poster.webp?r=1'
        except UserFacingError as exc:
            cl.logger.warning('Template clone job %s failed (user-facing): %s', job_id, exc)
            with cl._jobs_lock:
                state['status'] = 'failed'
                state['error'] = str(exc)
        except cl.subprocess.TimeoutExpired:
            cl.logger.warning('Template clone job %s timed out', job_id)
            with cl._jobs_lock:
                state['status'] = 'failed'
                state['error'] = '模板克隆渲染超时，请换一条较短的参考视频重试'
        except OSError as exc:
            if getattr(exc, 'errno', None) in {errno.ENOSPC, errno.EDQUOT, errno.EROFS} or getattr(exc, 'winerror', None) in {112, 39}:
                cl.logger.warning('Template clone job %s failed (disk full): %s', job_id, exc)
                with cl._jobs_lock:
                    state['status'] = 'failed'
                    state['error'] = '磁盘空间不足，请清理硬盘空间后重试'
            else:
                cl.logger.exception('Template clone job %s failed (oserror)', job_id)
                with cl._jobs_lock:
                    state['status'] = 'failed'
                    state['error'] = str(exc)
        except Exception as exc:
            cl.logger.exception('Template clone job %s failed', job_id)
            with cl._jobs_lock:
                state['status'] = 'failed'
                state['error'] = str(exc)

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
        current = st['revisions'][-1].blueprint()
        tid = st['template_id']

    updated = current
    if variable_overrides:
        patch: dict[str, Any] = {}
        for k in ('accent_color', 'font_scale', 'depth_enabled', 'grain_enabled', 'emoji_policy', 'name_zh', 'name_en'):
            if k in variable_overrides and variable_overrides[k] is not None:
                patch[k] = variable_overrides[k]
        if patch:
            try:
                updated = StyleDocument.from_blueprint(updated).apply(patch).blueprint()
            except (ValueError, KeyError, TypeError) as exc:
                raise UserFacingError('模板变量格式无效') from exc
    if instruction.strip():
        updated = cl.refine_blueprint_with_instruction(updated, instruction, vision_caller=vision_caller)

    jdir = cl._job_dir(job_id)
    tpl_dir = cl.synthesize_template_dir(tid, updated, jdir / 'tpl' / tid)
    cl.registry.load_folder(tpl_dir)
    if render_preview:
        src_vid = Path(st['preview_source']) if st.get('preview_source') else None
        cl.render_clone_preview(tpl_dir, tid, lang='zh', source_video=src_vid)
        cl.render_clone_preview(tpl_dir, tid, lang='en', source_video=src_vid)

    with cl._jobs_lock:
        st['revisions'].append(StyleDocument.from_blueprint(updated))
        st['revision'] = len(st['revisions'])
        rev = st['revision']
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
        prev = expected_doc.blueprint()
        tid = st['template_id']

    jdir = cl._job_dir(job_id)
    tpl_dir = cl.synthesize_template_dir(tid, prev, jdir / 'tpl' / tid)
    cl.registry.load_folder(tpl_dir)
    if render_preview:
        cl.render_clone_preview(tpl_dir, tid, lang='zh')
        cl.render_clone_preview(tpl_dir, tid, lang='en')

    with cl._jobs_lock:
        cur_st = cl._jobs.get(job_id)
        revs = (cur_st or {}).get('revisions') or []
        if len(revs) != expected_len or len(revs) <= 1 or revs[-2] is not expected_doc:
            raise UserFacingError('版本历史已变更，请重试撤销')
        revs.pop()
        cur_st['revision'] = len(revs)
        rev = cur_st['revision']
        cur_st['preview_zh_url'] = f'/api/v1/studio/templates/clone/{job_id}/assets/tpl/{tid}/preview/preview.mp4?r={rev}'
        cur_st['preview_en_url'] = f'/api/v1/studio/templates/clone/{job_id}/assets/tpl/{tid}/preview/preview_en.mp4?r={rev}'
        cur_st['poster_url'] = f'/api/v1/studio/templates/clone/{job_id}/assets/tpl/{tid}/preview/poster.webp?r={rev}'
    return cl.get_clone_job(job_id)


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
        bp = st['revisions'][-1].blueprint()
        tid = st['template_id']

    if name_zh and name_zh.strip():
        bp = bp.model_copy(update={'name_zh': name_zh.strip()[:24]})
    if name_en and name_en.strip():
        bp = bp.model_copy(update={'name_en': name_en.strip()[:28]})

    jdir = cl._job_dir(job_id)
    src_tpl = jdir / 'tpl' / tid
    # synthesize_template_dir refreshes source files in place and preserves src_tpl/preview.
    cl.synthesize_template_dir(tid, bp, src_tpl)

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
        cl.os.rename(stage_dir, final_dir)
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
