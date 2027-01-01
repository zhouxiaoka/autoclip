"""FFmpeg / HTML overlay encoding, fallback ladder, concat, loudnorm, outro, and atomic delivery."""
from __future__ import annotations

import errno
import math
import subprocess
import time
from pathlib import Path

from backend.core.failure_codes import UserFacingError
from backend.services.studio.render_parts.preflight_and_probe import check_remix_duration
from backend.services.studio.source_health import (
    disk_full_error,
    probe_has_video_stream,
    source_file_missing_or_empty,
    stderr_indicates_unreadable_source,
    unreadable_source_error,
)
from backend.utils.ffmpeg_utils import get_ffprobe_path as _default_ffprobe_path


def _r():
    from backend.services.studio import render as m
    return m


def _is_disk_full_error(exc: BaseException) -> bool:
    if isinstance(exc, OSError):
        if getattr(exc, 'errno', None) in {errno.ENOSPC, errno.EDQUOT, errno.EROFS}:
            return True
        if getattr(exc, 'winerror', None) in {112, 39}:
            return True
    stderr = getattr(exc, 'stderr', None)
    if isinstance(stderr, bytes):
        stderr = stderr.decode('utf-8', 'replace')
    if isinstance(stderr, str) and stderr and _r()._stderr_indicates_disk_full(stderr):
        return True
    return False


def _render_tier2_deterministic_fallback(
    *,
    project_id: str,
    video: Path,
    draft,
    folder: Path,
    partial: Path,
    w: int,
    h: int,
    target_fps: float,
    keep_audio: bool,
    warnings: list[str],
    reason: str,
    cause: Exception,
) -> None:
    """Tier 2 deterministic software render fallback when Tier 1 encode/concat fails.

    Forces pure software libx264 + yuv420p + CFR + genpts + normalized 48kHz stereo AAC
    directly from source scenes, honoring project_cancellation and surfacing disk-full
    immediately without masking real storage/cancellation errors.
    """
    r = _r()
    if isinstance(cause, (r.project_cancellation.ProjectDeleted, r.project_cancellation.JobStopped)):
        raise cause
    if _is_disk_full_error(cause):
        if isinstance(cause, OSError):
            raise cause
        raise OSError(errno.ENOSPC, '磁盘空间不足，无法写入渲染文件') from None
    r.project_cancellation.checkpoint(project_id)

    started = time.monotonic()
    sw = max(2, int(w) - (int(w) % 2))
    sh = max(2, int(h) - (int(h) % 2))
    cfr_fps = max(1, int(round(float(target_fps or 30))))
    safe_vf = (
        f'scale={sw}:{sh}:force_original_aspect_ratio=decrease,'
        f'pad={sw}:{sh}:(ow-iw)/2:(oh-ih)/2:black,setsar=1,format=yuv420p'
    )
    tier2_parts: list[Path] = []
    tier2_has_audio = bool(keep_audio)
    durations = [r.audio.scene_duration(scene) for scene in draft.scenes]

    def _run_t2(cmd: list[str], timeout_sec: float, progress_target: Path) -> subprocess.CompletedProcess:
        cmd_low, priority = r.render_limits.low_priority(cmd)
        return r.project_cancellation.run(
            cmd_low,
            capture_output=True,
            text=True,
            encoding='utf-8',
            errors='replace',
            stdin=subprocess.DEVNULL,
            timeout=timeout_sec,
            progress_path=progress_target,
            **priority,
        )

    try:
        partial.unlink(missing_ok=True)
    except OSError:
        pass

    try:
        for idx, (scene, dur) in enumerate(zip(draft.scenes, durations)):
            r.project_cancellation.checkpoint(project_id)
            part_path = folder / f'tier2_{idx}.mp4'
            base_cmd = [
                r.get_ffmpeg_path(), '-nostdin', '-v', 'error',
                '-fflags', '+genpts+discardcorrupt', '-err_detect', 'ignore_err',
                *r.render_limits.input_args(),
                '-ss', f'{scene.start:.3f}', '-i', str(video),
                '-t', f'{dur:.3f}',
                '-vf', safe_vf,
                '-c:v', 'libx264', '-preset', 'veryfast', '-crf', '23', '-pix_fmt', 'yuv420p',
                '-r', str(cfr_fps), '-fps_mode', 'cfr',
                *r.render_limits.output_args(),
            ]
            scene_timeout = max(300.0, dur * 25.0)
            if tier2_has_audio:
                audio_cmd = [
                    *base_cmd,
                    '-map', '0:v:0', '-map', '0:a:0?',
                    '-af', 'aresample=48000:async=1:first_pts=0',
                    '-c:a', 'aac', '-b:a', '160k', '-ar', '48000', '-ac', '2',
                    '-movflags', '+faststart', '-y', str(part_path),
                ]
                proc = _run_t2(audio_cmd, scene_timeout, part_path)
                if proc.returncode and r._stderr_indicates_disk_full(proc.stderr):
                    raise OSError(errno.ENOSPC, '磁盘空间不足，无法写入渲染文件')
                if proc.returncode:
                    tier2_has_audio = False
                    proc = _run_t2([*base_cmd, '-map', '0:v:0', '-an', '-movflags', '+faststart', '-y', str(part_path)], scene_timeout, part_path)
            else:
                proc = _run_t2([*base_cmd, '-map', '0:v:0', '-an', '-movflags', '+faststart', '-y', str(part_path)], scene_timeout, part_path)
            if proc.returncode:
                if r._stderr_indicates_disk_full(proc.stderr):
                    raise OSError(errno.ENOSPC, '磁盘空间不足，无法写入渲染文件')
                raise RuntimeError('Tier 2 scene encode failed: ' + (proc.stderr or '')[-400:])
            tier2_parts.append(part_path)

        total_dur = sum(durations)
        concat_timeout = max(240.0, total_dur * 4.0)
        if len(tier2_parts) == 1:
            remux_cmd = [
                r.get_ffmpeg_path(), '-nostdin', '-v', 'error',
                '-fflags', '+genpts',
                '-i', str(tier2_parts[0]),
                '-map', '0:v:0', '-c:v', 'copy',
                *(('-map', '0:a:0?', '-c:a', 'copy') if tier2_has_audio else ('-an',)),
                '-movflags', '+faststart', '-y', str(partial),
            ]
            proc = _run_t2(remux_cmd, concat_timeout, partial)
        else:
            from backend.services.studio.packaging_html import concat_quote
            t2_list = folder / 'tier2_parts.txt'
            t2_list.write_text(
                ''.join(f"file {concat_quote(p)}\nduration {d:.9f}\n" for p, d in zip(tier2_parts, durations)),
                encoding='utf-8',
            )
            concat_cmd = [
                r.get_ffmpeg_path(), '-nostdin', '-v', 'error',
                '-fflags', '+genpts',
                '-f', 'concat', '-safe', '0', '-i', str(t2_list),
                '-map', '0:v:0',
                '-c:v', 'libx264', '-preset', 'veryfast', '-crf', '23', '-pix_fmt', 'yuv420p',
                '-r', str(cfr_fps), '-fps_mode', 'cfr',
                *(('-map', '0:a:0?', '-af', 'aresample=48000:async=1:first_pts=0', '-c:a', 'aac', '-b:a', '160k', '-ar', '48000', '-ac', '2') if tier2_has_audio else ('-an',)),
                '-t', f'{total_dur:.3f}',
                '-movflags', '+faststart', '-y', str(partial),
            ]
            proc = _run_t2(concat_cmd, concat_timeout, partial)
        if proc.returncode:
            if r._stderr_indicates_disk_full(proc.stderr):
                raise OSError(errno.ENOSPC, '磁盘空间不足，无法写入渲染文件')
            raise RuntimeError('Tier 2 concat failed: ' + (proc.stderr or '')[-400:])
    except (r.project_cancellation.ProjectDeleted, r.project_cancellation.JobStopped):
        raise
    except OSError as os_err:
        if _is_disk_full_error(os_err):
            raise disk_full_error() from None
        r.logger.warning('Render fallback ladder tier=2 failed project=%s reason=%s err=%s', project_id, reason, type(os_err).__name__)
        if (
            source_file_missing_or_empty(video)
            or stderr_indicates_unreadable_source(str(os_err))
            or stderr_indicates_unreadable_source(getattr(cause, 'stderr', None) or str(cause))
            or not probe_has_video_stream(video, ffprobe_path=getattr(r, 'get_ffprobe_path', _default_ffprobe_path)())
        ):
            raise unreadable_source_error() from None
        raise cause from None
    except Exception as t2_err:  # noqa: BLE001 - preserve original Tier 1 classified error when Tier 2 also fails
        if _is_disk_full_error(t2_err) or _is_disk_full_error(cause):
            raise disk_full_error() from None
        r.logger.warning('Render fallback ladder tier=2 failed project=%s reason=%s err=%s', project_id, reason, type(t2_err).__name__)
        if (
            source_file_missing_or_empty(video)
            or stderr_indicates_unreadable_source(getattr(t2_err, 'stderr', None) or str(t2_err))
            or stderr_indicates_unreadable_source(getattr(cause, 'stderr', None) or str(cause))
            or not probe_has_video_stream(video, ffprobe_path=getattr(r, 'get_ffprobe_path', _default_ffprobe_path)())
        ):
            raise unreadable_source_error() from None
        raise cause from None

    elapsed = time.monotonic() - started
    r.logger.warning(
        'Render fallback ladder tier=2 succeeded project=%s reason=%s elapsed_s=%.2f scenes=%d',
        project_id,
        reason,
        elapsed,
        len(draft.scenes),
    )
    degrade_note = '复杂渲染失败，已自动降级为兼容模式成片'
    if degrade_note not in warnings:
        warnings.append(degrade_note)


def _encode_draft(
    project_id, video, draft, job_id, progress, info, w, h, warnings, keep_audio,
    entries, hook, font, *, brand_outro, html_template, html_fallback, features, safe_area,
    requested_template,
):
    """ffmpeg / HTML overlay wall clock. Paused from the clip-job model budget (P1 #8)."""
    r = _r()
    from backend.services import video_encoder
    r._check_render_disk_space(project_id, sum(r.audio.scene_duration(scene) for scene in draft.scenes))
    target_fps = video_encoder.resolve_target_fps(info.get('fps'))
    packaged = draft.packaging is not None
    overlay_path = None
    back_overlay_path = None
    matte_failed = False
    overlay_grade = ''
    overlay_spec = None
    overlay_root = None
    overlay_job = None
    effective_cp_overrides = draft.creator_pack
    if r.template_registry.is_html_template(html_template):
        from backend.services.studio import packaging_html
        from backend.services.studio.templates.registry import get_loaded
        try:
            loaded_overlay = get_loaded(html_template)
            overlay_spec = loaded_overlay.spec
            overlay_root = loaded_overlay.root
            if packaging_html.templates_requested(features) and not r._canvas_matches_frame(overlay_spec, w, h):
                overlay_spec = None
                overlay_job = packaging_html.OverlayJob(
                    None, 'classic', False, 'aspect_mismatch', 'none', 'skipped',
                    requested_template=html_template,
                )
            else:
                overlay_grade = overlay_spec.base.grade or ''
                overlay_packaging = draft.packaging
                layout_spec = overlay_spec.effective_caption_layout() if overlay_spec else None
                burns_header = bool(layout_spec and layout_spec.burn_cover_title)
                if overlay_packaging is None:
                    # Standalone / zero-key drafts have no LLM packaging. Feed timed captions
                    # AND draft title/hook fields so burn_cover_title templates (editorial_landscape
                    # lower-third, remote magazine/card headers) render their header slots cleanly.
                    from backend.services.studio.packaging import draft_lines
                    raw_title = (draft.title or '').strip()
                    raw_hook = (draft.hook or '').strip()
                    title_lines = [line.strip() for line in raw_title.splitlines() if line.strip()][:2]
                    if not title_lines and raw_hook:
                        title_lines = [line.strip() for line in raw_hook.splitlines() if line.strip()][:2]
                    deck_line = raw_hook if (burns_header and raw_hook and raw_hook != raw_title) else ''
                    overlay_packaging = {
                        'captions_enabled': draft.subtitles,
                        'audience_language': draft.language,
                        'cues': draft_lines(entries, [scene.model_dump() for scene in draft.scenes]),
                        'title': raw_title,
                        'title_lines': title_lines,
                        'hook': raw_hook,
                        'deck': deck_line,
                        'title_enabled': bool(title_lines or raw_hook),
                    }
                if burns_header:
                    raw_lines = (
                        overlay_packaging.get('title_lines')
                        if isinstance(overlay_packaging, dict)
                        else getattr(overlay_packaging, 'title_lines', None)
                    ) or []
                    has_header_title = any(str(line or '').strip() for line in raw_lines)
                    if not has_header_title:
                        warn_missing_title = (
                            f'模板 {html_template} 包含标题区，但当前方案未提供 title/hook，标题区已留空'
                        )
                        if warn_missing_title not in warnings:
                            warnings.append(warn_missing_title)
                effective_cp_overrides = draft.creator_pack
                if isinstance(effective_cp_overrides, dict) and effective_cp_overrides.get('camera_mode') == 'separate':
                    safe_cam = r._resolve_project_camera_path(project_id, effective_cp_overrides.get('camera_path'))
                    if safe_cam is not None:
                        effective_cp_overrides = {**effective_cp_overrides, 'camera_path': str(safe_cam)}
                    else:
                        effective_cp_overrides = {**effective_cp_overrides, 'camera_mode': 'none', 'camera_path': ''}
                if overlay_spec and overlay_spec.base.creator_pack is not None:
                    from backend.services.studio import creator_pack as cp_mod
                    cp_spec = overlay_spec.base.creator_pack
                    pack = cp_mod.load_pack(overlay_root or r.template_registry.resolve_dir(html_template))
                    clip_start = min((s.start for s in draft.scenes), default=0.0)
                    clip_end = max((s.end for s in draft.scenes), default=0.0)
                    effective_cp_overrides = cp_mod.resolve_auto_camera_overrides(
                        draft.creator_pack,
                        video,
                        layout_id=cp_spec.default_layout,
                        start=clip_start,
                        end=clip_end if clip_end > clip_start else None,
                        pack=pack,
                    )
                clip_dur = sum(r.audio.scene_duration(scene) for scene in draft.scenes)
                overlay_job = packaging_html.prepare_overlay(
                    project_id, html_template, overlay_packaging,
                    clip_dur,
                    features=features, safe_area=safe_area, scenes=draft.scenes,
                    creator_pack_overrides=effective_cp_overrides,
                    strip_caption_punctuation=draft.strip_caption_punctuation,
                    subtitle_mode=draft.subtitle_mode,
                    caption_appearance=draft.caption_appearance,
                    canvas_size=(w, h),
                )
                if (
                    overlay_job
                    and overlay_job.path
                    and overlay_spec
                    and overlay_spec.base.subject_layer
                    and overlay_spec.overlay.back_entry
                ):
                    try:
                        from backend.services.studio import subject_matte
                        if subject_matte.ensure_ready(wait_sec=30.0):
                            back_budget = min(60.0, max(20.0, float(clip_dur) * 1.5))
                            back_job = packaging_html.prepare_overlay(
                                project_id, html_template, overlay_packaging,
                                clip_dur,
                                features=features, safe_area=safe_area, scenes=draft.scenes,
                                creator_pack_overrides=effective_cp_overrides,
                                strip_caption_punctuation=draft.strip_caption_punctuation,
                                subtitle_mode=draft.subtitle_mode,
                                caption_appearance=draft.caption_appearance,
                                entry=overlay_spec.overlay.back_entry,
                                canvas_size=(w, h),
                                budget_override=back_budget,
                            )
                            if back_job and back_job.path:
                                back_overlay_path = back_job.path
                            else:
                                matte_failed = True
                        else:
                            matte_failed = True
                    except (r.project_cancellation.ProjectDeleted, r.project_cancellation.JobStopped):
                        raise
                    except Exception as back_err:  # noqa: BLE001 - secondary back overlay failure degrades gracefully to 2-layer
                        matte_failed = True
                        r.logger.warning('Back depth overlay skipped (%s); keeping primary 2-layer HTML overlay', type(back_err).__name__)
        except (r.project_cancellation.ProjectDeleted, r.project_cancellation.JobStopped):
            raise
        except Exception as error:  # noqa: BLE001 - overlay capture/fill failure always degrades to classic
            from backend.core.job_budget import JobDurationExceeded
            if isinstance(error, JobDurationExceeded):
                raise
            packaging_html.report_overlay_failure(error)
            overlay_job = packaging_html.OverlayJob(None, 'classic', True, 'capture', 'capture', 'downgraded', requested_template=html_template)
        overlay_path = overlay_job.path if overlay_job else None
    elif html_fallback in ('rank', 'aspect_mismatch'):
        from backend.services.studio import packaging_html
        requested = requested_template if r.template_registry.is_html_template(requested_template) else 'classic'
        if html_fallback == 'aspect_mismatch' and not packaging_html.templates_requested(features):
            overlay_job = packaging_html.OverlayJob(None, 'classic', False, 'flag_off', 'none', 'completed', requested_template=requested)
        else:
            overlay_job = packaging_html.OverlayJob(None, 'classic', False, html_fallback, 'none', 'skipped', requested_template=requested)
    out_dir = r.directory(project_id) / 'output' / 'studio'
    if not r.directory(project_id).is_dir():
        raise r.project_cancellation.ProjectDeleted(project_id)
    out_dir.mkdir(parents=True, exist_ok=True)
    output = out_dir / f'{job_id}.mp4'
    partial = out_dir / f'{job_id}.part.mp4'
    ready = out_dir / f'{job_id}.ready.part.mp4'
    try:
        with r.tempfile.TemporaryDirectory(prefix='ac-studio-render-', ignore_cleanup_errors=True) as temp:
            folder = Path(temp)
            offsets = r._output_offsets(draft)
            clip_total = (offsets[-1] + r.audio.scene_duration(draft.scenes[-1])) if draft.scenes else 0.0
            overlay_retried = False
            tier2_used = False
            word_timing_loaded = False
            project_word_timing = None
            from backend.services.studio.packaging_html import HtmlRetry
            from backend.services.studio.packaging_plan import PackagingPlanResolver
            from backend.services.studio.motion_spec_v3 import motion_spec_v3_enabled as _motion_v3_enabled

            def _resolve_plan():
                try:
                    from backend.services import labs_settings as _labs
                    am_on = bool(_labs.is_automotion_enabled())
                except Exception:
                    am_on = False
                return PackagingPlanResolver.resolve(
                    html_template=html_template,
                    overlay_active=bool(overlay_path),
                    aspect=getattr(draft, 'aspect', 'portrait'),
                    subtitles_enabled=bool(getattr(draft, 'subtitles', True)),
                    motion_v3_enabled=bool(features and _motion_v3_enabled(features)),
                    automotion_enabled=am_on,
                    degraded_plain_render=bool(tier2_used),
                    template_motion_policy=getattr(overlay_spec, 'motion_policy', None) if overlay_spec else None,
                )

            is_speech_visual_promo_comic = (
                draft.origin == 'visual-promo'
                and draft.title_style == 'comic'
                and bool(draft.subtitles)
                and bool(entries)
                and int(getattr(draft, 'revision', 1) or 1) <= 1
                and not getattr(draft, 'parent_draft_id', None)
            )
            effective_hook = (
                ''
                if (
                    is_speech_visual_promo_comic
                    or (
                        hook
                        and draft.subtitles
                        and entries
                        and draft.scenes
                        and r.should_skip_duplicate_hook(hook, entries, draft.scenes[0].start)
                    )
                )
                else hook
            )
            packaging_plan = _resolve_plan()
            effective_layout_used = draft.layout
            while True:
                packaging_plan = _resolve_plan()
                parts = []
                try:
                    for i, scene in enumerate(draft.scenes):
                        duration = r.audio.scene_duration(scene)
                        srt = folder / f'{i}.srt'
                        body = r.slice_srt(
                            entries, scene.start, scene.end, r.subtitle_line_limit(w, h, draft.subtitle_style),
                            strip_caption_punctuation=draft.strip_caption_punctuation,
                            subtitle_mode=draft.subtitle_mode,
                        )
                        if body:
                            srt.write_text(body, encoding='utf-8')
                        title = folder / 'title.txt'
                        if effective_hook and i == 0:
                            title.write_text(r.format_plain_hook(effective_hook, w, h), encoding='utf-8')
                        spec = {'layout': draft.layout, 'w': w, 'h': h}
                        req = r.ExportRequest(project_id, draft.id, layout=draft.layout)
                        scene_overlay = overlay_path
                        scene_back_overlay = back_overlay_path if scene_overlay else None
                        scene_matte = None
                        camera_video = None
                        if scene_overlay:
                            from backend.services.studio import packaging_html
                            pack = None
                            if overlay_spec and overlay_spec.base.creator_pack is not None:
                                from backend.services.studio import creator_pack as cp_mod
                                from backend.services.studio.templates.registry import TemplateRegistryError
                                ov = effective_cp_overrides if isinstance(effective_cp_overrides, dict) else {}
                                cp_spec = overlay_spec.base.creator_pack
                                try:
                                    pack_root = overlay_root if (overlay_root and overlay_root.is_dir()) else r.template_registry.resolve_dir(html_template)
                                    pack = cp_mod.load_pack(pack_root)
                                except (TemplateRegistryError, OSError):
                                    pack = None
                            if pack is not None:
                                cam_mode = str(ov.get('camera_mode') or 'none')
                                raw_cam_path = ov.get('camera_path')
                                if cam_mode == 'separate':
                                    cand_cam = r._resolve_project_camera_path(project_id, raw_cam_path)
                                    if cand_cam is not None:
                                        camera_video = cand_cam
                                    else:
                                        cam_mode = 'none'
                                plan = cp_mod.resolve_render_plan(
                                    theme_id=str(ov.get('theme') or cp_spec.theme),
                                    layout_id=str(ov.get('layout') or cp_spec.default_layout),
                                    duration_frames=max(1, int(round(clip_total * 30))),
                                    events=ov.get('events'),
                                    camera_mode=cam_mode,
                                    camera_roi=ov.get('camera_roi'),
                                    camera_enabled=bool(ov.get('camera', True)),
                                    events_enabled=bool(ov.get('events_enabled', True)),
                                    reduced_motion=bool(ov.get('reduced_motion', False)),
                                    strength=float(ov.get('strength', 1.0)),
                                    pack=pack,
                                )
                                effective_crop_x = scene.crop_x if scene.crop_x is not None else draft.crop_x
                                picture, label = cp_mod.build_base_video_graph(
                                    plan, int(info.get('width') or 0), int(info.get('height') or 0),
                                    scene_start=scene.start, scene_end=scene.end, scene_offset=offsets[i],
                                    fps=target_fps,
                                    camera_input_index=2 if camera_video is not None else None,
                                    crop_x=effective_crop_x,
                                )
                            else:
                                picture, label = r._html_picture_filter(draft, scene, w, h, overlay_spec, info, i)
                            # Optional 3-layer local ONNX subject matte (behind-subject depth typography).
                            if overlay_spec and overlay_spec.base.subject_layer:
                                from backend.services.studio import subject_matte
                                matte_pic = picture
                                if draft.layout == 'crop':
                                    from backend.services.studio.framing import layout_filter
                                    matte_pic = matte_pic.replace(
                                        f'[0:v]scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h}[base]',
                                        layout_filter(scene, draft.crop_x, w, h),
                                    )
                                scene_matte = subject_matte.generate_scene_matte(
                                    video, start=scene.start, duration=duration,
                                    picture_filter=matte_pic, picture_label=label,
                                    fps=30, dest=folder / f'{i}_matte.mp4',
                                )
                                if scene_matte is None:
                                    # Graceful degradation: without matte, do not double-draw back overlay over face.
                                    scene_back_overlay = None
                                    matte_failed = True
                            next_in = 2 + int(camera_video is not None)
                            back_idx = None
                            if scene_back_overlay is not None:
                                back_idx = next_in
                                next_in += 1
                            matte_idx = None
                            if scene_matte is not None:
                                matte_idx = next_in
                                next_in += 1
                            # Street and editorial paint captions in the template safe zone.
                            # The cover owns the title; this overlay does not burn a headline.
                            tail, label = packaging_html.composite_tail(
                                label, 1, w, h, overlay_grade,
                                template=html_template or '', offset=offsets[i], total=clip_total,
                                back_overlay_index=back_idx, matte_index=matte_idx,
                                fps=target_fps,
                            )
                            built = (picture + ';' + tail, label)
                        elif packaged and packaging_plan.burn_classic_subtitles:
                            from backend.services.studio import packaging_html as _pkg_html, packaging_render
                            if not word_timing_loaded:
                                project_word_timing = _pkg_html.load_project_word_timing(project_id)
                                word_timing_loaded = True
                            ass_path = folder / f'{i}.ass'
                            ass_path.write_text(
                                packaging_render.scene_ass(
                                    draft.packaging, draft.scenes, i, word_timing=project_word_timing,
                                    layout=draft.layout, width=w, height=h,
                                    strip_caption_punctuation=draft.strip_caption_punctuation,
                                    subtitle_mode=draft.subtitle_mode,
                                    caption_appearance=draft.caption_appearance,
                                ),
                                encoding='utf-8',
                            )
                            built = packaging_render.scene_video_graph(draft, scene, i, ass_path, w, h)
                        else:
                            effective_layout = draft.layout
                            src_w = int(info.get('width') or 0)
                            src_h = int(info.get('height') or 0)
                            if int(info.get('rotation') or 0) % 180 == 90:
                                src_w, src_h = src_h, src_w
                            needs_canvas_reframe = (
                                draft.aspect in ('portrait', 'landscape')
                                and w > 0
                                and h > 0
                                and (src_w != w or src_h != h)
                            )
                            if effective_layout not in ('crop', 'blur', 'fit') and needs_canvas_reframe:
                                # Classic path with burned-in captions skips ASS (`burn_classic_subtitles=False`)
                                # and `publish_export._layout_filters` only knows crop/blur/fit (not `window`).
                                # Use `blur` on portrait (preserves full 16:9 frame + burned captions) and `fit`
                                # on landscape so we never silently pass through raw 1920x1080 on a 9:16 target.
                                effective_layout = 'blur' if h > w else 'fit'
                            elif (
                                effective_layout == 'crop'
                                and h > w
                                and needs_canvas_reframe
                                and (
                                    getattr(draft, 'preserve_full_frame', False)
                                    or bool(draft.packaging and draft.packaging.burned_captions)
                                )
                            ):
                                effective_layout = 'blur'
                            effective_layout_used = effective_layout
                            eff_spec = {**spec, 'layout': effective_layout}
                            eff_req = (
                                req
                                if effective_layout == req.layout
                                else r.ExportRequest(project_id, draft.id, layout=effective_layout)
                            )
                            built = r._build_filter(
                                eff_req, eff_spec,
                                srt if (body and packaging_plan.burn_classic_subtitles) else None,
                                title if effective_hook and i == 0 and draft.title_style == 'plain' else None,
                                font, draft.subtitle_style, title_size=r.plain_hook_fontsize(w, h),
                            )
                        clip_path = folder / f'{i}.mkv'
                        artwork = None
                        backdrop = None
                        hook_y = 0.12
                        if effective_hook and i == 0 and not scene_overlay:
                            from backend.services.studio.titles import safe_portrait_hook_y
                            hook_y = safe_portrait_hook_y(draft, scene, width=w, height=h, hook=effective_hook)
                        if scene_overlay:
                            pass
                        elif effective_hook and i == 0 and draft.title_style in r.title_art.STYLES:
                            artwork = folder / 'title-art.png'
                            title_opts = {**r.title_art.options_for(draft), 'y': hook_y}
                            artwork.write_bytes(r.title_art.png_bytes(effective_hook, draft.title_style, w, h, **title_opts))
                            if draft.title_style == 'frosted':
                                from backend.services.studio.title_materials import backdrop_png
                                backdrop = folder / 'backdrop.png'
                                backdrop.write_bytes(backdrop_png(effective_hook, draft.title_style, w, h, **title_opts))
                        cmd = [r.get_ffmpeg_path(), '-v', 'error', *r.render_limits.input_args(), '-ss', str(scene.start), '-i', str(video)]
                        if scene_overlay:
                            # Overlay is a sparse-VFR ffv1 movie. -noaccurate_seek keeps the hold
                            # frame active at offsets[i] instead of dropping it and jumping ahead;
                            # composite_tail trims negative pre-offset frames and resets PTS to 0.
                            ov_offset = max(0.0, offsets[i])
                            if ov_offset > 0:
                                cmd += ['-noaccurate_seek', '-ss', f'{ov_offset:.3f}', '-i', str(scene_overlay)]
                            else:
                                cmd += ['-i', str(scene_overlay)]
                            if camera_video is not None:
                                cmd += ['-ss', str(scene.start), '-i', str(camera_video)]
                            if scene_back_overlay is not None:
                                if ov_offset > 0:
                                    cmd += ['-noaccurate_seek', '-ss', f'{ov_offset:.3f}', '-i', str(scene_back_overlay)]
                                else:
                                    cmd += ['-i', str(scene_back_overlay)]
                            if scene_matte is not None:
                                cmd += ['-i', str(scene_matte)]
                        elif artwork:
                            cmd += ['-loop', '1', '-i', str(artwork)]
                        if backdrop:
                            cmd += ['-loop', '1', '-framerate', str(target_fps), '-i', str(backdrop)]
                        silence_input = (
                            1
                            + int(scene_overlay is not None)
                            + int(camera_video is not None)
                            + int(scene_back_overlay is not None)
                            + int(scene_matte is not None)
                            + int(artwork is not None)
                            + int(backdrop is not None)
                        )
                        if keep_audio:
                            cmd += ['-f', 'lavfi', '-i', 'anullsrc=channel_layout=stereo:sample_rate=48000']
                        cmd += ['-t', str(duration)]
                        graph = None
                        if built:
                            graph, last = built
                            graph = (
                                graph.replace(':reload=0', ':expansion=none:reload=0')
                                .replace(f'[fg]scale={w}:-2,setsar=1[fg2]', f'[fg]scale={w}:{h}:force_original_aspect_ratio=decrease,setsar=1[fg2]')
                                .replace(f'[fg]scale={w}:-2[fg2]', f'[fg]scale={w}:{h}:force_original_aspect_ratio=decrease[fg2]')
                            )
                            if draft.layout == 'crop':
                                from backend.services.studio.framing import layout_filter
                                lf = layout_filter(scene, draft.crop_x, w, h)
                                graph = (
                                    graph.replace(f'[0:v]scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},setsar=1[base]', lf)
                                    .replace(f'[0:v]scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h}[base]', lf)
                                )
                            if backdrop:
                                # Keep all three inputs on one clock and use RGB masks:
                                # a gray mask converted to YUV has neutral chroma (128),
                                # which otherwise blends colors outside the card.
                                from backend.services.studio.title_materials import blur_sigma
                                graph += f";[{last}]fps={target_fps},settb=AVTB,setpts=PTS-STARTPTS,format=gbrp,split[sharp][glasssource];[glasssource]gblur=sigma={blur_sigma(w)}[blurred];[2:v]fps={target_fps},settb=AVTB,setpts=PTS-STARTPTS,alphaextract,format=gbrp[glassmask];[sharp][blurred][glassmask]maskedmerge=enable='lt(t,4)'[glassbase]"
                                last = 'glassbase'
                            if artwork:
                                x, y = r.title_art.overlay_motion(draft.title_style, draft.title_motion, h)
                                graph += f";[1:v]format=rgba[titleart];[{last}][titleart]overlay=x='{x}':y='{y}':enable='lt(t,4)':shortest=1[styled]"
                                last = 'styled'
                            elif effective_hook and i == 0 and not scene_overlay and draft.title_style != 'plain':
                                titles, last = r.template_filters(
                                    effective_hook, draft.title_style, w, h, folder, font, last,
                                    scene.end - scene.start, y_ratio=hook_y,
                                )
                                graph += ';' + ';'.join(titles)
                            elif effective_hook and i == 0 and not scene_overlay and draft.title_style == 'plain' and abs(hook_y - 0.12) >= 1e-4:
                                graph = (
                                    graph.replace(':y=h*0.05:', f':y=h*{hook_y:.4f}:')
                                    .replace(':y=H*0.05:', f':y=H*{hook_y:.4f}:')
                                )
                            cmd += ['-map', f'[{last}]']
                        else:
                            cmd += ['-map', '0:v:0']
                        if keep_audio:
                            graph = ';'.join(filter(None, [graph, r.audio.cut_filters(silence_input, duration)]))
                            cmd += ['-map', '[audioout]', '-c:a', 'pcm_s16le', '-ar', '48000', '-ac', '2']
                        else:
                            cmd += ['-an']
                        if draft.caption_mask:
                            graph, masked_map = r._mask_captions(graph, draft.caption_mask)
                            if masked_map:
                                cmd[cmd.index('0:v:0') - 1:cmd.index('0:v:0') + 1] = ['-map', masked_map]
                        if graph:
                            cmd += ['-filter_complex', graph]

                        pack_name = draft.packaging.template if draft.packaging is not None else None

                        def build(name, base=cmd, clip_path=clip_path, pack_name=pack_name, visual=html_template, fps=target_fps):
                            # Street vertical and classic interview stay 1080×1920 at ~2 Mbps (scaled above 30fps).
                            # Editorial, news, cinema and podcast keep the shared encoder rate scaled by target_fps.
                            return [*base, *video_encoder.packaging_h264_args(
                                w, h, visual=visual, packaging=pack_name, name=name, fps=fps,
                            ), '-r', str(fps), *r.render_limits.output_args(), '-y', str(clip_path)]

                        def run(full, length=scene.end - scene.start, clip_path=clip_path):
                            full, priority = r.render_limits.low_priority(full)
                            return r.project_cancellation.run(
                                full,
                                capture_output=True,
                                text=True,
                                encoding='utf-8',
                                errors='replace',
                                timeout=max(300, length * 25),
                                progress_path=clip_path,
                                **priority,
                            )

                        proc = video_encoder.run_with_fallback(build, run)
                        if proc.returncode and r._stderr_indicates_disk_full(proc.stderr):
                            raise OSError(errno.ENOSPC, '磁盘空间不足，无法写入渲染文件')
                        if proc.returncode and scene_overlay:
                            # One classic retry for the whole clip. An encoder miss must not fail the export.
                            from backend.services.studio.packaging_html import OverlayJob
                            overlay_path = None
                            overlay_job = OverlayJob(None, 'classic', True, 'encode', 'encode', 'downgraded', requested_template=html_template or 'classic')
                            raise HtmlRetry()
                        if proc.returncode and not scene_overlay and (packaged or bool(body) or artwork is not None or (hook and i == 0)):
                            bare_req = req if draft.layout in ('crop', 'blur', 'fit', 'keep') else r.ExportRequest(project_id, draft.id, layout='fit')
                            bare_built = r._build_filter(bare_req, spec, None, None, None, draft.subtitle_style)
                            bare_cmd = [r.get_ffmpeg_path(), '-v', 'error', *r.render_limits.input_args(), '-ss', str(scene.start), '-i', str(video)]
                            if keep_audio:
                                bare_cmd += ['-f', 'lavfi', '-i', 'anullsrc=channel_layout=stereo:sample_rate=48000']
                            bare_cmd += ['-t', str(duration)]
                            bare_graph = None
                            if bare_built:
                                bare_graph, bare_last = bare_built
                                bare_graph = bare_graph.replace(f'[fg]scale={w}:-2[fg2]', f'[fg]scale={w}:{h}:force_original_aspect_ratio=decrease[fg2]')
                                if draft.layout == 'crop':
                                    from backend.services.studio.framing import layout_filter
                                    bare_graph = bare_graph.replace(f'[0:v]scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h}[base]', layout_filter(scene, draft.crop_x, w, h))
                                bare_cmd += ['-map', f'[{bare_last}]']
                            else:
                                bare_cmd += ['-map', '0:v:0']
                            if keep_audio:
                                bare_graph = ';'.join(filter(None, [bare_graph, r.audio.cut_filters(1, duration)]))
                                bare_cmd += ['-map', '[audioout]', '-c:a', 'pcm_s16le', '-ar', '48000', '-ac', '2']
                            else:
                                bare_cmd += ['-an']
                            if bare_graph:
                                bare_cmd += ['-filter_complex', bare_graph]

                            def build_bare(name, base=bare_cmd, clip_path=clip_path, pack_name=pack_name, fps=target_fps):
                                return [*base, *video_encoder.packaging_h264_args(
                                    w, h, visual=None, packaging=pack_name, name=name, fps=fps,
                                ), '-r', str(fps), *r.render_limits.output_args(), '-y', str(clip_path)]

                            r.logger.warning('Classic scene %d filter render failed; retrying without subtitle/title overlay', i)
                            fallback_proc = video_encoder.run_with_fallback(build_bare, run)
                            if fallback_proc.returncode == 0:
                                proc = fallback_proc
                                degrade_note = '字幕或标题滤镜渲染失败，已降级为纯净成片'
                                if degrade_note not in warnings:
                                    warnings.append(degrade_note)
                            elif r._stderr_indicates_disk_full(fallback_proc.stderr):
                                raise OSError(errno.ENOSPC, '磁盘空间不足，无法写入渲染文件')
                        if proc.returncode and not scene_overlay and draft.layout == 'crop':
                            static_built = r._build_filter(req, spec, None, None, None, draft.subtitle_style)
                            if static_built:
                                # Dynamic face-tracking crop expression failed on unusual SAR/dimensions;
                                # fall back to static center crop without overlays.
                                static_graph, static_last = static_built
                                static_graph = static_graph.replace(f'[fg]scale={w}:-2[fg2]', f'[fg]scale={w}:{h}:force_original_aspect_ratio=decrease[fg2]')
                                static_cmd = [r.get_ffmpeg_path(), '-v', 'error', *r.render_limits.input_args(), '-ss', str(scene.start), '-i', str(video)]
                                if keep_audio:
                                    static_cmd += ['-f', 'lavfi', '-i', 'anullsrc=channel_layout=stereo:sample_rate=48000']
                                static_cmd += ['-t', str(duration), '-map', f'[{static_last}]']
                                if keep_audio:
                                    static_graph = ';'.join(filter(None, [static_graph, r.audio.cut_filters(1, duration)]))
                                    static_cmd += ['-map', '[audioout]', '-c:a', 'pcm_s16le', '-ar', '48000', '-ac', '2']
                                else:
                                    static_cmd += ['-an']
                                if draft.caption_mask:
                                    static_graph, _ = r._mask_captions(static_graph, draft.caption_mask)
                                static_cmd += ['-filter_complex', static_graph]

                                def build_static(name, base=static_cmd, clip_path=clip_path, pack_name=pack_name, fps=target_fps):
                                    return [*base, *video_encoder.packaging_h264_args(
                                        w, h, visual=None, packaging=pack_name, name=name, fps=fps,
                                    ), '-r', str(fps), *r.render_limits.output_args(), '-y', str(clip_path)]

                                r.logger.warning('Classic scene %d crop render failed; retrying with static center crop', i)
                                static_proc = video_encoder.run_with_fallback(build_static, run)
                                if static_proc.returncode == 0:
                                    proc = static_proc
                                    degrade_note = '动态构图渲染失败，已降级为居中构图成片'
                                    if degrade_note not in warnings:
                                        warnings.append(degrade_note)
                                elif r._stderr_indicates_disk_full(static_proc.stderr):
                                    raise OSError(errno.ENOSPC, '磁盘空间不足，无法写入渲染文件')
                        if proc.returncode and not scene_overlay:
                            # Level 4 ultimate safe software fallback (PYTHON-FASTAPI-6D):
                            # strip complex filtergraphs, hardware encoders, and anullsrc mixing
                            # so odd dimensions / broken SAR / Windows encoder quirks still export.
                            sw = max(2, w - (w % 2))
                            sh = max(2, h - (h % 2))
                            safe_vf = (
                                f'scale={sw}:{sh}:force_original_aspect_ratio=decrease,'
                                f'pad={sw}:{sh}:(ow-iw)/2:(oh-ih)/2:black,setsar=1,format=yuv420p'
                            )
                            safe_base = [
                                r.get_ffmpeg_path(), '-v', 'error', *r.render_limits.input_args(),
                                '-ss', str(scene.start), '-i', str(video),
                                '-t', str(duration),
                                '-vf', safe_vf,
                                '-c:v', 'libx264', '-preset', 'veryfast', '-crf', '23', '-pix_fmt', 'yuv420p',
                                '-r', str(target_fps),
                                *r.render_limits.output_args(),
                            ]
                            safe_audio_args = (
                                ['-map', '0:v:0', '-map', '0:a:0?', '-c:a', 'pcm_s16le', '-ar', '48000', '-ac', '2']
                                if keep_audio else ['-map', '0:v:0', '-an']
                            )
                            r.logger.warning('Classic scene %d failed; retrying with ultimate software compatibility fallback', i)
                            safe_proc = run([*safe_base, *safe_audio_args, '-y', str(clip_path)])
                            if safe_proc.returncode and r._stderr_indicates_disk_full(safe_proc.stderr):
                                raise OSError(errno.ENOSPC, '磁盘空间不足，无法写入渲染文件')
                            if safe_proc.returncode and keep_audio:
                                r.logger.warning('Software compatibility fallback with audio failed on scene %d; retrying video-only', i)
                                safe_proc = run([*safe_base, '-map', '0:v:0', '-an', '-y', str(clip_path)])
                                if safe_proc.returncode and r._stderr_indicates_disk_full(safe_proc.stderr):
                                    raise OSError(errno.ENOSPC, '磁盘空间不足，无法写入渲染文件')
                            if safe_proc.returncode:
                                # Final corrupt-GOP / broken-keyframe recovery: pure software decode with output-side accurate seek
                                r.logger.warning('Input-side seek failed on scene %d; retrying with output-side accurate seek and corrupt-packet tolerance', i)
                                accurate_base = [
                                    r.get_ffmpeg_path(), '-v', 'error',
                                    '-fflags', '+genpts+discardcorrupt', '-err_detect', 'ignore_err',
                                    '-i', str(video),
                                    '-ss', str(scene.start), '-t', str(duration),
                                    '-vf', safe_vf,
                                    '-c:v', 'libx264', '-preset', 'veryfast', '-crf', '23', '-pix_fmt', 'yuv420p',
                                    '-r', str(target_fps),
                                    *r.render_limits.output_args(),
                                ]
                                safe_proc = run([*accurate_base, *safe_audio_args, '-y', str(clip_path)])
                                if safe_proc.returncode and r._stderr_indicates_disk_full(safe_proc.stderr):
                                    raise OSError(errno.ENOSPC, '磁盘空间不足，无法写入渲染文件')
                                if safe_proc.returncode and keep_audio:
                                    safe_proc = run([*accurate_base, '-map', '0:v:0', '-an', '-y', str(clip_path)])
                                    if safe_proc.returncode and r._stderr_indicates_disk_full(safe_proc.stderr):
                                        raise OSError(errno.ENOSPC, '磁盘空间不足，无法写入渲染文件')
                            if safe_proc.returncode == 0:
                                proc = safe_proc
                                degrade_note = '复杂渲染失败，已自动降级为兼容模式成片'
                                if degrade_note not in warnings:
                                    warnings.append(degrade_note)
                        if proc.returncode:
                            raise RuntimeError('渲染镜头失败：' + proc.stderr[-600:])
                        parts.append(clip_path)
                        progress(round(10 + (i + 1) / len(draft.scenes) * 80))
                    break
                except (r.project_cancellation.ProjectDeleted, r.project_cancellation.JobStopped):
                    raise
                except OSError as os_err:
                    if getattr(os_err, 'errno', None) in {errno.ENOSPC, errno.EDQUOT, errno.EROFS} or getattr(os_err, 'winerror', None) in {112, 39}:
                        raise
                    if overlay_path is None or overlay_retried:
                        raise
                    from backend.services.studio.packaging_html import OverlayJob
                    packaging_html.report_overlay_failure(os_err)
                    overlay_path = None
                    overlay_job = OverlayJob(None, 'classic', True, 'capture', 'capture', 'downgraded', requested_template=html_template or 'classic')
                    overlay_retried = True
                except HtmlRetry:
                    if overlay_retried:
                        raise RuntimeError('渲染镜头失败') from None
                    overlay_retried = True
                except Exception as error:
                    # A hang (TimeoutExpired), filter error or encode error on the HTML path becomes classic.
                    # Once already on classic (or after HTML downgrade), fall into Tier-2 deterministic fallback.
                    if overlay_path is None or overlay_retried:
                        if isinstance(error, (subprocess.CalledProcessError, subprocess.TimeoutExpired, RuntimeError)) and not _is_disk_full_error(error):
                            _render_tier2_deterministic_fallback(
                                project_id=project_id,
                                video=video,
                                draft=draft,
                                folder=folder,
                                partial=partial,
                                w=w,
                                h=h,
                                target_fps=target_fps,
                                keep_audio=keep_audio,
                                warnings=warnings,
                                reason='scene_encode_timeout' if isinstance(error, subprocess.TimeoutExpired) else 'scene_encode_failed',
                                cause=error,
                            )
                            tier2_used = True
                            break
                        raise
                    from backend.services.studio.packaging_html import OverlayJob
                    packaging_html.report_overlay_failure(error)
                    overlay_path = None
                    overlay_job = OverlayJob(None, 'classic', True, 'capture', 'capture', 'downgraded', requested_template=html_template or 'classic')
                    overlay_retried = True
            durations = [r.audio.scene_duration(scene) for scene in draft.scenes]
            if not tier2_used:
                concat = folder / 'parts.txt'
                # One listing for classic and HTML overlay. Surrounding quotes break paths that contain '.
                from backend.services.studio.packaging_html import concat_quote
                concat.write_text(''.join(f"file {concat_quote(part)}\nduration {duration:.9f}\n" for part, duration in zip(parts, durations)), encoding='utf-8')
                # Encode AAC only once. Per-cut AAC packets add encoder delay and can
                # leave mismatched stream layouts when a selected interval is silent.
                plain_audio_filter = 'aresample=48000:async=1:first_pts=0'
                audio_filter = None
                if keep_audio:
                    # Preview and QA both expect -14 LUFS / -1 dBTP. Classic mixes measured
                    # around -22 LUFS when this pass was HTML-only. A failed measurement
                    # keeps the plain resample.
                    measured = r.audio.measure_loudnorm(['-f', 'concat', '-safe', '0', '-i', str(concat)], r.project_cancellation.run, max(120, sum(durations)))
                    audio_filter = r.audio.loudnorm_filter(measured)

                def _concat_cmd(af: str | None):
                    built_cmd = [r.get_ffmpeg_path(), '-v', 'error', '-f', 'concat', '-safe', '0', '-i', str(concat), '-map', '0:v:0', '-c:v', 'copy']
                    if keep_audio and af:
                        built_cmd += ['-map', '0:a:0', '-af', af, '-c:a', 'aac', '-b:a', '160k']
                    else:
                        built_cmd += ['-an']
                    built_cmd += ['-t', str(sum(durations)), '-movflags', '+faststart', '-y', str(partial)]
                    return built_cmd
                concat_timeout = max(240, sum(durations) * 3)
                try:
                    r.project_cancellation.run(_concat_cmd(audio_filter), check=True, capture_output=True, timeout=concat_timeout, progress_path=partial)
                except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as concat_err:
                    if isinstance(concat_err, subprocess.CalledProcessError) and _is_disk_full_error(concat_err):
                        raise OSError(errno.ENOSPC, '磁盘空间不足，无法写入渲染文件') from None
                    retried_plain_ok = False
                    if isinstance(concat_err, subprocess.CalledProcessError) and keep_audio and audio_filter and audio_filter != plain_audio_filter:
                        r.logger.warning('Concat loudnorm failed; retrying concat with plain audio resample')
                        try:
                            partial.unlink(missing_ok=True)
                        except OSError:
                            pass
                        try:
                            r.project_cancellation.run(_concat_cmd(plain_audio_filter), check=True, capture_output=True, timeout=concat_timeout, progress_path=partial)
                            retried_plain_ok = True
                        except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as plain_err:
                            concat_err = plain_err
                            if isinstance(concat_err, subprocess.CalledProcessError) and _is_disk_full_error(concat_err):
                                raise OSError(errno.ENOSPC, '磁盘空间不足，无法写入渲染文件') from None
                    if not retried_plain_ok:
                        _render_tier2_deterministic_fallback(
                            project_id=project_id,
                            video=video,
                            draft=draft,
                            folder=folder,
                            partial=partial,
                            w=w,
                            h=h,
                            target_fps=target_fps,
                            keep_audio=keep_audio,
                            warnings=warnings,
                            reason='concat_timeout' if isinstance(concat_err, subprocess.TimeoutExpired) else 'concat_failed',
                            cause=concat_err,
                        )
                        tier2_used = True
            from backend.services.output_branding import append_outro
            body_seconds = None
            if brand_outro:
                # the outro must not mask a short main body; validate the body alone
                # (<= tolerance) before it is concatenated with the end card.
                body_probe = r._probe(partial)
                body_fps = body_probe.get('fps') or target_fps
                body_seconds = r._decoded_video_seconds(partial, body_fps, sum(durations))
                if body_seconds < sum(durations) - r._tolerance(body_fps):
                    raise UserFacingError('渲染输出无效，请重新导出', code='frame_extract_failed')
            is_speech_visual_promo_comic = (
                draft.origin == 'visual-promo'
                and draft.title_style == 'comic'
                and bool(draft.subtitles)
                and bool(entries)
                and int(getattr(draft, 'revision', 1) or 1) <= 1
                and not getattr(draft, 'parent_draft_id', None)
            )
            effective_hook = (
                ''
                if (
                    is_speech_visual_promo_comic
                    or (
                        hook
                        and draft.subtitles
                        and entries
                        and draft.scenes
                        and r.should_skip_duplicate_hook(hook, entries, draft.scenes[0].start)
                    )
                )
                else hook
            )
            packaging_plan = _resolve_plan()
            if packaging_plan.allow_motion_v3:
                from backend.services.studio import motion_pipeline
                _workflow_mode, _skin = r._project_motion_prefs(project_id)
                motion_entries = entries
                if not motion_entries:
                    try:
                        motion_entries = r._load_srt_entries(project_id)
                    except Exception:
                        motion_entries = []
                motion_pipeline.enhance_rendered_clip(
                    draft=draft,
                    entries=motion_entries,
                    rendered_path=partial,
                    features=features,
                    html_template=html_template,
                    preferred_skin=_skin,
                )
            if draft.remix_limit_seconds is not None:
                check_remix_duration(partial, draft.remix_limit_seconds)
            outro_report = {}
            outro_applied = append_outro(partial, ready, width=w, height=h, enabled=brand_outro, report=outro_report)
            if brand_outro and not outro_applied:
                warnings.append('品牌片尾未能添加，已保留成片')
        if overlay_job is not None and overlay_job.downgraded and r.template_registry.is_html_template(getattr(overlay_job, 'requested_template', None)):
            from backend.services.packaging_runtime import downgrade_warning
            hint = downgrade_warning(overlay_job.downgrade_reason)
            if hint and hint not in warnings:
                warnings.append(hint)
        validated = r._probe(ready)
        duration = validated.get('duration') or 0
        if (not ready.is_file() or ready.stat().st_size == 0 or
                not math.isfinite(duration) or duration <= 0 or
                not validated.get('width') or not validated.get('height')):
            raise UserFacingError('渲染输出无效，请重新导出', code='frame_extract_failed')
        # probe metadata survives a truncated mp4 (faststart moov up front); only a
        # full decode proves every frame is readable before the file replaces the saved video.
        # a clean cut at a packet boundary decodes without errors but short, so the
        # decoded extent must also match the container and the drafted content.
        # a decode timeout stays a typed TimeoutExpired (error_code=timeout).
        fps = validated.get('fps') or target_fps
        tolerance = r._tolerance(fps)
        decoded_seconds = r._decoded_video_seconds(ready, fps, duration)
        if (decoded_seconds < duration - tolerance
                or decoded_seconds < sum(durations) - tolerance
                or (outro_applied and body_seconds is not None and decoded_seconds <= body_seconds)):
            raise UserFacingError('渲染输出无效，请重新导出', code='frame_extract_failed')
        # with the outro, the total must match body + the outro actually used
        # (|decoded - (body + outro)| <= 0.5 s); container metadata alone can look normal.
        # an applied outro always carries a positive duration; never skip the check.
        outro_seconds = outro_report.get('outro_seconds') if outro_applied else None
        if outro_applied and (not isinstance(outro_seconds, (int, float)) or not math.isfinite(outro_seconds) or outro_seconds <= 0):
            raise UserFacingError('渲染输出无效，请重新导出', code='frame_extract_failed')
        if (outro_applied and body_seconds is not None
                and abs(decoded_seconds - (body_seconds + outro_seconds)) > 0.5):
            raise UserFacingError('渲染输出无效，请重新导出', code='frame_extract_failed')
        r.project_cancellation.checkpoint(project_id)
        r._replace_output(ready, output)
        result = {
            'title': draft.title,
            'duration': duration,
            'width': w,
            'height': h,
            'warnings': warnings,
            'outro_applied': outro_applied,
            'packaging_plan': packaging_plan.to_dict(),
        }
        result['preview_timeline'] = [[scene.start, scene.end, offset] for scene, offset in zip(draft.scenes, offsets)]
        try:
            from backend.services.studio import framing as _framing
            track_path = out_dir / f'{job_id}.framing_track.json'
            src_w = int(info.get('width') or w)
            src_h = int(info.get('height') or h)
            track_draft = (
                draft.model_copy(update={'layout': effective_layout_used})
                if effective_layout_used != draft.layout
                else draft
            )
            _framing.export_framing_track(track_draft, src_w, src_h, window=(w, h), fps=10.0, out_path=track_path)
            result['framing_track_path'] = str(track_path)
        except Exception as _track_exc:  # noqa: BLE001
            r.logger.debug('Framing track sidecar export skipped: %s', _track_exc)
        if overlay_job is not None:
            tpl_report = r._template_report(overlay_job, video_encoder.encoder())
            if isinstance(tpl_report, dict) and matte_failed:
                tpl_report = {**tpl_report, 'matte_failed': True}
            result['template_render'] = tpl_report
            result['template'] = overlay_job.template
            result['requested_template'] = overlay_job.requested_template
        else:
            requested = requested_template if r.template_registry.is_valid_style(requested_template) else 'classic'
            result['template'] = 'classic'
            result['requested_template'] = requested
        return result
    finally:
        for leftover in (partial, ready):
            try:
                leftover.unlink(missing_ok=True)
            except OSError:
                pass
