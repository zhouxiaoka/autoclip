"""Media ingest, reference frame extraction, and Vision LLM blueprint inference for template cloner."""
from __future__ import annotations

import base64
import errno
import re
import shutil
import sys
import tempfile
from pathlib import Path
from typing import Any, Callable, Literal

from backend.core.failure_codes import UserFacingError

MIN_CLONE_DISK_BYTES = 2 * 1024 * 1024 * 1024


def _existing_ancestor(path: Path) -> Path:
    cur = Path(path)
    while not cur.exists() and cur.parent != cur:
        cur = cur.parent
    return cur


def check_clone_disk_space(target_dir: Path, *, min_bytes: int | None = None) -> None:
    """Fail fast before Style Clone download or frame extraction when free disk space < 2 GB."""
    required = MIN_CLONE_DISK_BYTES if min_bytes is None else int(min_bytes)
    checked: set[Path] = set()
    for candidate in (Path(target_dir), Path(tempfile.gettempdir())):
        target = _existing_ancestor(candidate)
        if target in checked:
            continue
        checked.add(target)
        try:
            free_bytes = int(shutil.disk_usage(target).free)
        except OSError:
            continue
        if free_bytes < required:
            free_mb = max(0, free_bytes // (1024 * 1024))
            req_mb = max(1, required // (1024 * 1024))
            raise UserFacingError(
                f'磁盘可用空间不足（剩余约 {free_mb} MB，至少需要 {req_mb} MB），请清理磁盘空间后重试。',
                code='disk',
            )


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
        return cl.os.path.abspath(env_ff)
    try:
        from backend.utils.ffmpeg_utils import get_ffmpeg_path

        resolved = get_ffmpeg_path()
        if resolved:
            if Path(resolved).is_file():
                return cl.os.path.abspath(resolved)
            which_resolved = cl.shutil.which(resolved)
            if which_resolved:
                return which_resolved
    except Exception:
        pass
    found = cl.shutil.which('ffmpeg') or cl.shutil.which('ffmpeg.exe')
    if not found:
        raise UserFacingError('未找到 ffmpeg，无法抽取参考画面')
    return found


def _ffprobe_bin() -> str | None:
    cl = _cl()
    env_fp = (cl.os.getenv('AUTOCLIP_FFPROBE_PATH') or '').strip()
    if env_fp and Path(env_fp).is_file():
        return cl.os.path.abspath(env_fp)
    try:
        from backend.utils.ffmpeg_utils import get_ffprobe_path

        resolved = get_ffprobe_path()
        if resolved:
            if Path(resolved).is_file():
                return cl.os.path.abspath(resolved)
            which_resolved = cl.shutil.which(resolved)
            if which_resolved:
                return which_resolved
    except Exception:
        pass
    return cl.shutil.which('ffprobe') or cl.shutil.which('ffprobe.exe')


def extract_reference_frames(video_path: Path, out_dir: Path, *, count: int = 6) -> list[Path]:
    """Extract up to ``count`` evenly-spaced JPEG keyframes from the first 15s of a video."""
    cl = _cl()
    check_clone_disk_space(out_dir)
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
            if val > 0.0:
                dur = max(0.2, min(val, 15.0))
        except Exception as exc:
            cl.logger.debug('ffprobe duration fallback in extract_reference_frames (%s: %s)', type(exc).__name__, exc)
    if not video_path.is_file() or video_path.stat().st_size == 0:
        raise UserFacingError('参考视频文件无法读取或为空，请更换本地 MP4 视频重试', code='extract_failed')
    frames: list[Path] = []
    step = dur / max(1, count + 1)
    max_ts = max(0.0, dur - 0.05)
    for i in range(count):
        ts = min(max(0.0, round((i + 1) * step, 2)), max_ts)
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
                raise UserFacingError('磁盘空间不足，请清理硬盘空间后重试', code='disk_full') from None
            cl.logger.warning('Reference frame extraction skipped at %.2fs (%s)', ts, type(exc).__name__)
    # Fallback for ultra-short (<1s), odd-dimension, or rotated clips where seeked/scaled passes returned 0 frames.
    if not frames:
        fallback_dest = out_dir / 'frame_01.jpg'
        try:
            proc = cl.subprocess.run(
                [ff, '-y', '-hide_banner', '-loglevel', 'error', '-ss', '0', '-i', str(video_path),
                 '-vframes', '1', '-q:v', '4', str(fallback_dest)],
                capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=20,
            )
            if proc.returncode == 0 and fallback_dest.is_file() and fallback_dest.stat().st_size > 0:
                frames.append(fallback_dest)
        except (cl.subprocess.TimeoutExpired, OSError) as exc:
            if isinstance(exc, OSError) and getattr(exc, 'errno', None) in {errno.ENOSPC, errno.EDQUOT, errno.EROFS}:
                raise UserFacingError('磁盘空间不足，请清理硬盘空间后重试', code='disk_full') from None
            cl.logger.warning('Reference frame 0s fallback failed (%s)', type(exc).__name__)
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


def validate_public_reference_url(url: str) -> str:
    """Validate that a style-clone reference URL is a public HTTPS URL (blocks SSRF/file://)."""
    import ipaddress
    import socket
    from urllib.parse import urlparse

    cleaned = (url or '').strip()
    if not cleaned:
        raise UserFacingError('参考视频链接不能为空', code='validation')
    if any(ord(ch) <= 32 or ord(ch) == 127 for ch in cleaned):
        raise UserFacingError('参考视频链接包含非法空白或控制字符，请检查后重试', code='validation')
    try:
        parsed = urlparse(cleaned)
        port = parsed.port
    except ValueError:
        raise UserFacingError('仅支持公开 HTTPS 参考视频链接', code='validation') from None
    host = (parsed.hostname or '').strip().lower().rstrip('.')
    if (
        parsed.scheme != 'https'
        or parsed.username
        or parsed.password
        or port not in (None, 443)
        or not host
        or '.' not in host
        or host == 'localhost'
        or host.endswith(('.localhost', '.local', '.internal', '.home.arpa'))
    ):
        raise UserFacingError('仅支持公开 HTTPS 参考视频链接', code='validation')

    _TUN_FAKE_IP4_NET = ipaddress.ip_network('198.18.0.0/15')
    # Symmetric IPv6 TUN proxy fake-IP ranges:
    # - 2001:2::/48 (RFC 5180 IPv6 benchmark counterpart of 198.18.0.0/15, used by Clash/Surge)
    # - fc00::/18 (Clash/mihomo/sing-box default fake-ip-range6)
    # - 2001:db8::/32 (RFC 3849 placeholder)
    # Real ULA LANs (fd00::/8), loopback (::1), link-local (fe80::/10), and literal-IP URLs remain strictly blocked.
    _TUN_FAKE_IP6_NETS = (
        ipaddress.ip_network('2001:2::/48'),
        ipaddress.ip_network('fc00::/18'),
        ipaddress.ip_network('2001:db8::/32'),
    )

    def _parse_ip(raw_ip: str):
        try:
            return ipaddress.ip_address(raw_ip)
        except ValueError:
            return None

    def _is_non_public_ip(addr, *, allow_tun_fake_ip: bool = False) -> bool:
        if allow_tun_fake_ip:
            if addr.version == 4 and addr in _TUN_FAKE_IP4_NET:
                return False
            if addr.version == 6 and any(addr in net for net in _TUN_FAKE_IP6_NETS):
                return False
        return (
            addr.is_private
            or addr.is_loopback
            or addr.is_link_local
            or addr.is_reserved
            or addr.is_multicast
            or addr.is_unspecified
        )

    literal_ip = _parse_ip(host)
    if literal_ip is not None:
        if _is_non_public_ip(literal_ip, allow_tun_fake_ip=False):
            raise UserFacingError('不允许访问内网或本机参考视频链接', code='validation')
        return cleaned

    try:
        infos = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
    except OSError:
        # Unresolvable hostnames in offline/unit-test environments are left to yt-dlp to handle.
        return cleaned
    for info in infos:
        sockaddr = info[4]
        if not sockaddr:
            continue
        resolved_ip = _parse_ip(sockaddr[0])
        if resolved_ip is not None and _is_non_public_ip(resolved_ip, allow_tun_fake_ip=True):
            raise UserFacingError('不允许访问内网或本机参考视频链接', code='validation')
    return cleaned


def resolve_and_validate_reference_url(url: str, *, max_hops: int = 5) -> str:
    """Validate initial URL and every HTTP redirect hop (prevents 301/302 SSRF bypass)."""
    import http.client
    import urllib.error
    import urllib.request
    from urllib.parse import urljoin

    class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, req, fp, code, msg, headers, newurl):
            return None

    opener = urllib.request.build_opener(_NoRedirectHandler())
    current = validate_public_reference_url(url)

    def _probe(target_url: str, method: str) -> tuple[int, str]:
        headers = {'User-Agent': 'AutoClip/1.0'}
        if method == 'GET':
            headers['Range'] = 'bytes=0-0'
        req = urllib.request.Request(target_url, headers=headers, method=method)
        try:
            with opener.open(req, timeout=5) as resp:
                return int(getattr(resp, 'status', 200)), str(resp.headers.get('Location') or '')
        except urllib.error.HTTPError as err:
            try:
                loc = str(err.headers.get('Location') or '') if err.headers else ''
                return int(err.code), loc
            finally:
                err.close()

    for _ in range(max_hops):
        try:
            status, location = _probe(current, 'HEAD')
            if status in (403, 405, 501) and not location:
                status, location = _probe(current, 'GET')
        except (http.client.HTTPException, ValueError):
            raise UserFacingError('参考视频链接格式无效，请粘贴完整的公开 HTTPS 视频链接', code='validation') from None
        except OSError:
            # Offline/test environments or sites rejecting lightweight probes fall back to the validated URL.
            return current
        if status in (301, 302, 303, 307, 308) and location:
            next_url = urljoin(current, location.strip())
            current = validate_public_reference_url(next_url)
            continue
        return current

    raise UserFacingError('参考视频链接重定向次数过多，请粘贴最终视频页面链接', code='validation')


def download_reference_url(url: str, out_dir: Path) -> Path:
    check_clone_disk_space(out_dir)
    """Download a short reference clip (<=20s, <=50MB) via yt-dlp with proxy/client recovery."""
    cl = _cl()
    url = resolve_and_validate_reference_url(url)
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
        raise UserFacingError('参考视频链接下载失败，建议先保存到本地后直接拖入 MP4', code='download_failed') from None

    if target.is_file():
        return target
    candidate = next(
        (p for p in sorted(out_dir.glob('reference.*')) if p.is_file() and p.suffix.lower() in ('.mp4', '.mkv', '.webm', '.mov')),
        None,
    )
    if candidate is not None:
        return candidate
    raise UserFacingError('参考视频链接下载失败，建议先保存到本地后直接拖入 MP4', code='download_failed')


def vision_readiness() -> dict[str, Any]:
    """Check whether the user's configured model supports image/frame understanding."""
    try:
        from backend.services.studio import vision_settings
        eff = vision_settings.effective()
        pub = vision_settings.public(eff)
        model = (eff.get('model') or '').strip()
        ready = bool(pub.get('available') or (eff.get('base_url') and model))
        return {'vision_capable': ready, 'model': model}
    except Exception as exc:
        _cl().logger.debug('vision_readiness probe failed (%s: %s)', type(exc).__name__, exc)
        return {'vision_capable': False, 'model': ''}


def _recover_layers(rows):
    """Keep independent valid roles when a model misestimates a display metric."""
    from math import isfinite

    from pydantic import ValidationError

    from .style_document import TextLayer

    result = {}
    for row in rows[:2]:
        if not isinstance(row, dict):
            continue
        try:
            layer = TextLayer.model_validate(row)
        except ValidationError as exc:
            corrected = dict(row)
            for error in exc.errors():
                field = error['loc'][0]
                value = row.get(field)
                if field not in ('size', 'weight', 'width_scale', 'track_em', 'stroke_px'):
                    continue
                if type(value) not in (int, float) or (isinstance(value, float) and not isfinite(value)):
                    continue
                bound = {'greater_than_equal': 'ge', 'less_than_equal': 'le'}.get(error['type'])
                if bound and (value > 0 or field == 'track_em'):
                    corrected[field] = error['ctx'][bound]
            try:
                layer = TextLayer.model_validate(corrected)
            except ValidationError:
                continue
        result.setdefault(layer.role, layer)
    return list(result.values())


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
            if field == 'layers' and isinstance(data.get(field), list):
                salvaged[field] = _recover_layers(data[field])
                continue
            if field not in data:
                continue
            try:
                cl.StyleBlueprint.model_validate({field: data[field]})
                salvaged[field] = data[field]
            except ValidationError:
                continue
        return cl.StyleBlueprint.model_validate(salvaged).normalized()


_TIMING_SHEET_PROMPT = """
IMPORTANT: Image 6 is ONLY a timing strip of 60 frames at 100 ms intervals from
the start, read left to right in six rows of ten (0-based indices 0-59, ignore black padding). Do NOT include it in letter_samples.
Add "rhythm":{"transitions":0,"word_pop_ms":0,"emoji_delay_ms":0,"emoji_pop_ms":0,
"tilt_delta_deg":0}. Count visible subtitle transitions, ignore scene cuts. Estimate
typical duration of a single word bouncing in (100-400 ms), delay of emoji relative
to associated line onset (0-600 ms), duration of its pop (100-400 ms), and initial
rotation relative to settled text (-8..8 clockwise degrees). Only report effects
seen repeatedly. Do not infer bounce from changes in word length. Zero if uncertain.
Inside rhythm add "icons":[{"line":18,"onset":19,"side":"above","height":0.07}].
Use actual frame indices for line start and first associated emoji. Height as a fraction
of the video height (exclude padding). One per distinct subtitle change, in time order.
Only caption-linked emoji, never props, watermarks or background. Omit if none.
For rhythmic word reveals add "pops":[{"start":12,"settled":14}] to rhythm.
Only track the SAME word changing size, never a cut or replacement. Examples describe
schema only. Report an empty array unless actually observed.
Inside rhythm optionally add "heading_window":[first,last] with inclusive 0-based strip
indices ONLY for an independent headline matching a title layer. Require a visible
onset or a clear disappearance followed by at least 4 absent frames, never infer a
cutoff from the strip ending. Exclude channel marks, scene text and dialogue.
If the reference repeatedly changes type family WITHIN dialogue, also report
"focus_font":"serif"|"sans"|"mono" and "focus_frames":[...] in rhythm, using
distinct 1-based still numbers (1-5) showing that contrasting family on emphasis.
Also use focus_frames for a repeated weight or italic contrast without family change.
Report only changed properties: focus_weight (100-900), focus_italic (boolean).
For a bounce ONLY on emphasized words give focus_pops as start/settled pairs like
pops, with two distinct observed pulses. Do not double count in pops.
Only for at least two different lines. Omit if uncertain.
For a separately timed kicker label use kicker_window under the same constraints
as heading_window. Never infer it from a dialogue line or copy the source name."""

_HARD_STOP_MODEL_CODES = frozenset({
    'vision_unsupported',
    'authentication',
    'llm_auth_invalid',
    'llm_not_configured',
    'insufficient_quota',
    'permission_denied',
    'refused',
})


def _is_vision_unsupported_error(exc: Exception) -> bool:
    code = getattr(exc, 'code', None)
    if code == 'vision_unsupported':
        return True
    from backend.services.studio.intelligence import _VISION_REJECT_400_TOKENS

    msg = str(exc or '').lower()
    http_status = getattr(exc, 'http_status', None)
    if http_status == 400 and any(tok in msg for tok in _VISION_REJECT_400_TOKENS):
        return True
    return any(tok in msg for tok in (
        'does not support image',
        'does not support vision',
        'not support image',
        'not support vision',
        'vision is not supported',
        '不支持图片',
        '不支持图像',
        '不支持视觉',
        '不支持多模态',
    ))


def _is_hard_stop_model_error(exc: Exception) -> bool:
    if _is_vision_unsupported_error(exc):
        return True
    if getattr(exc, 'http_status', None) in {401, 402, 403}:
        return True
    return getattr(exc, 'code', None) in _HARD_STOP_MODEL_CODES


def _raise_model_user_error(exc: Exception) -> None:
    if _is_vision_unsupported_error(exc):
        raise UserFacingError(
            '当前配置的模型不支持图片/视觉分析，请切换支持视觉的模型，或改用纯文字描述克隆风格',
            code='vision_unsupported',
        ) from exc
    if isinstance(exc, UserFacingError):
        raise exc
    from backend.core.sentry_setup import studio_error_code

    raw_code = getattr(exc, 'code', None)
    code = raw_code if isinstance(raw_code, str) and raw_code else studio_error_code(exc)
    if code == 'unexpected':
        code = 'vision_failed'
    raise UserFacingError('风格分析模型调用失败，请检查 AI 模型配置后重试', code=code) from exc


def _build_blueprint_content(
    base_prompt: str,
    *,
    frames: list[Path],
    prompt_hint: str,
    depth_mode: Literal['auto', 'on', 'off'],
    sheet: bytes | None,
) -> list[dict[str, Any]]:
    content: list[dict[str, Any]] = [{'type': 'text', 'text': base_prompt + (_TIMING_SHEET_PROMPT if sheet else '')}]
    if prompt_hint.strip():
        content.append({'type': 'text', 'text': f'User preference: {prompt_hint.strip()}'})
    if depth_mode == 'on':
        content.append({'type': 'text', 'text': 'Set depth_enabled=true (3D text behind speaker).'})
    elif depth_mode == 'off':
        content.append({'type': 'text', 'text': 'Set depth_enabled=false.'})
    for fp in frames[:5 if sheet else 6]:
        b64 = base64.b64encode(fp.read_bytes()).decode('ascii')
        content.append({'type': 'image_url', 'image_url': {'url': f'data:image/jpeg;base64,{b64}'}})
    if sheet:
        b64 = base64.b64encode(sheet).decode('ascii')
        content.append({'type': 'image_url', 'image_url': {'url': f'data:image/jpeg;base64,{b64}'}})
    return content


def infer_blueprint(
    *,
    frames: list[Path],
    reference_video: Path | None = None,
    prompt_hint: str = '',
    depth_mode: Literal['auto', 'on', 'off'] = 'auto',
    vision_caller: Callable[..., dict] | None = None,
):
    """Call Vision LLM (or text LLM when no reference frames) to extract a structured StyleBlueprint."""
    cl = _cl()
    from .reference_motion import timing_sheet

    sheet = timing_sheet(reference_video) if reference_video and len(frames) >= 6 else None
    raw: dict[str, Any] = {}

    if not frames and vision_caller is None:
        # Prompt-only clone (source_kind='none'): prefer text LLM so text-only models work cleanly.
        from backend.services.studio import intelligence as intel

        text_parts = [cl._BLUEPRINT_PROMPT]
        if depth_mode == 'on':
            text_parts.append('Set depth_enabled=true (3D text behind speaker).')
        elif depth_mode == 'off':
            text_parts.append('Set depth_enabled=false.')
        text_prompt = '\n'.join(text_parts)
        text_input = prompt_hint.strip() or 'Generate a modern video caption style blueprint.'
        try:
            res = intel.text_json(text_prompt, text_input)
            if isinstance(res, dict):
                raw = res
        except Exception as text_exc:
            if intel.ready():
                cl.logger.warning('Style cloner text_json failed (%s); falling back to vision_call', text_exc)
                content = _build_blueprint_content(
                    cl._BLUEPRINT_PROMPT, frames=[], prompt_hint=prompt_hint, depth_mode=depth_mode, sheet=None,
                )
                try:
                    res = intel.vision_call(content)
                    if isinstance(res, dict):
                        raw = res
                except Exception as vis_exc:
                    cl.logger.warning('Style cloner vision_call fallback failed: %s', vis_exc)
                    _raise_model_user_error(vis_exc)
            else:
                cl.logger.warning('Style cloner text_json failed: %s', text_exc)
                _raise_model_user_error(text_exc)
    else:
        caller = vision_caller
        if caller is None:
            from backend.services.studio.intelligence import vision_call
            caller = vision_call

        content = _build_blueprint_content(
            cl._BLUEPRINT_PROMPT, frames=frames, prompt_hint=prompt_hint, depth_mode=depth_mode, sheet=sheet,
        )
        try:
            res = caller(content)
            if isinstance(res, dict):
                raw = res
        except Exception as exc:
            if sheet is not None and not _is_hard_stop_model_error(exc):
                cl.logger.warning(
                    'Style cloner vision_call with timing sheet failed (%s); retrying with stills only', exc,
                )
                sheet = None
                stills_content = _build_blueprint_content(
                    cl._BLUEPRINT_PROMPT, frames=frames, prompt_hint=prompt_hint, depth_mode=depth_mode, sheet=None,
                )
                try:
                    res = caller(stills_content)
                    if isinstance(res, dict):
                        raw = res
                except Exception as retry_exc:
                    cl.logger.warning('Style cloner stills-only retry failed: %s', retry_exc)
                    _raise_model_user_error(retry_exc)
            else:
                cl.logger.warning('Style cloner vision_call failed: %s', exc)
                _raise_model_user_error(exc)

    from .font_fit import match_letters

    raw = dict(raw)
    depth_frames = raw.pop('depth_frames', [])
    if depth_mode == 'auto' and sheet:
        confirmed = {n for n in depth_frames if type(n) is int and 1 <= n <= 5} if isinstance(depth_frames, list) else set()
        if len(confirmed) < 2:
            raw['depth_enabled'] = False
    rhythm = raw.pop('rhythm', None)
    italic = raw.pop('caption_italic', False)
    weight = raw.pop('caption_weight', None)
    samples = raw.pop('letter_samples', [])
    if sheet and isinstance(samples, list):
        samples = [item for item in samples if isinstance(item, dict)
                   and type(item.get('frame')) is int and 1 <= item['frame'] <= 5]
    raw.pop('matched_face', None)
    raw.pop('matched_frames', None)
    raw.pop('angle_pattern', None)
    if isinstance(samples, list):
        raw['angle_pattern'] = [
            round(e['angle'])
            for e in samples[:6]
            if isinstance(e, dict) and isinstance(e.get('angle'), (int, float)) and -10 <= e['angle'] <= 10
        ]
    raw.pop('fit_error', None)
    bp = cl._safe_validate_blueprint(raw)
    if frames:
        from .geometry import calibrate_caption, calibrate_colors

        try:
            bp = calibrate_colors(bp, frames, samples)
            if 'caption_px' in raw:
                bp = calibrate_caption(bp, frames)
            bp = match_letters(bp, frames, samples)
        except Exception as cal_exc:
            cl.logger.warning('Style cloner local calibration skipped (%s: %s)', type(cal_exc).__name__, cal_exc)
    from .rhythm import enrich, heading_outline, recurring_heading
    try:
        spec = enrich(bp.resolved_caption_spec(), bp, frames, samples, weight, rhythm if sheet else None, sheet)
    except Exception as enrich_exc:
        cl.logger.warning('Style cloner rhythm enrich skipped (%s: %s)', type(enrich_exc).__name__, enrich_exc)
        spec = bp.resolved_caption_spec()
    if italic is True:
        spec = spec.model_copy(update={'font': spec.font.model_copy(update={'italic': True})})
    if bp.layers and frames:
        try:
            observed = frames[:5] if sheet else frames
            layers = [heading_outline(layer, observed) for layer in bp.layers if recurring_heading(layer, observed)]
            if any(layer.role == 'title' for layer in bp.layers) and not any(layer.role == 'title' for layer in layers):
                bp = bp.model_copy(update={'layers': [], 'header_style': 'none'})
            else:
                # Adjacent labels in a shared lower third can fall just outside
                # the high-confidence part of the plate measurement.
                title = next((l for l in layers if l.role == 'title' and l.plate), None)
                if title:
                    layers = [
                        l.model_copy(update={'plate': title.plate})
                        if l.role == 'kicker' and not l.plate and l.color == title.color
                        and abs(l.y-title.y) < .065 and l.align == title.align else l
                        for l in layers
                    ]
                bp = bp.model_copy(update={'layers': layers})
        except Exception as layer_exc:
            cl.logger.warning('Style cloner layer calibration skipped (%s: %s)', type(layer_exc).__name__, layer_exc)
    if reference_video and frames:
        from .reference_motion import analyze
        try:
            curve = analyze(reference_video, frames, samples, bp)
            if curve:
                spec = spec.model_copy(update={'motion': spec.motion.model_copy(update={'curve': curve})})
        except Exception as motion_exc:
            cl.logger.warning('Style cloner reference motion analysis skipped (%s: %s)', type(motion_exc).__name__, motion_exc)
    if sheet:
        from .rhythm import type_events
        events = type_events(rhythm)
        title = next((l for l in bp.layers if l.role == "title"), None)
        if title and frames:
            from PIL import Image, ImageColor
            from .rhythm import card_run

            try:
                with Image.open(frames[0]) as first:
                    evidence = card_run(title, bp.accent_color, sheet, first.width / first.height)
            except (OSError, ValueError):
                # Timing is optional. A corrupt strip must not discard the still-frame style.
                evidence = None
            if evidence:
                plate, window = evidence
                if window:
                    events["heading_ms"] = window
                red, green, blue = ImageColor.getrgb(plate)
                ink = "#14151A" if red*.213 + green*.715 + blue*.072 > 145 else "#FFFFFF"
                layers = [
                    layer.model_copy(update={"plate": plate, "color": ink, "stroke_px": 0})
                    if layer.role == "title" or (layer.align == title.align and abs(layer.y-title.y)<.065)
                    else layer for layer in bp.layers
                ]
                bp = bp.model_copy(update={"layers": layers})
        if events:
            spec = spec.model_copy(update={'motion': spec.motion.model_copy(update=events)})
    bp = bp.model_copy(update={'caption_spec': spec})
    if depth_mode == 'on':
        bp = bp.model_copy(update={'depth_enabled': True})
    elif depth_mode == 'off':
        bp = bp.model_copy(update={'depth_enabled': False})
    return bp


def _merge_blueprint_delta(current, delta: dict[str, Any]):
    from .style_document import StyleDocument

    return StyleDocument.from_blueprint(current).apply(delta).blueprint()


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
    prompt = (
        'Edit the current style. Return only changed fields, using caption_spec for captions. '
        'Use backdrop.mode none to remove a box, follow_accent true to link its color. '
        'Preserve all unrelated fields.\n'
        f'Current blueprint JSON:\n{current.model_dump_json()}\n\n'
        f'User refinement request: {text}\n'
        'Return a partial JSON object only.'
    )
    if vision_caller is None:
        from backend.services.studio import intelligence as intel

        try:
            res = intel.text_json(prompt, text)
            if isinstance(res, dict) and res:
                return _merge_blueprint_delta(current, res)
        except Exception as text_exc:
            cl.logger.warning('Style refinement text_json failed (%s), trying vision_call', text_exc)
        try:
            res = intel.vision_call([{'type': 'text', 'text': prompt}])
            if isinstance(res, dict) and res:
                return _merge_blueprint_delta(current, res)
        except Exception as exc:
            cl.logger.warning('Style refinement LLM failed, applying local heuristic fallback: %s', exc)
    else:
        try:
            res = vision_caller([{'type': 'text', 'text': prompt}])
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
