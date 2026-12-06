"""H.264 encoder choice: the machine's hardware encoder when it works, else libx264.

A Studio render used to be one libx264 encode per clip on the CPU; with 30+ clips per video that
was most of the run and all of the fan noise. VideoToolbox (macOS) and NVENC / QSV / AMF (Windows,
Linux) encode the same 1080×1920 clip several times faster with almost no CPU. Each candidate is
proven once with a tiny test encode; a failed real encode marks it broken and the caller retries
with libx264. `AUTOCLIP_VIDEO_ENCODER=x264` forces software encoding.
"""
from __future__ import annotations

import json
import logging
import math
import os
import platform
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path

logger = logging.getLogger(__name__)

SOFTWARE = 'libx264'
_PROBE_TIMEOUT_SECONDS = 6
_lock = threading.Lock()
_chosen: str | None = None
_broken: set[str] = set()


def _cache_enabled() -> bool:
    if os.getenv('AUTOCLIP_DISABLE_ENCODER_PROBE_CACHE') == '1':
        return False
    if 'PYTEST_CURRENT_TEST' in os.environ and os.getenv('AUTOCLIP_ENABLE_ENCODER_PROBE_CACHE_IN_TESTS') != '1':
        return False
    return True


def _default_cache_path() -> Path:
    try:
        from backend.core.desktop_config import get_desktop_data_dir
        base = Path(get_desktop_data_dir())
    except Exception:  # noqa: BLE001
        base = Path(os.getenv('AUTOCLIP_DATA_DIR', str(Path.home() / 'Library/Application Support/AutoClip')))
    return base / 'encoder_probe_cache.json'


def _host_fingerprint(ffmpeg: str, candidates: list[str]) -> dict:
    stat_sig = ''
    try:
        st = Path(ffmpeg).stat()
        stat_sig = f'{st.st_size}:{int(st.st_mtime)}'
    except OSError:
        stat_sig = ''
    return {
        'platform': sys.platform,
        'machine': platform.machine(),
        'ffmpeg': str(ffmpeg),
        'ffmpeg_stat': stat_sig,
        'candidates': list(candidates),
    }


def _read_cache(cache_path: Path, fingerprint: dict) -> dict | None:
    if not cache_path.is_file():
        return None
    try:
        data = json.loads(cache_path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or data.get('fingerprint') != fingerprint:
        return None
    enc = data.get('encoder')
    if not isinstance(enc, str) or not enc:
        return None
    return data


def _write_cache(cache_path: Path, fingerprint: dict, chosen: str, broken: set[str]) -> None:
    try:
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            'fingerprint': fingerprint,
            'encoder': chosen,
            'broken': sorted(broken),
            'probed_at': round(time.time(), 3),
        }
        tmp = cache_path.with_name(f'{cache_path.name}.{uuid.uuid4().hex[:8]}.tmp')
        try:
            tmp.write_text(json.dumps(payload, ensure_ascii=False), encoding='utf-8')
            os.replace(tmp, cache_path)
        finally:
            tmp.unlink(missing_ok=True)
    except OSError as exc:
        logger.debug('Skipping encoder probe cache write: %s', exc)


def _candidates() -> list[str]:
    if sys.platform == 'darwin':
        return ['h264_videotoolbox']
    return ['h264_nvenc', 'h264_qsv', 'h264_amf']


def _works(ffmpeg: str, encoder: str) -> bool:
    cmd = [ffmpeg, '-v', 'error', '-f', 'lavfi', '-i', 'color=c=black:s=320x568:r=30:d=0.2',
           *_args(encoder, 320, 568), '-f', 'null', '-']
    try:
        return subprocess.run(cmd, capture_output=True, timeout=_PROBE_TIMEOUT_SECONDS).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def probe_and_cache_encoder(*, force: bool = False, cache_path: Path | None = None) -> dict:
    """Probe hardware encoders (0.2s synthetic encode) and persist the result keyed by host fingerprint."""
    global _chosen
    if os.getenv('AUTOCLIP_VIDEO_ENCODER', '').strip().lower() in ('x264', 'libx264', 'software'):
        return {'encoder': SOFTWARE, 'source': 'env_override', 'cached': False}
    use_cache = cache_path is not None or _cache_enabled()
    target_cache = cache_path or _default_cache_path()
    with _lock:
        from backend.utils.ffmpeg_utils import get_ffmpeg_path
        ffmpeg = get_ffmpeg_path()
        cands = _candidates()
        fp = _host_fingerprint(ffmpeg, cands)
        if use_cache and not force:
            cached = _read_cache(target_cache, fp)
            if cached is not None:
                cached_broken = {str(b) for b in (cached.get('broken') or []) if isinstance(b, str)}
                _broken.update(cached_broken)
                enc = str(cached.get('encoder') or SOFTWARE)
                if enc == SOFTWARE or (enc in cands and enc not in _broken):
                    _chosen = enc
                    logger.info('Video encoder (cached): %s', _chosen)
                    return {'encoder': _chosen, 'source': 'cache', 'cached': True, 'broken': sorted(_broken)}
        if force:
            _chosen = None
        _chosen = next((name for name in cands if name not in _broken and _works(ffmpeg, name)), SOFTWARE)
        logger.info('Video encoder: %s', _chosen)
        if use_cache:
            _write_cache(target_cache, fp, _chosen, _broken)
        return {'encoder': _chosen, 'source': 'probed', 'cached': False, 'broken': sorted(_broken)}


def warm_up_encoder_probe() -> None:
    """Best-effort non-blocking first-launch hardware encoder warm-up."""
    if os.getenv('AUTOCLIP_VIDEO_ENCODER', '').strip().lower() in ('x264', 'libx264', 'software'):
        return
    if not _cache_enabled():
        return
    threading.Thread(target=probe_and_cache_encoder, name='encoder-probe', daemon=True).start()


def encoder() -> str:
    """The encoder to use now (cached on disk by host fingerprint, probed once per machine/ffmpeg)."""
    global _chosen
    if os.getenv('AUTOCLIP_VIDEO_ENCODER', '').strip().lower() in ('x264', 'libx264', 'software'):
        return SOFTWARE
    with _lock:
        if _chosen is not None and _chosen not in _broken:
            return _chosen
    return str(probe_and_cache_encoder().get('encoder') or SOFTWARE)


def mark_broken(name: str, *, cache_path: Path | None = None) -> None:
    global _chosen
    if name != SOFTWARE:
        with _lock:
            _broken.add(name)
            if _chosen == name:
                _chosen = SOFTWARE
            broken_snapshot = set(_broken)
        logger.warning('Hardware encoder %s failed; using libx264 from now on', name)
        use_cache = cache_path is not None or _cache_enabled()
        if use_cache:
            try:
                from backend.utils.ffmpeg_utils import get_ffmpeg_path
                ffmpeg = get_ffmpeg_path()
                cands = _candidates()
                _write_cache(cache_path or _default_cache_path(), _host_fingerprint(ffmpeg, cands), SOFTWARE, broken_snapshot)
            except Exception:  # noqa: BLE001
                pass


STANDARD_FPS = (24, 25, 30, 50, 60)
DEFAULT_FPS = 30


def resolve_target_fps(source_fps: float | None) -> int:
    """Snap source framerate to the nearest standard output rate (24/25/30/50/60, capped at 60).

    Missing, non-finite, or implausibly low (<10 fps) probe values fall back to 30 fps.
    """
    if source_fps is None:
        return DEFAULT_FPS
    try:
        value = float(source_fps)
    except (TypeError, ValueError):
        return DEFAULT_FPS
    if not math.isfinite(value) or value < 10.0:
        return DEFAULT_FPS
    if value >= 55.0:
        return 60
    return min(STANDARD_FPS, key=lambda rate: abs(rate - value))


def _bitrate(width: int, height: int, fps: int = 30) -> int:
    # ~0.13 bits per pixel per frame matches libx264 crf 20 on talking-head footage (8 Mbps at 1080×1920@30).
    effective_fps = max(24, int(fps) if fps else DEFAULT_FPS)
    return max(1_500_000, int(width * height * effective_fps * 0.13))


# Vertical Street and the interview packs that use it. 720p with a sub-megabit rate
# looked soft on a two-minute clip; production packs held up at 1080×1920 around 2 Mbps.
STREET_INTERVIEW_SIZE = (1080, 1920)
STREET_INTERVIEW_BITRATE = 2_000_000
_HTML_NOT_STREET = frozenset({'editorial', 'news', 'cinema'})


def _street_interview(visual: str | None, packaging: str | None) -> bool:
    """Street vertical, including classic interview packaging that is not another HTML style."""
    if visual == 'street' or packaging == 'street':
        return True
    return packaging == 'interview_zh' and visual not in _HTML_NOT_STREET


def _args(name: str, width: int, height: int, *, rate: int | None = None, fps: int = DEFAULT_FPS) -> list[str]:
    if rate is None:
        rate = _bitrate(width, height, fps=fps)
        vbr = ['-b:v', str(rate), '-maxrate', str(int(rate * 1.5)), '-bufsize', str(rate * 2)]
        software = ['-c:v', SOFTWARE, '-preset', 'veryfast', '-crf', '20', '-pix_fmt', 'yuv420p']
    else:
        # Cap and target are the same so a flat Street frame cannot drift above the band,
        # and ABR (not CRF) keeps a two-minute clip from collapsing into a tiny file.
        vbr = ['-b:v', str(rate), '-maxrate', str(rate), '-bufsize', str(rate * 2)]
        software = ['-c:v', SOFTWARE, '-preset', 'veryfast', *vbr, '-pix_fmt', 'yuv420p']
    if name == 'h264_videotoolbox':
        return ['-c:v', name, *vbr, '-profile:v', 'high', '-pix_fmt', 'yuv420p']
    if name == 'h264_nvenc':
        return ['-c:v', name, '-preset', 'p4', '-rc', 'vbr', '-cq', '21', *vbr, '-pix_fmt', 'yuv420p']
    if name == 'h264_qsv':
        return ['-c:v', name, '-preset', 'medium', '-global_quality', '21', *vbr, '-pix_fmt', 'nv12']
    if name == 'h264_amf':
        return ['-c:v', name, '-quality', 'balanced', '-rc', 'vbr_peak', *vbr, '-pix_fmt', 'yuv420p']
    return software


def h264_args(width: int, height: int, name: str | None = None, *, fps: int = DEFAULT_FPS) -> list[str]:
    """Video codec arguments (codec, rate control, pixel format) for one encode."""
    return _args(name or encoder(), width, height, fps=fps)


def packaging_h264_args(
    width: int,
    height: int,
    *,
    visual: str | None = None,
    packaging: str | None = None,
    name: str | None = None,
    fps: int = DEFAULT_FPS,
) -> list[str]:
    """Shared talking-head rate, or the Street / interview 1080×1920 profile scaled for >30fps."""
    if (width, height) == STREET_INTERVIEW_SIZE and _street_interview(visual, packaging):
        scaled = max(STREET_INTERVIEW_BITRATE, int(round(STREET_INTERVIEW_BITRATE * (fps / DEFAULT_FPS))))
        return _args(name or encoder(), width, height, rate=scaled, fps=fps)
    return h264_args(width, height, name, fps=fps)


def run_with_fallback(build, run):
    """Run `run(build(name))`; if a hardware encode fails, mark it broken and retry with libx264.

    `build(name)` returns the ffmpeg command for that encoder; `run(cmd)` returns a completed process.
    """
    name = encoder()
    if name == SOFTWARE:
        return run(build(name))
    try:
        proc = run(build(name))
    except (subprocess.TimeoutExpired, OSError):
        proc = None  # a stalled hardware encoder: software encoding still gets its chance
    if proc is None or proc.returncode:
        retry = run(build(SOFTWARE))
        # Only blame the hardware encoder when software succeeds on the same input; a bad source
        # or filter graph fails both and must not disable hardware encoding for the session.
        if not retry.returncode:
            mark_broken(name)
        return retry
    return proc
