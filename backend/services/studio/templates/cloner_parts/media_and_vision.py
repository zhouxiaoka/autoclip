"""Media ingest, reference frame extraction, and Vision LLM blueprint inference for template cloner."""
from __future__ import annotations

import base64
import errno
import re
import sys
from pathlib import Path
from typing import Any, Callable, Literal

from backend.core.failure_codes import UserFacingError


def _cl():
    from backend.services.studio.templates import cloner as m
    return m


def clone_jobs_root() -> Path:
    cl = _cl()
    root = cl.get_data_directory() / 'tmp' / 'template_clone'
    root.mkdir(parents=True, exist_ok=True)
    return root


def _shared_sdk_path() -> Path:
    cl = _cl()
    root = cl.get_project_root()
    candidates = [
        cl._BACKEND_ROOT / 'assets' / 'templates' / '_shared' / 'ac-template-sdk.js',
        root / 'backend' / 'assets' / 'templates' / '_shared' / 'ac-template-sdk.js',
        root / 'templates-catalog' / '_shared' / 'ac-template-sdk.js',
    ]
    for p in candidates:
        if p.is_file():
            return p
    # Fallback: copy from any installed/shipping template that bundles ac-template-sdk.js
    for base in (cl.registry.user_templates_root(), root / 'templates-catalog'):
        if base.is_dir():
            for p in base.glob('*/ac-template-sdk.js'):
                if p.is_file():
                    return p
    raise UserFacingError('缺少内置模板 SDK（ac-template-sdk.js）')


def _example_source_video() -> Path:
    cl = _cl()
    for p in (
        cl._BACKEND_ROOT / 'assets' / 'example' / 'source.mp4',
        cl.get_project_root() / 'backend' / 'assets' / 'example' / 'source.mp4',
    ):
        if p.is_file():
            return p
    raise UserFacingError('缺少内置示例试看视频')


def _ffmpeg_bin() -> str:
    cl = _cl()
    env_ff = (cl.os.getenv('AUTOCLIP_FFMPEG_PATH') or '').strip()
    if env_ff and Path(env_ff).is_file():
        return env_ff
    found = cl.shutil.which('ffmpeg')
    if not found:
        raise UserFacingError('未找到 ffmpeg，无法抽取参考画面')
    return found


def _ffprobe_bin() -> str | None:
    cl = _cl()
    env_fp = (cl.os.getenv('AUTOCLIP_FFPROBE_PATH') or '').strip()
    if env_fp and Path(env_fp).is_file():
        return env_fp
    return cl.shutil.which('ffprobe')


def extract_reference_frames(video_path: Path, out_dir: Path, *, count: int = 6) -> list[Path]:
    """Extract up to ``count`` evenly-spaced JPEG keyframes from the first 15s of a video."""
    cl = _cl()
    out_dir.mkdir(parents=True, exist_ok=True)
    ff = cl._ffmpeg_bin()
    # Probe duration (best-effort)
    dur = 10.0
    ffprobe = cl._ffprobe_bin()
    if ffprobe:
        try:
            raw = cl.subprocess.check_output(
                [ffprobe, '-v', 'error', '-show_entries', 'format=duration', '-of', 'default=noprint_wrappers=1:nokey=1', str(video_path)],
                text=True, encoding='utf-8', errors='replace', timeout=10,
            ).strip()
            val = float(raw)
            if val > 0.4:
                dur = min(val, 15.0)
        except Exception:
            pass
    frames: list[Path] = []
    step = dur / max(1, count + 1)
    for i in range(count):
        ts = max(0.1, round((i + 1) * step, 2))
        dest = out_dir / f'frame_{i + 1:02d}.jpg'
        try:
            proc = cl.subprocess.run(
                [ff, '-y', '-hide_banner', '-loglevel', 'error', '-ss', str(ts), '-i', str(video_path),
                 '-vframes', '1', '-vf', 'scale=360:-2', '-q:v', '4', str(dest)],
                capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=20,
            )
            if proc.returncode == 0 and dest.is_file() and dest.stat().st_size > 0:
                frames.append(dest)
        except (cl.subprocess.TimeoutExpired, OSError) as exc:
            if isinstance(exc, OSError) and getattr(exc, 'errno', None) in {errno.ENOSPC, errno.EDQUOT, errno.EROFS}:
                raise UserFacingError('磁盘空间不足，请清理硬盘空间后重试') from None
            cl.logger.warning('Reference frame extraction skipped at %.2fs (%s)', ts, type(exc).__name__)
    return frames


def _ytdlp_cmd() -> list[str]:
    cl = _cl()
    from backend.services import ytdlp_runtime
    if ytdlp_runtime.active_override_dir() is not None:
        return [sys.executable, '-m', 'yt_dlp']
    ytdlp = cl.shutil.which('yt-dlp')
    if ytdlp:
        return [ytdlp]
    try:
        import importlib.util
        if importlib.util.find_spec('yt_dlp') is not None:
            return [sys.executable, '-m', 'yt_dlp']
    except Exception:
        pass
    raise UserFacingError('当前环境缺少 yt-dlp，请直接拖入本地 MP4 视频')


def download_reference_url(url: str, out_dir: Path) -> Path:
    """Download a short reference clip (<=20s, <=50MB) via yt-dlp with proxy/client recovery."""
    cl = _cl()
    from backend.utils.download_recovery import download_with_recovery
    from backend.utils.ffmpeg_utils import get_ffmpeg_path, ytdlp_js_runtimes

    out_dir.mkdir(parents=True, exist_ok=True)
    target = out_dir / 'reference.mp4'
    target.unlink(missing_ok=True)

    ff = (cl.os.getenv('AUTOCLIP_FFMPEG_PATH') or '').strip()
    ffmpeg_loc = str(Path(ff).parent) if (ff and Path(ff).is_file()) else get_ffmpeg_path()

    def _section_range(_info_dict, _ydl):
        return [{'start_time': 0.0, 'end_time': 20.0}]

    options = {
        'format': 'bv*[height<=720][ext=mp4]+ba[ext=m4a]/b[height<=720][ext=mp4]/b[ext=mp4]/b',
        'outtmpl': str(out_dir / 'reference.%(ext)s'),
        'merge_output_format': 'mp4',
        'noplaylist': True,
        'quiet': True,
        'max_filesize': 50 * 1024 * 1024,
        'download_ranges': _section_range,
        'ffmpeg_location': ffmpeg_loc,
        'socket_timeout': 20,
        'retries': 1,
        **ytdlp_js_runtimes(),
    }
    try:
        download_with_recovery(url, options)
    except Exception as exc:  # noqa: BLE001 - user URL failures are expected user-facing errors
        cl.logger.warning('Reference URL download failed (%s): %s', type(exc).__name__, str(exc)[:200])
        raise UserFacingError('参考视频链接下载失败，建议先保存到本地后直接拖入 MP4') from None

    if target.is_file():
        return target
    candidate = next(
        (p for p in sorted(out_dir.glob('reference.*')) if p.is_file() and p.suffix.lower() in ('.mp4', '.mkv', '.webm', '.mov')),
        None,
    )
    if candidate is not None:
        return candidate
    raise UserFacingError('参考视频链接下载失败，建议先保存到本地后直接拖入 MP4')


def vision_readiness() -> dict[str, Any]:
    """Check whether the user's configured model supports image/frame understanding."""
    try:
        from backend.services.studio import vision_settings
        eff = vision_settings.effective()
        pub = vision_settings.public(eff)
        model = (eff.get('model') or '').strip()
        ready = bool(pub.get('available') or (eff.get('base_url') and model))
        return {'vision_capable': ready, 'model': model}
    except Exception:
        return {'vision_capable': False, 'model': ''}


def _safe_validate_blueprint(raw: dict[str, Any] | None):
    """Validate LLM blueprint dict; salvage valid fields and fall back to defaults on ValidationError."""
    cl = _cl()
    from pydantic import ValidationError

    data = raw if isinstance(raw, dict) else {}
    try:
        return cl.StyleBlueprint.model_validate(data).normalized()
    except ValidationError as exc:
        cl.logger.warning('StyleBlueprint validation failed, salvaging valid fields: %s', exc.error_count())
        salvaged: dict[str, Any] = {}
        for field in cl.StyleBlueprint.model_fields:
            if field not in data:
                continue
            try:
                cl.StyleBlueprint.model_validate({field: data[field]})
                salvaged[field] = data[field]
            except ValidationError:
                continue
        return cl.StyleBlueprint.model_validate(salvaged).normalized()


def infer_blueprint(
    *,
    frames: list[Path],
    prompt_hint: str = '',
    depth_mode: Literal['auto', 'on', 'off'] = 'auto',
    vision_caller: Callable[..., dict] | None = None,
):
    """Call Vision LLM (or text fallback) to extract a structured StyleBlueprint."""
    cl = _cl()
    caller = vision_caller
    if caller is None:
        from backend.services.studio.intelligence import vision_call
        caller = vision_call

    content: list[dict[str, Any]] = [{'type': 'text', 'text': cl._BLUEPRINT_PROMPT}]
    if prompt_hint.strip():
        content.append({'type': 'text', 'text': f'User preference: {prompt_hint.strip()}'})
    if depth_mode == 'on':
        content.append({'type': 'text', 'text': 'Set depth_enabled=true (3D text behind speaker).'})
    elif depth_mode == 'off':
        content.append({'type': 'text', 'text': 'Set depth_enabled=false.'})
    for fp in frames[:6]:
        b64 = base64.b64encode(fp.read_bytes()).decode('ascii')
        content.append({'type': 'image_url', 'image_url': {'url': f'data:image/jpeg;base64,{b64}'}})

    raw: dict[str, Any] = {}
    try:
        res = caller(content)
        if isinstance(res, dict):
            raw = res
    except UserFacingError:
        raise
    except Exception as exc:
        cl.logger.warning('Style cloner vision_call failed: %s', exc)
        raise UserFacingError('风格分析模型调用失败，请检查 AI 模型配置后重试') from exc

    from .font_fit import match_letters

    raw = dict(raw)
    samples = raw.pop('letter_samples', [])
    raw.pop('matched_face', None)
    raw.pop('matched_frames', None)
    raw.pop('angle_pattern', None)
    if isinstance(samples, list):
        raw['angle_pattern'] = [
            round(e['angle'])
            for e in samples[:6]
            if isinstance(e, dict) and isinstance(e.get('angle'), (int, float)) and -10 <= e['angle'] <= 10
        ]
    bp = cl._safe_validate_blueprint(raw)
    if frames:
        from .geometry import calibrate_caption, calibrate_colors

        bp = calibrate_colors(bp, frames, samples)
        if 'caption_px' in raw:
            bp = calibrate_caption(bp, frames)
            bp = match_letters(bp, frames, samples)
    bp = bp.model_copy(update={'caption_spec': bp.resolved_caption_spec()})
    if depth_mode == 'on':
        bp = bp.model_copy(update={'depth_enabled': True})
    elif depth_mode == 'off':
        bp = bp.model_copy(update={'depth_enabled': False})
    return bp


def _paint_from_spec(spec) -> str:
    """Derive canonical flat caption_paint from the 7-axis CaptionStyleSpec."""
    bg_mode = spec.backdrop.mode
    if bg_mode == 'line':
        return 'line_box'
    if bg_mode == 'card':
        return 'white_box' if spec.backdrop.color == '#FFFFFF' else 'black_box'
    if bg_mode == 'word' or spec.motion.emphasis_mode == 'word_box':
        return 'word_box'
    if spec.motion.emphasis_mode == 'word_color':
        return 'highlight'
    return 'plain'


def _merge_blueprint_delta(current, delta: dict[str, Any]):
    """Field-level diff merge for flat and nested caption_spec deltas with one source of truth.

    Prevents stale full-JSON echo of caption_spec from clobbering changed flat fields,
    and preserves untouched IR axes (e.g. backdrop, glow.strength) across consecutive refines.
    """
    cl = _cl()
    old_bp = current.model_dump()
    old_spec = current.resolved_caption_spec().model_dump()

    # 1. Identify truly changed nested caption_spec sub-fields relative to old_spec.
    changed_nested: dict[str, dict[str, Any]] = {}
    if isinstance(delta.get('caption_spec'), dict):
        for axis, cur_axis in old_spec.items():
            patch_axis = delta['caption_spec'].get(axis)
            if isinstance(cur_axis, dict) and isinstance(patch_axis, dict):
                diff_axis = {k: v for k, v in patch_axis.items() if k in cur_axis and v != cur_axis.get(k)}
                if diff_axis:
                    changed_nested[axis] = diff_axis

    # 2. Identify truly changed flat fields relative to old_bp.
    changed_flat = {
        k: v for k, v in delta.items() if k != 'caption_spec' and v != old_bp.get(k)
    }

    # 3. Start from old_spec, overlay changed nested fields, then overlay changed flat fields.
    new_spec: dict[str, dict[str, Any]] = {axis: dict(vals) for axis, vals in old_spec.items()}
    for axis, diff_axis in changed_nested.items():
        new_spec[axis].update(diff_axis)

    old_accent = str(old_spec['fill'].get('accent_color') or '').upper()
    old_bg = str(old_spec['backdrop'].get('color') or '').upper()
    accent_updated = 'accent_color' in changed_nested.get('fill', {})

    if 'caption_px' in changed_flat:
        new_spec['font']['size_px'] = changed_flat['caption_px']
    if 'matched_face' in changed_flat:
        new_spec['font']['family'] = changed_flat['matched_face']
    if 'caption_script' in changed_flat:
        new_spec['font']['script'] = changed_flat['caption_script']
    if 'text_color' in changed_flat:
        new_spec['fill']['text_color'] = changed_flat['text_color']
    if 'accent_color' in changed_flat:
        new_spec['fill']['accent_color'] = changed_flat['accent_color']
        accent_updated = True
    if (
        accent_updated
        and new_spec['backdrop'].get('mode') in ('line', 'word')
        and 'color' not in changed_nested.get('backdrop', {})
        and (not old_bg or old_bg == old_accent)
    ):
        new_spec['backdrop']['color'] = new_spec['fill']['accent_color']
    if 'uppercase' in changed_flat:
        new_spec['fill']['uppercase'] = changed_flat['uppercase']
    if 'stroke_px' in changed_flat:
        new_spec['stroke']['width_px'] = changed_flat['stroke_px']
    if 'glow_px' in changed_flat:
        gpx = int(changed_flat['glow_px'])
        new_spec['glow']['radius_px'] = gpx
        new_spec['glow']['enabled'] = gpx > 0
        if gpx > 0 and new_spec['glow'].get('strength', 0.0) <= 0.0:
            new_spec['glow']['strength'] = 1.0
    if 'caption_y' in changed_flat:
        new_spec['geometry']['anchor_y'] = changed_flat['caption_y']
    if 'caption_width' in changed_flat:
        new_spec['geometry']['max_width_ratio'] = changed_flat['caption_width']
    if 'caption_rows' in changed_flat:
        new_spec['geometry']['max_rows'] = changed_flat['caption_rows']
    if 'tilt_deg' in changed_flat:
        new_spec['geometry']['tilt_deg'] = changed_flat['tilt_deg']
        if not new_spec['geometry'].get('angles'):
            new_spec['geometry']['angle_pattern'] = 'fixed' if changed_flat['tilt_deg'] else 'none'
    if 'angle_pattern' in changed_flat and isinstance(changed_flat['angle_pattern'], list):
        angles = [max(-10, min(10, int(a))) for a in changed_flat['angle_pattern'][:6]]
        new_spec['geometry']['angles'] = angles
        if angles and any(a != 0 for a in angles):
            new_spec['geometry']['angle_pattern'] = 'alternating' if len(set(angles)) > 1 else 'fixed'
        else:
            new_spec['geometry']['angle_pattern'] = 'none'
    if 'emphasis_scale' in changed_flat:
        new_spec['motion']['emphasis_scale'] = changed_flat['emphasis_scale']
    if 'caption_motion' in changed_flat:
        entry_map = {
            'spring_pop': 'pop',
            'kinetic_slam': 'slam',
            'blur_in': 'blur_in',
            'serif_focus': 'fade',
            'karaoke_pill': 'none',
        }
        new_spec['motion']['entry'] = entry_map.get(changed_flat['caption_motion'], new_spec['motion']['entry'])
    if 'caption_paint' in changed_flat:
        paint = changed_flat['caption_paint']
        acc = new_spec['fill']['accent_color']
        sz = int(new_spec['font']['size_px'])
        if paint == 'line_box':
            new_spec['backdrop'].update({'mode': 'line', 'color': acc, 'radius_px': round(sz * 0.2), 'pad_x': 0.20, 'pad_y': 0.06})
            new_spec['motion']['emphasis_mode'] = 'none'
        elif paint == 'white_box':
            new_spec['backdrop'].update({'mode': 'card', 'color': '#FFFFFF', 'radius_px': round(sz * 0.2), 'pad_x': 0.20, 'pad_y': 0.35})
            new_spec['motion']['emphasis_mode'] = 'none'
        elif paint == 'black_box':
            new_spec['backdrop'].update({'mode': 'card', 'color': '#111111', 'radius_px': round(sz * 0.2), 'pad_x': 0.20, 'pad_y': 0.35})
            new_spec['motion']['emphasis_mode'] = 'none'
        elif paint == 'word_box':
            new_spec['backdrop'].update({'mode': 'word', 'color': acc, 'radius_px': 10, 'pad_x': 0.08, 'pad_y': 0.04})
            new_spec['motion']['emphasis_mode'] = 'word_box'
        elif paint == 'highlight':
            new_spec['backdrop'].update({'mode': 'none', 'color': '', 'radius_px': 0})
            new_spec['motion']['emphasis_mode'] = 'word_color'
        elif paint == 'plain':
            new_spec['backdrop'].update({'mode': 'none', 'color': '', 'radius_px': 0})
            new_spec['motion']['emphasis_mode'] = 'none'

    spec = cl.CaptionStyleSpec.model_validate(new_spec).normalized()
    merged = {**old_bp, **changed_flat}
    merged.update({
        'caption_px': spec.font.size_px,
        'matched_face': spec.font.family,
        'caption_script': spec.font.script,
        'text_color': spec.fill.text_color,
        'accent_color': spec.fill.accent_color,
        'uppercase': spec.fill.uppercase,
        'stroke_px': spec.stroke.width_px,
        'glow_px': spec.glow.radius_px if spec.glow.enabled else 0,
        'caption_y': spec.geometry.anchor_y,
        'caption_width': spec.geometry.max_width_ratio,
        'caption_rows': spec.geometry.max_rows,
        'caption_paint': _paint_from_spec(spec),
        'tilt_deg': spec.geometry.tilt_deg,
        'angle_pattern': list(spec.geometry.angles),
        'emphasis_scale': spec.motion.emphasis_scale,
        'caption_spec': spec,
    })
    return cl._safe_validate_blueprint(merged)


def refine_blueprint_with_instruction(
    current,
    instruction: str,
    *,
    vision_caller: Callable[..., dict] | None = None,
):
    """Apply a 1-line natural-language refinement to an existing StyleBlueprint."""
    cl = _cl()
    text = (instruction or '').strip()
    if not text:
        return current
    caller = vision_caller
    if caller is None:
        from backend.services.studio.intelligence import vision_call
        caller = vision_call

    prompt = (
        f'{cl._BLUEPRINT_PROMPT}\n\n'
        f'Current blueprint JSON:\n{current.model_dump_json()}\n\n'
        f'User refinement request: {text}\n'
        'Return the updated full JSON object only.'
    )
    try:
        res = caller([{'type': 'text', 'text': prompt}])
        if isinstance(res, dict) and res:
            return _merge_blueprint_delta(current, res)
    except Exception as exc:
        cl.logger.warning('Style refinement LLM failed, applying local heuristic fallback: %s', exc)

    # Lightweight deterministic fallback for common tweaks if LLM is offline
    low = text.lower()
    upd: dict[str, Any] = {}
    hex_m = re.search(r'#[0-9a-fA-F]{6}', text)
    if hex_m:
        upd['accent_color'] = hex_m.group(0).upper()
    elif any(k in low for k in ('蓝', 'blue')):
        upd['accent_color'] = '#2D6BFF'
    elif any(k in low for k in ('绿', '薄荷', 'green', 'mint')):
        upd['accent_color'] = '#34D399'
    elif any(k in low for k in ('红', 'red', 'crimson')):
        upd['accent_color'] = '#FF4D4F'
    elif any(k in low for k in ('黄', 'yellow', 'gold')):
        upd['accent_color'] = '#FFE548'
    if any(k in low for k in ('大一', '放大', 'bigger', 'larger')):
        upd['font_scale'] = 'L'
    elif any(k in low for k in ('小一', '缩小', 'smaller')):
        upd['font_scale'] = 'S'
    if any(k in low for k in ('景深', '穿背', 'depth', '3d')):
        upd['depth_enabled'] = not any(k in low for k in ('关', '取消', '不要', 'disable', 'off'))
    if any(k in low for k in ('颗粒', 'grain')):
        upd['grain_enabled'] = not any(k in low for k in ('关', '取消', '不要', 'disable', 'off'))
    return _merge_blueprint_delta(current, upd) if upd else current
