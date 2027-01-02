"""HTML overlay capture and the ffv1 movie that follows it.

The page contract is ``setData`` / ``renderFrame`` / ``occupiedRects``. ``renderFrame``
returns a state hash. A frame whose hash matches the previous one is not captured
again. Two pages run at once, each owning a contiguous range of frames.

The overlay is ffv1 with alpha. The picture encode is ``video_encoder.run_with_fallback``:
it probes NVENC, QSV, AMF or VideoToolbox and retries libx264 veryfast. This module
does not choose that encoder. Capture and the ffv1 encode share one clip budget.
A failed encode deletes its partial file. The caller downgrades to classic.
"""
from __future__ import annotations

import asyncio
import contextvars
import hashlib
import json
import logging
import os
import subprocess
import sys
import tempfile
import threading
import time
from dataclasses import dataclass
from pathlib import Path

from backend.core.project_cancellation import JobStopped, ProjectDeleted, ServiceRestarted
from backend.services.studio.features import flag_enabled
from backend.services.studio.template_telemetry import host_facts, render_event
from backend.services.video_encoder import SOFTWARE

logger = logging.getLogger(__name__)

PAGES = 2
OVERLAY_CACHE_BYTES = 512 * 1024 * 1024


@dataclass
class OverlayJob:
    """A captured overlay, or a classic result. ``path`` is local and never logged."""

    path: Path | None
    template: str
    downgraded: bool
    downgrade_reason: str
    failure_reason: str
    outcome: str
    requested_template: str = 'classic'
    duration_ms: int = 0
    error_detail: str | None = None


class OverlayEncodeError(RuntimeError):
    """Encoder or capture failure. ``reason`` is an enum. The message is that enum."""

    def __init__(self, reason: str):
        self.reason = reason if reason in {'capture', 'encode', 'runtime', 'timeout', 'unknown'} else 'unknown'
        super().__init__(self.reason)


class HtmlRetry(Exception):
    """The overlay picture failed. Retry the clip once as classic packaging."""


def templates_requested(features: dict | None) -> bool:
    return flag_enabled(features, 'pkg_templates_v1')


def skipped_event(reason: str, *, template: str = 'classic', flow_id: str | None = None, strategy_id: str | None = None) -> dict:
    """Flag off or a non-HTML template. This is not a failed export."""
    return render_event({
        'template': template,
        'encoder': SOFTWARE,
        'downgraded': reason not in {'none', 'flag_off'},
        'downgrade_reason': reason,
        'failure_reason': 'none',
        'outcome': 'downgraded' if reason not in {'none', 'flag_off'} else 'completed',
        'flow_id': flow_id,
        'strategy_id': strategy_id,
        **host_facts(),
    })


def split_indices(count: int, pages: int = PAGES) -> list[list[int]]:
    """Contiguous ranges for ``pages`` parallel captures. Empty input yields nothing."""
    if count <= 0:
        return []
    pages = max(1, min(pages, count))
    size = (count + pages - 1) // pages
    return [list(range(start, min(count, start + size))) for start in range(0, count, size)]


def collapse_hashes(hashes: list[str]) -> list[dict]:
    """One record per run of identical hashes. ``count`` is how many frames that PNG covers."""
    runs: list[dict] = []
    for index, digest in enumerate(hashes):
        if runs and runs[-1]['hash'] == digest:
            runs[-1]['count'] += 1
            continue
        runs.append({'index': index, 'hash': digest, 'count': 1})
    return runs


DENSE_ANIM_MIN_FRAMES = 180
DENSE_ANIM_CONSECUTIVE = 24
DENSE_ANIM_STRIDE = 5


def extract_exact_frames(fill: dict | None, frame_count: int, fps: int) -> frozenset[int]:
    """Collect frame indexes where captions, cards, or numbers change so dense quantization never shifts them."""
    if frame_count <= 0 or fps <= 0:
        return frozenset()
    last_idx = frame_count - 1
    exact: set[int] = {0, last_idx}
    if not isinstance(fill, dict):
        return frozenset(exact)

    def _add_sec(val: object) -> None:
        try:
            idx = int(round(float(val) * fps))
        except (TypeError, ValueError):
            return
        if 0 <= idx <= last_idx:
            exact.add(idx)

    def _add_frame(val: object) -> None:
        try:
            idx = int(val)
        except (TypeError, ValueError):
            return
        if 0 <= idx <= last_idx:
            exact.add(idx)

    for moment in fill.get('moments') or []:
        if not isinstance(moment, dict):
            continue
        _add_sec(moment.get('t0'))
        _add_sec(moment.get('t1'))
        for seg in moment.get('zh') or []:
            if isinstance(seg, dict):
                _add_sec(seg.get('t0'))
                _add_sec(seg.get('t1'))
    for screen in fill.get('screens') or []:
        if isinstance(screen, dict):
            _add_sec(screen.get('t0'))
            _add_sec(screen.get('t1'))
    for word in fill.get('words') or []:
        if isinstance(word, dict):
            _add_frame(word.get('start_frame'))
            _add_frame(word.get('end_frame'))
    for card in fill.get('gloss') or []:
        if isinstance(card, dict):
            _add_frame(card.get('start_frame'))
            _add_frame(card.get('end_frame'))
    number = fill.get('number')
    if isinstance(number, dict):
        _add_frame(number.get('start_frame'))
        _add_frame(number.get('end_frame'))
        _add_frame(number.get('hold_frame'))
    for iv in fill.get('automotion_intervals') or []:
        if isinstance(iv, dict):
            _add_frame(iv.get('start_frame'))
            _add_frame(iv.get('end_frame'))
    return frozenset(exact)


async def capture_changed(
    frame_count: int,
    fps: int,
    render,
    shoot,
    pages: int = PAGES,
    *,
    out_dir: Path | None = None,
    exact_frames: frozenset[int] | set[int] | None = None,
    dense_threshold: int = DENSE_ANIM_CONSECUTIVE,
    dense_stride: int = DENSE_ANIM_STRIDE,
) -> list[dict]:
    """Capture only frames whose hash differs from the previous frame on that page.

    ``render(page, time_seconds)`` returns the hash. ``shoot(page, index)`` returns PNG bytes
    or a ``Path`` already written to disk. When ``out_dir`` is provided, PNG bytes are flushed
    immediately to ``out_dir/<index:05d>.png`` so 1080x1920 RGBA buffers do not accumulate in RAM.

    Adaptive dense-animation quantization: sparse cue-driven templates never produce
    ``dense_threshold`` consecutive unique hashes and stay 100% 30fps exact. Continuous
    per-frame animations (e.g. a moving progress needle on a 52s clip) automatically step
    by ``dense_stride`` between ``exact_frames`` boundaries while preserving exact
    ``sum(count) == frame_count`` and frame-accurate subtitle/card transitions.
    """
    if fps <= 0:
        raise OverlayEncodeError('capture')

    allow_quantize = (
        exact_frames is not None
        and frame_count >= DENSE_ANIM_MIN_FRAMES
        and dense_threshold > 0
        and dense_stride > 1
    )
    pinned = exact_frames or frozenset()

    async def one(ordinal: int, indices: list[int]) -> list[dict]:
        frames: list[dict] = []
        last = None
        consecutive_changes = 0
        dense_active = False
        last_shot_index = -10**9
        chunk_end = indices[-1] if indices else -1
        for index in indices:
            if (
                dense_active
                and frames
                and index != chunk_end
                and index not in pinned
                and (index - last_shot_index) < dense_stride
            ):
                frames[-1]['count'] += 1
                continue
            digest = await render(ordinal, index / fps)
            if not isinstance(digest, str) or not digest:
                raise OverlayEncodeError('capture')
            if frames and digest == last:
                frames[-1]['count'] += 1
                consecutive_changes = 0
                continue
            consecutive_changes += 1
            if allow_quantize and not dense_active and consecutive_changes >= dense_threshold:
                dense_active = True
            png = await shoot(ordinal, index)
            if out_dir is not None and isinstance(png, (bytes, bytearray)):
                target = out_dir / f'{int(index):05d}.png'
                target.write_bytes(png)
                png = target
            frames.append({'index': index, 'hash': digest, 'count': 1, 'png': png})
            last = digest
            last_shot_index = index
        return frames

    groups = await asyncio.gather(*(one(ordinal, chunk) for ordinal, chunk in enumerate(split_indices(frame_count, pages))))
    return [frame for group in groups for frame in group]


def budget_seconds(duration: float = 0.0) -> float:
    """Per-clip overlay budget. ``AUTOCLIP_TEMPLATE_BUDGET_SEC`` overrides the default.

    Base budget is 90s for clips <= 30s; longer continuous-animation clips (e.g. 52s
    podcast_dark dial needle) scale smoothly up to 240s so published remote templates
    do not silently downgrade to classic on normal hardware.
    """
    env_raw = os.getenv('AUTOCLIP_TEMPLATE_BUDGET_SEC', '').strip()
    if env_raw:
        try:
            value = float(env_raw)
        except ValueError:
            return 90.0
        if 1 <= value <= 600:
            return value
        return 90.0
    dur = max(0.0, float(duration or 0.0))
    if dur <= 20.0:
        return 90.0
    return min(300.0, round(90.0 + (dur - 20.0) * 5.0, 1))


def overlay_cache_limit() -> int:
    """Bytes kept under one project's overlay folder. The file just written stays."""
    raw = os.getenv('AUTOCLIP_OVERLAY_CACHE_BYTES', '').strip()
    if not raw:
        return OVERLAY_CACHE_BYTES
    try:
        value = int(raw)
    except ValueError:
        return OVERLAY_CACHE_BYTES
    if value < 1:
        return OVERLAY_CACHE_BYTES
    return value


def _progress_bar(template: str, offset: float, total: float, width: int, height: int) -> str:
    """A bar whose width follows the clip clock. It is not part of the captured overlay.

    ``renderFrame`` used to bake the bar into every PNG. ``drawbox`` on ffmpeg 6.1 has no
    ``eval`` option, so ``w='iw*t/D'`` is resolved once at init (``t`` is NAN) and the bar
    is full width from frame 0. ``scale`` does re-evaluate, so a 2px swatch grows each frame.
    ``t`` on that swatch starts at 0 for the scene; ``offset`` is where the scene sits in the clip.
    Street runs from x=0 across the frame. Editorial starts at x=60 and stops at x=1020.
    """
    if total <= 0 or width <= 0 or height <= 0:
        return ''
    from backend.services.studio.templates import registry as template_registry
    if not template_registry.is_html_template(template):
        return ''
    bar_spec = template_registry.get(template).base.progress_bar
    if not bar_spec or not bar_spec.enabled:
        return ''
    off = f'{max(0.0, float(offset)):.3f}'
    dur = f'{max(float(total), 0.001):.3f}'
    bar_h = max(2, int(bar_spec.height) - (int(bar_spec.height) % 2))
    inset_x = int(bar_spec.inset_x)
    x = inset_x if width >= 2 * inset_x + 2 else 0
    span = max(2, int(width) - 2 * x)
    y = max(0, height - int(bar_spec.y_from_bottom))
    color = bar_spec.color
    # Even widths: the composite blends in yuv420, where chroma is shared by pixel pairs.
    grown = f'max(2\\,min({span}\\,2*trunc({span}*(t+{off})/{dur}/2)))'
    return (
        f"{_still(f'color=c={color}:s=2x{bar_h}:r=30:d=1')},"
        f"scale=w='{grown}':h={bar_h}:eval=frame:flags=neighbor[bar];"
        f"[html][bar]overlay=x={x}:y={y}:format=yuv420:eval=frame:shortest=1:eof_action=repeat[paced]"
    )


def _still(source: str) -> str:
    """One generated frame, converted once to the blend format, then repeated.

    The composite runs per output frame. A generator, ``geq`` or a pixel-format conversion
    upstream of ``loop`` runs once; downstream it would run on every frame of every scene.
    """
    return f"{source},trim=end_frame=1,format=yuva420p,loop=loop=-1:size=1:start=0"


def _scrim_filter(width: int, height: int, scrim_spec) -> str:
    """Declarative bottom wash composited once and looped."""
    if not scrim_spec or not scrim_spec.enabled:
        return ''
    scrim_h = min(int(scrim_spec.height), height)
    if scrim_h < 2 or width < 2:
        return ''
    top = max(0, height - scrim_h)
    mid_pct = max(1, min(99, int(round(float(scrim_spec.mid_stop) * 100))))
    mid_a = int(round(float(scrim_spec.mid_alpha) * 100))
    bot_a = int(round(float(scrim_spec.bottom_alpha) * 100))
    delta_a = bot_a - mid_a
    # Commas inside geq belong to the expression, so they are escaped for the filtergraph.
    alpha = (
        f"if(lt(Y\\,H*{mid_pct}/100)\\,255*{mid_a}/{mid_pct}*Y/H\\,"
        f"255*({mid_a}/100+{delta_a}/100*(Y-H*{mid_pct}/100)/(H*{100 - mid_pct}/100)))"
    )
    wash = f"color=c={scrim_spec.color}:s={width}x{scrim_h}:r=1:d=1,format=yuva444p,geq=r='r(X\\,Y)':g='g(X\\,Y)':b='b(X\\,Y)':a='{alpha}'"
    return (
        f"{_still(wash)}[scrim];"
        f"[graded][scrim]overlay=0:{top}:format=yuv420:shortest=1:eof_action=repeat[based];"
    )


def _editorial_scrim(width: int, height: int) -> str:
    """Backwards-compatible helper for the default editorial scrim."""
    from backend.services.studio.templates.spec import ScrimSpec
    return _scrim_filter(width, height, ScrimSpec(enabled=True))


from fractions import Fraction


def _normalize_fps_fraction(fps: int | float | str | Fraction) -> Fraction:
    """Normalize an integer, float, string ('30000/1001'), or Fraction fps into a positive rational."""
    if isinstance(fps, Fraction):
        frac = fps
    elif isinstance(fps, int):
        frac = Fraction(fps, 1)
    elif isinstance(fps, str):
        raw = fps.strip()
        if '/' in raw:
            num, den = raw.split('/', 1)
            frac = Fraction(int(num.strip()), int(den.strip()))
        else:
            frac = Fraction(float(raw)).limit_denominator(1001)
    else:
        frac = Fraction(float(fps)).limit_denominator(1001)
    if frac <= 0:
        raise ValueError(f'Invalid fps: {fps!r}')
    return frac


def _fps_expr(fps: int | float | str | Fraction) -> str:
    frac = _normalize_fps_fraction(fps)
    return str(frac.numerator) if frac.denominator == 1 else f'{frac.numerator}/{frac.denominator}'


def _timebase_expr(fps: int | float | str | Fraction) -> str:
    frac = _normalize_fps_fraction(fps)
    return f'{frac.denominator}/{frac.numerator}'


def composite_tail(
    base_label: str,
    overlay_index: int,
    width: int,
    height: int,
    grade: str,
    *,
    template: str = '',
    offset: float = 0.0,
    total: float = 0.0,
    back_overlay_index: int | None = None,
    matte_index: int | None = None,
    fps: int | float | str | Fraction = 30,
) -> tuple[str, str]:
    """Grade the base, wash any declarative scrim, place overlays (with optional 3-layer subject matte), then any progress bar.

    Every blend is yuv420, the format of the graded picture and of the encode. ``format=auto``
    with a yuva444p layer made ffmpeg convert the looped scrim and the bar on every output frame;
    that and a per-pixel ``colorbalance`` doubled the editorial composite against classic.
    The captured overlay is converted once per captured frame (only caption changes), not per output frame.
    Both base and overlay streams are zero-anchored (`setpts=PTS-STARTPTS`) and aligned onto the
    same rational timebase (`settb`) before `overlay` so non-zero source start PTS and exact frame
    cut boundaries stay frame-accurate.
    """
    from backend.services.studio.templates import registry as template_registry
    fps_s = _fps_expr(fps)
    tb_s = _timebase_expr(fps)
    scrim_spec = template_registry.get(template).base.scrim if template_registry.is_html_template(template) else None
    scrim = _scrim_filter(width, height, scrim_spec) if scrim_spec else ''
    base = '[based]' if scrim else '[graded]'
    if matte_index is not None and back_overlay_index is not None:
        # Full 4-layer depth sandwich: Base -> Back Depth Text -> Foreground Subject Cutout -> Front Captions
        graph = (
            f"[{base_label}]{_grade_prefix(grade)}setpts=PTS-STARTPTS,settb={tb_s},format=yuv420p[graded];"
            f"{scrim}"
            f"{base}split=2[bg_l][fg_l];"
            f"[{back_overlay_index}:v]scale={width}:{height}:flags=lanczos,format=yuva420p[ov_b];"
            f"[ov_b]fps={fps_s},trim=start=0,setpts=PTS-STARTPTS,settb={tb_s}[ov_b_sync];"
            f"[bg_l][ov_b_sync]overlay=0:0:format=yuv420:eof_action=repeat[with_back];"
            f"[{matte_index}:v]scale={width}:{height}:flags=bilinear,format=gray[m_gray];"
            f"[fg_l]format=yuva420p[fg_yuva];"
            f"[fg_yuva][m_gray]alphamerge[fg_cut];"
            f"[with_back][fg_cut]overlay=0:0:format=yuv420:eof_action=repeat[with_fg];"
            f"[{overlay_index}:v]scale={width}:{height}:flags=lanczos,format=yuva420p,fps={fps_s},trim=start=0,setpts=PTS-STARTPTS,settb={tb_s},format=yuva420p[ov];"
            f"[with_fg][ov]overlay=0:0:format=yuv420:eof_action=repeat[html]"
        )
    elif matte_index is not None:
        # 3-layer behind-subject only: Base -> Overlay -> Foreground Subject Cutout
        graph = (
            f"[{base_label}]{_grade_prefix(grade)}setpts=PTS-STARTPTS,settb={tb_s},format=yuv420p[graded];"
            f"{scrim}"
            f"{base}split=2[bg_l][fg_l];"
            f"[{overlay_index}:v]scale={width}:{height}:flags=lanczos,format=yuva420p,fps={fps_s},trim=start=0,setpts=PTS-STARTPTS,settb={tb_s},format=yuva420p[ov];"
            f"[bg_l][ov]overlay=0:0:format=yuv420:eof_action=repeat[with_back];"
            f"[{matte_index}:v]scale={width}:{height}:flags=bilinear,format=gray[m_gray];"
            f"[fg_l]format=yuva420p[fg_yuva];"
            f"[fg_yuva][m_gray]alphamerge[fg_cut];"
            f"[with_back][fg_cut]overlay=0:0:format=yuv420:eof_action=repeat[html]"
        )
    else:
        graph = (
            f"[{base_label}]{_grade_prefix(grade)}setpts=PTS-STARTPTS,settb={tb_s},format=yuv420p[graded];"
            f"{scrim}"
            f"[{overlay_index}:v]scale={width}:{height}:flags=lanczos,format=yuva420p,fps={fps_s},trim=start=0,setpts=PTS-STARTPTS,settb={tb_s},format=yuva420p[ov];"
            # Repeat the last captured frame. shortest=1 would end the scene when the movie is shorter.
            # A longer movie cannot extend the file: the encode command stops at the scene length.
            f"{base}[ov]overlay=0:0:format=yuv420:eof_action=repeat[html]"
        )
    bar = _progress_bar(template, offset, total, width, height)
    if not bar:
        return graph, 'html'
    return graph + ';' + bar, 'paced'


def overlay_frame_count(duration: float, fps: int = 30) -> int:
    """Frames an overlay movie has to cover. Matches the capture length below."""
    return max(1, int(round(max(0.1, float(duration)) * fps)))


def _template_fingerprint(template: str) -> str:
    """Hash the template's page + spec bytes so hot-updates invalidate stale overlay caches."""
    try:
        from backend.services.studio.templates import registry as template_registry
        folder = template_registry.resolve_dir(template)
    except Exception:
        return ''
    h = hashlib.sha256()
    for name in ('template.yaml', 'index.html', 'back.html', 'style.css', 'template.js', 'back.js'):
        path = folder / name
        if path.is_file():
            h.update(name.encode())
            h.update(b'\0')
            h.update(path.read_bytes())
            h.update(b'\0')
    return h.hexdigest()[:12]


def overlay_cache_path(project_id: str, template: str, fill: dict, *, frames: int, entry: str = 'index.html') -> Path:
    """One file per template revision, painted fill and length. The name is a hash, not the caption.

    Length is part of the key. paint_fill drops the cover title, so two captions-off clips of
    one style can share a painted fill once the hook stops growing. The composite repeats
    the last overlay frame and the encode stops at the scene (``-t``). A shorter movie
    must still not be reused for a longer clip.
    """
    from backend.services.studio.store import directory
    blob = json.dumps(fill, ensure_ascii=False, sort_keys=True, separators=(',', ':'))
    fp = _template_fingerprint(template)
    entry_key = '' if entry == 'index.html' else f'|{entry}'
    digest = hashlib.sha256(f'{template}{entry_key}|{fp}|{int(frames)}|{blob}'.encode()).hexdigest()[:20]
    folder = directory(project_id) / 'output' / 'studio' / 'overlays'
    folder.mkdir(parents=True, exist_ok=True)
    return folder / f'{digest}.mkv'


def _stamp(job: OverlayJob, started: float) -> OverlayJob:
    job.duration_ms = max(0, int((time.monotonic() - started) * 1000))
    return job


def _downgrade(
    reason: str,
    *,
    failure: str = 'none',
    requested: str = 'classic',
    error_detail: str | None = None,
) -> OverlayJob:
    if reason == 'none' and failure in {'capture', 'encode'}:
        reason = failure
    if reason == 'rank':
        return OverlayJob(None, 'classic', False, 'rank', 'none', 'skipped', requested_template=requested, error_detail=error_detail)
    downgraded = reason not in {'none', 'flag_off'}
    if reason == 'flag_off':
        outcome = 'completed'
    elif downgraded:
        outcome = 'downgraded'
    else:
        outcome = 'failed' if failure != 'none' else 'completed'
    return OverlayJob(None, 'classic', downgraded, reason, failure, outcome, requested_template=requested, error_detail=error_detail)


def _enforce_overlay_cap(folder: Path, keep: Path | None = None) -> None:
    """Drop concat leftovers and the oldest movies until the folder is under the cap."""
    if not folder.is_dir():
        return
    keep_resolved = None
    if keep is not None:
        try:
            keep_resolved = keep.resolve()
        except OSError:
            keep_resolved = None
    for path in list(folder.iterdir()):
        if not path.is_file():
            continue
        if path.suffix == '.ffconcat' or path.name.endswith('.partial'):
            if keep_resolved is None or path.resolve() != keep_resolved:
                path.unlink(missing_ok=True)
    sized: list[tuple[Path, int]] = []
    total = 0
    for path in folder.glob('*.mkv'):
        if not path.is_file():
            continue
        try:
            size = path.stat().st_size
        except OSError:
            continue
        sized.append((path, size))
        total += size
    limit = overlay_cache_limit()
    if total <= limit:
        return
    for path, size in sorted(sized, key=lambda item: item[0].stat().st_mtime):
        try:
            if keep_resolved is not None and path.resolve() == keep_resolved:
                continue
        except OSError:
            continue
        path.unlink(missing_ok=True)
        total -= size
        if total <= limit:
            break


def _cache_usable(path: Path) -> bool:
    """A reusable overlay is a finished ffv1 movie with alpha, not a partial write."""
    if not path.is_file():
        return False
    try:
        if path.stat().st_size <= 0:
            return False
        from backend.utils.ffmpeg_utils import get_ffprobe_path
        probe = subprocess.run(
            [get_ffprobe_path(), '-v', 'error', '-select_streams', 'v:0',
             '-show_entries', 'stream=codec_name,pix_fmt', '-of', 'csv=p=0', str(path)],
            capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=10,
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    return probe.returncode == 0 and probe.stdout.strip() == 'ffv1,yuva444p'


def _overlay_duration(path: Path) -> float | None:
    """Container seconds, or None when the movie cannot be timed."""
    try:
        from backend.utils.ffmpeg_utils import get_ffprobe_path
        probe = subprocess.run(
            [get_ffprobe_path(), '-v', 'error', '-show_entries', 'format=duration',
             '-of', 'csv=p=0', str(path)],
            capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=10,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if probe.returncode != 0:
        return None
    try:
        value = float(probe.stdout.strip())
    except ValueError:
        return None
    if value <= 0:
        return None
    return value


def _cached_overlay_fits(path: Path, frames: int, fps: int) -> bool:
    """Reuse a movie only when it is a finished overlay of this clip's length.

    A file that is merely valid ffv1 can still be another clip's overlay. The
    composite stops at the shorter input, so the wrong length is not usable.
    """
    if fps <= 0 or frames <= 0 or not _cache_usable(path):
        return False
    probed = _overlay_duration(path)
    if probed is None:
        return False
    expected = frames / fps
    # ffconcat repeats the final PNG without a duration line, which image2 probes at 25fps (+0.04..0.08s)
    # when the last hold is a single animated frame; render.py cuts at -t duration, so small positive
    # tail padding is safe while a shorter overlay is still rejected.
    return (expected - (2 / fps)) <= probed <= (expected + (4 / fps))


def _sanitize_overlay_error(error: BaseException) -> str:
    """Return a concise, path-redacted error summary safe for logs and export receipts."""
    import re

    name = type(error).__name__
    first_line = ''
    for line in str(error or '').splitlines():
        stripped = line.strip()
        if stripped:
            first_line = stripped
            break
    if not first_line or first_line == name:
        return name
    # Redact local home/user directory prefixes to avoid leaking personal paths.
    redacted = re.sub(r'(?:/Users|/home)/[^/\s:]+', '<home>', first_line)
    redacted = re.sub(r'[A-Za-z]:\\Users\\[^\\\s:]+', '<home>', redacted)
    redacted = ' '.join(redacted.split())
    detail = f'{name}: {redacted}'
    return detail[:240]


def report_overlay_failure(error: BaseException) -> str:
    """Sentry phase ``packaging_html``. Logs a sanitized summary and returns it for receipts."""
    detail = _sanitize_overlay_error(error)
    logger.warning('HTML overlay failed: %s', detail)
    try:
        from backend.core.sentry_setup import capture_studio_exception
        if isinstance(error, Exception):
            capture_studio_exception(error, 'packaging_html')
    except Exception:
        logger.warning('HTML overlay sentry report failed')
    return detail


def ffv1_args() -> list[str]:
    return ['-c:v', 'ffv1', '-level', '3', '-slices', '4', '-pix_fmt', 'yuva444p']


def concat_quote(path: Path | str) -> str:
    """Concat-demuxer path. Quotes, spaces and backslashes are backslash-escaped."""
    escaped: list[str] = []
    for char in Path(path).as_posix():
        if char in "\\' \t\"#":
            escaped.append('\\')
        escaped.append(char)
    return ''.join(escaped)


def _concat_listing(holds: list[tuple[Path, int]], fps: int | float | str | Fraction, listing: Path) -> None:
    """Write an ffconcat listing with explicit per-PNG target framerate (avoiding image2's 25 fps default).

    The trailing entry without a ``duration`` line carries 1 frame at ``fps``; subtracting that 1
    frame from the final hold keeps the encoded VFR movie's exact frame span equal to ``sum(count)``.
    """
    frac = _normalize_fps_fraction(fps)
    fps_str = _fps_expr(frac)
    lines: list[str] = ["ffconcat version 1.0\n"]
    for idx, (path, count) in enumerate(holds):
        is_last = idx == len(holds) - 1
        if is_last:
            if count > 1:
                lines.append(f"file {concat_quote(path)}\n")
                lines.append(f"option framerate {fps_str}\n")
                lines.append(f"duration {float(Fraction(count - 1, 1) / frac):.9f}\n")
            lines.append(f"file {concat_quote(path)}\n")
            lines.append(f"option framerate {fps_str}\n")
        else:
            lines.append(f"file {concat_quote(path)}\n")
            lines.append(f"option framerate {fps_str}\n")
            lines.append(f"duration {float(Fraction(count, 1) / frac):.9f}\n")
    listing.write_text(''.join(lines), encoding='utf-8')


def _run(cmd: list[str], timeout: float):
    from backend.core import project_cancellation
    from backend.services import render_limits
    full, priority = render_limits.low_priority(cmd)
    # A bound studio render must be able to kill this ffmpeg with the rest of the task.
    if project_cancellation.current():
        return project_cancellation.run(full, capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=timeout, **priority)
    return subprocess.run(full, capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=timeout, **priority)


def _replace_movie(src: Path, dst: Path) -> None:
    """Retry atomic overlay promotion briefly when Windows locks a freshly encoded mkv."""
    delays = (0.05, 0.1, 0.2, 0.4)
    for attempt in range(len(delays) + 1):
        try:
            os.replace(src, dst)
            return
        except PermissionError as error:
            if getattr(error, 'winerror', None) not in (5, 32, 33) or attempt == len(delays):
                raise
            time.sleep(delays[attempt])


def encode_ffv1(
    holds: list[tuple[Path, int]],
    dest: Path,
    fps: int | float | str | Fraction = 30,
    *,
    timeout: float,
    run=None,
) -> None:
    """Write a VFR ffv1 movie with alpha. ``holds`` is ``(png, frame count)`` in order.

    ``timeout`` is the seconds left in the clip budget. The listing lives in a
    temporary directory. Bytes land in a sibling partial file and replace ``dest``
    only after ffmpeg exits 0. A failure deletes the partial and leaves ``dest`` alone.
    """
    try:
        fps_frac = _normalize_fps_fraction(fps)
    except (ValueError, ZeroDivisionError):
        raise OverlayEncodeError('capture') from None
    if not holds or fps_frac <= 0:
        raise OverlayEncodeError('capture')
    if timeout <= 0:
        raise OverlayEncodeError('timeout')
    partial = dest.with_name(dest.name + '.partial')
    partial.unlink(missing_ok=True)
    dest.parent.mkdir(parents=True, exist_ok=True)
    replaced = False
    try:
        with tempfile.TemporaryDirectory(prefix='ac-ffconcat-') as temp:
            listing = Path(temp) / 'list.ffconcat'
            _concat_listing(holds, fps_frac, listing)
            from backend.services import render_limits
            from backend.utils.ffmpeg_utils import get_ffmpeg_path
            cmd = [
                get_ffmpeg_path(), '-v', 'error',
                *render_limits.input_args(),
                '-f', 'concat', '-safe', '0', '-i', str(listing),
                '-fps_mode', 'vfr',
                *ffv1_args(),
                *render_limits.output_args(),
                '-f', 'matroska', '-y', str(partial),
            ]
            try:
                proc = _run(cmd, timeout) if run is None else run(cmd)
            except subprocess.TimeoutExpired:
                logger.warning('HTML overlay encode timed out after %.1fs; downgrading to classic', timeout)
                raise OverlayEncodeError('timeout') from None
            except OSError as error:
                report_overlay_failure(error)
                raise OverlayEncodeError('runtime') from None
            if proc.returncode:
                report_overlay_failure(RuntimeError('encode'))
                raise OverlayEncodeError('encode')
        _replace_movie(partial, dest)
        replaced = True
    finally:
        if not replaced:
            try:
                partial.unlink(missing_ok=True)
            except OSError:
                pass


def _grade_prefix(grade: str) -> str:
    if not grade or any(token in grade for token in (';', '[', ']', '\\', '\n')):
        return ''
    return grade if grade.endswith(',') else grade + ','


def _write_holds(frames: list[dict], folder: Path) -> list[tuple[Path, int]]:
    holds: list[tuple[Path, int]] = []
    for frame in frames:
        path = folder / f"{int(frame['index']):05d}.png"
        png = frame.get('png')
        if isinstance(png, Path):
            if png.resolve() != path.resolve():
                path.write_bytes(png.read_bytes())
        elif isinstance(png, (bytes, bytearray)):
            path.write_bytes(png)
        else:
            raise OverlayEncodeError('capture')
        holds.append((path, int(frame['count'])))
    return holds


_capture_out_dir: contextvars.ContextVar[Path | None] = contextvars.ContextVar('ac_overlay_out_dir', default=None)


def _automotion_state_for_frame(intervals: list[dict], index: int) -> dict | None:
    """Return `caption_only` directive when `index` falls in a half-open cutaway interval."""
    for iv in intervals:
        if iv['start_frame'] <= index < iv['end_frame']:
            return {
                'mode': 'caption_only',
                'caption_safe_rect': iv.get('caption_safe_rect'),
            }
    return None


def _normalize_automotion_intervals(raw_intervals) -> list[dict]:
    out: list[dict] = []
    for iv in raw_intervals or []:
        if not isinstance(iv, dict):
            continue
        try:
            start = int(iv['start_frame'])
            end = int(iv['end_frame'])
        except (KeyError, TypeError, ValueError):
            continue
        if end > start:
            out.append({
                'start_frame': start,
                'end_frame': end,
                'caption_safe_rect': iv.get('caption_safe_rect'),
            })
    out.sort(key=lambda item: (item['start_frame'], item['end_frame']))
    return out


async def _playwright_frames(template: str, fill: dict, frame_count: int, fps: int, *, entry: str = 'index.html') -> list[dict]:
    from backend.core.optional_deps import safe_import_optional

    async_playwright = safe_import_optional("playwright.async_api", attr="async_playwright", reason="html_packaging_render")
    if async_playwright is None:
        raise OverlayEncodeError('playwright_unavailable')

    from backend.services.packaging_runtime import launch_kwargs
    from backend.services.studio.templates.registry import ASSET_ROOT, get, resolve_dir
    from backend.services.studio.templates.user_vars import resolved_vars

    out_dir = _capture_out_dir.get()
    spec = get(template)
    canvas = fill.get('canvas') if isinstance(fill, dict) else None
    if (
        isinstance(canvas, dict)
        and isinstance(canvas.get('width'), int)
        and isinstance(canvas.get('height'), int)
        and canvas['width'] > 0
        and canvas['height'] > 0
    ):
        width, height = int(canvas['width']), int(canvas['height'])
    else:
        width, height = spec.canvas.overlay_px
    effective_fill = fill
    if spec.variables and 'vars' not in fill:
        effective_fill = {**fill, 'vars': resolved_vars(spec)}
    from backend.services.studio.chromium_sandbox import install_async_sandbox

    template_dir = resolve_dir(template).resolve()
    page_url = (template_dir / entry).as_uri()
    shared_dir = (ASSET_ROOT / '_shared').resolve()
    sandbox_roots = [template_dir, shared_dir]
    if out_dir is not None:
        sandbox_roots.append(out_dir.resolve())

    async def _fallback_shared(route):
        url = str(getattr(route.request, 'url', '') or '')
        if not url.lower().startswith('file://'):
            await route.fallback()
            return
        name = url.rsplit('/_shared/', 1)[-1].split('?', 1)[0].split('#', 1)[0]
        cand = (shared_dir / name).resolve()
        if '/' not in name and '\\' not in name and cand.parent == shared_dir and cand.is_file():
            ctype = 'text/css' if name.endswith('.css') else 'application/javascript'
            await route.fulfill(body=cand.read_bytes(), content_type=ctype)
        else:
            await route.fallback()

    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(**launch_kwargs())
        try:
            pages = []
            target_pages = max(PAGES, 6) if frame_count >= 600 else (max(PAGES, 4) if frame_count >= 300 else PAGES)
            page_count = min(target_pages, max(1, frame_count), max(2, os.cpu_count() or 2))
            for _ordinal in range(page_count):
                page = await browser.new_page(viewport={'width': width, 'height': height}, device_scale_factor=1)
                await install_async_sandbox(page, sandbox_roots)
                await page.route('**/_shared/*', _fallback_shared)
                await page.goto(page_url)
                await page.evaluate('(fill) => window.setData(fill)', effective_fill)
                from backend.services.studio.caption_appearance import build_html_caption_css
                appearance_css = build_html_caption_css(effective_fill.get('caption_appearance'))
                if appearance_css:
                    await page.add_style_tag(content=appearance_css)
                # Ask for the sliced families with the glyphs on the line. check(font)
                # stays false while an unused unicode-range file is pending, and fit()
                # then refuses to shrink, so the English line stays past the box.
                await page.evaluate('''(t) => window.renderFrame(t)''', 0)
                await page.evaluate('''async () => {
                  if (!document.fonts) return;
                  const specs = [
                    ['36px Anton', 'AG'],
                    ['700 48px "Noto Sans CJK SC"', '中'],
                    ['700 64px "Noto Sans CJK SC"', '中'],
                    ['600 42px "Noto Sans CJK SC"', '中'],
                    ['500 40px "Noto Sans CJK SC"', '中'],
                    ['500 52px "Noto Sans CJK SC"', '中'],
                    ['900 96px "Noto Serif SC"', '中'],
                    ['italic 44px "Instrument Serif"', 'Ag'],
                    ['italic 36px "Instrument Serif"', 'Ag'],
                    ['500 22px "Inter Tight"', 'AG'],
                  ];
                  await Promise.all(specs.map(([spec, text]) => document.fonts.load(spec, text)));
                  await document.fonts.ready;
                }''')
                pages.append(page)

            am_intervals = _normalize_automotion_intervals(effective_fill.get('automotion_intervals'))
            page_am_state: list[dict | None] = [None] * len(pages)

            async def render(ordinal, seconds):
                if am_intervals:
                    frame_idx = int(round(seconds * fps))
                    desired = _automotion_state_for_frame(am_intervals, frame_idx)
                    if desired != page_am_state[ordinal]:
                        updated_fill = {**effective_fill, 'automotion': desired} if desired is not None else {k: v for k, v in effective_fill.items() if k != 'automotion'}
                        await pages[ordinal].evaluate('(fill) => window.setData(fill)', updated_fill)
                        page_am_state[ordinal] = desired
                digest = await pages[ordinal].evaluate('(t) => window.renderFrame(t)', seconds)
                return digest

            async def shoot(ordinal, index):
                if out_dir is not None:
                    target = out_dir / f'{int(index):05d}.png'
                    await pages[ordinal].screenshot(path=str(target), omit_background=True, type='png')
                    return target
                return await pages[ordinal].screenshot(omit_background=True, type='png')

            exact = extract_exact_frames(effective_fill, frame_count, fps)
            return await capture_changed(
                frame_count, fps, render, shoot, pages=page_count, out_dir=out_dir, exact_frames=exact,
            )
        finally:
            try:
                await browser.close()
            except Exception:  # noqa: BLE001 - browser may have exited cleanly or crashed already
                pass


def _is_windows() -> bool:
    return sys.platform == 'win32'


def _run_capture_coro_fresh_loop(coro):
    """Execute ``coro`` on a fresh subprocess-capable event loop in the current thread."""
    if _is_windows():
        proactor = getattr(asyncio, 'ProactorEventLoop', None)
        if proactor is not None:
            if hasattr(asyncio, 'Runner'):
                with asyncio.Runner(loop_factory=proactor) as runner:
                    return runner.run(coro)
            loop = proactor()
            try:
                return loop.run_until_complete(coro)
            finally:
                loop.close()
    return asyncio.run(coro)


def _run_capture_coro(coro):
    """Run Playwright capture coroutine on an isolated, subprocess-capable event loop.

    On Windows, ``asyncio.run()`` inherits whatever policy is active; under
    ``WindowsSelectorEventLoopPolicy`` Playwright's subprocess spawn raises
    ``NotImplementedError`` (PYTHON-FASTAPI-AQ). Explicitly use
    ``ProactorEventLoop`` via ``asyncio.Runner`` on Windows.

    When invoked from a thread that already has a running asyncio event loop
    (for example inside an async handler, background coroutine, or nested
    Playwright/greenlet context), calling ``asyncio.run()`` directly raises
    ``RuntimeError: asyncio.run() cannot be called from a running event loop``.
    In that case, dispatch ``coro`` onto a fresh daemon thread with its own
    clean event loop and propagate any result or exception synchronously.
    """
    has_running_loop = False
    try:
        asyncio.get_running_loop()
        has_running_loop = True
    except RuntimeError:
        has_running_loop = False

    if not has_running_loop:
        return _run_capture_coro_fresh_loop(coro)

    outcome: dict[str, object] = {}
    ctx = contextvars.copy_context()

    def _worker() -> None:
        try:
            outcome['result'] = ctx.run(_run_capture_coro_fresh_loop, coro)
        except BaseException as exc:  # noqa: BLE001 - propagate exact failure to caller
            outcome['error'] = exc

    worker = threading.Thread(target=_worker, name='ac-overlay-capture', daemon=True)
    worker.start()
    worker.join()
    if 'error' in outcome:
        raise outcome['error']  # type: ignore[misc]
    return outcome.get('result')


async def _bounded_capture(template: str, fill: dict, frames: int, fps: int, capture, *, entry: str = 'index.html'):
    if capture is not None:
        produced = capture(frames, fps)
        if asyncio.iscoroutine(produced):
            produced = await produced
        return produced
    return await _playwright_frames(template, fill, frames, fps, entry=entry)


def load_project_word_timing(project_id: str):
    """ASR words for this project's source SRT, or None when the sidecar is missing or stale."""
    try:
        from backend.services.publish_export import find_source_srt
        from backend.utils.word_timing import load_word_timing
        srt = find_source_srt(project_id)
        if srt is None:
            return None
        return load_word_timing(srt)
    except Exception:
        return None


def load_project_transcript(project_id: str):
    """Source subtitle rows ``(start, end, text)``, including ``>>`` speaker turns. None when absent."""
    try:
        from backend.services.publish_export import _load_srt_entries
        from backend.services.studio.boundaries import rows_from_entries
        return rows_from_entries(_load_srt_entries(project_id)) or None
    except Exception:
        return None


_SLOT_KIND_MAP = {
    'subtitle': 'caption',
    'source': 'caption',
    'caption': 'caption',
    'cap': 'caption',
    'hook': 'title',
    'kicker': 'title',
    'title': 'title',
    'lower-third': 'title',
    'header': 'title',
    'gloss': 'badge',
    'badge': 'badge',
    'tag': 'badge',
    'credit': 'decoration',
    'folio': 'decoration',
    'progress': 'decoration',
    'bar': 'decoration',
    'scrim': 'decoration',
}
_VALID_SLOT_KINDS = frozenset(('caption', 'title', 'badge', 'decoration', 'unknown'))


def _normalize_occupied_rect(rect: dict, width: int, height: int) -> dict | None:
    """Normalize a pixel or already-normalized occupied rect to director.Slot coordinates."""
    if not isinstance(rect, dict):
        return None
    try:
        x = float(rect['x'])
        y = float(rect['y'])
        w = float(rect['w'])
        h = float(rect['h'])
    except (KeyError, TypeError, ValueError):
        return None
    if w <= 0 or h <= 0 or width <= 0 or height <= 0:
        return None
    if max(abs(x), abs(y), abs(w), abs(h)) > 1.5:
        x /= width
        y /= height
        w /= width
        h /= height
    x0 = max(0.0, min(1.0, x))
    y0 = max(0.0, min(1.0, y))
    x1 = max(x0, min(1.0, x + w))
    y1 = max(y0, min(1.0, y + h))
    if x1 <= x0 or y1 <= y0:
        return None
    slot_name = str(rect.get('slot') or 'layer').strip() or 'layer'
    raw_kind = str(rect.get('kind') or '').strip()
    kind = raw_kind if raw_kind in _VALID_SLOT_KINDS else _SLOT_KIND_MAP.get(slot_name.lower(), 'unknown')
    return {
        'kind': kind,
        'slot': slot_name,
        'x': round(x0, 6),
        'y': round(y0, 6),
        'w': round(x1 - x0, 6),
        'h': round(y1 - y0, 6),
    }


async def _playwright_measure_occupancy(
    template: str,
    fill: dict,
    windows: list[tuple[int, int]],
    *,
    fps: int | float = 30,
    caption_safe_rect: dict | None = None,
    entry: str = 'index.html',
    automotion_mode: str = 'caption_only',
) -> list[dict]:
    """Measure normalized `occupiedRects` across half-open windows (`caption_only` or `normal` mode)."""
    from backend.core.optional_deps import safe_import_optional

    async_playwright = safe_import_optional('playwright.async_api', attr='async_playwright', reason='html_packaging_measure')
    if async_playwright is None:
        raise OverlayEncodeError('playwright_unavailable')

    from backend.services.packaging_runtime import launch_kwargs
    from backend.services.studio.chromium_sandbox import install_async_sandbox
    from backend.services.studio.templates.registry import ASSET_ROOT, get, resolve_dir
    from backend.services.studio.templates.user_vars import resolved_vars

    spec = get(template)
    canvas = fill.get('canvas') if isinstance(fill, dict) else None
    if (
        isinstance(canvas, dict)
        and isinstance(canvas.get('width'), int)
        and isinstance(canvas.get('height'), int)
        and canvas['width'] > 0
        and canvas['height'] > 0
    ):
        width, height = int(canvas['width']), int(canvas['height'])
    else:
        width, height = spec.canvas.overlay_px

    effective_fill = dict(fill)
    if spec.variables and 'vars' not in effective_fill:
        effective_fill['vars'] = resolved_vars(spec)
    if automotion_mode == 'normal':
        effective_fill.pop('automotion', None)
    else:
        effective_fill['automotion'] = {
            'mode': 'caption_only',
            'caption_safe_rect': caption_safe_rect,
        }

    template_dir = resolve_dir(template).resolve()
    page_url = (template_dir / entry).as_uri()
    shared_dir = (ASSET_ROOT / '_shared').resolve()
    sandbox_roots = [template_dir, shared_dir]

    async def _fallback_shared(route):
        url = str(getattr(route.request, 'url', '') or '')
        if not url.lower().startswith('file://'):
            await route.fallback()
            return
        name = url.rsplit('/_shared/', 1)[-1].split('?', 1)[0].split('#', 1)[0]
        cand = (shared_dir / name).resolve()
        if '/' not in name and '\\' not in name and cand.parent == shared_dir and cand.is_file():
            ctype = 'text/css' if name.endswith('.css') else 'application/javascript'
            await route.fulfill(body=cand.read_bytes(), content_type=ctype)
        else:
            await route.fallback()

    spans: list[dict] = []
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(**launch_kwargs())
        try:
            page = await browser.new_page(viewport={'width': width, 'height': height}, device_scale_factor=1)
            await install_async_sandbox(page, sandbox_roots)
            await page.route('**/_shared/*', _fallback_shared)
            await page.goto(page_url)
            await page.evaluate('(payload) => window.setData(payload)', effective_fill)
            await page.evaluate('async () => { if (document.fonts) await document.fonts.ready; }')

            for win_start, win_end in sorted((int(a), int(b)) for a, b in windows if int(b) > int(a)):
                # Build contiguous half-open sub-spans splitting at cue boundaries inside [win_start, win_end).
                cuts = {win_start, win_end}
                for item in [*(effective_fill.get('moments') or []), *(effective_fill.get('screens') or [])]:
                    if not isinstance(item, dict):
                        continue
                    for key in ('t0', 't1'):
                        try:
                            f_idx = int(round(float(item[key]) * fps))
                        except (KeyError, TypeError, ValueError):
                            continue
                        if win_start < f_idx < win_end:
                            cuts.add(f_idx)
                ordered = sorted(cuts)
                for a, b in zip(ordered, ordered[1:]):
                    sample_frames = sorted({a, (a + b) // 2, b - 1})
                    union_rects: list[dict] = []
                    seen_keys: set[tuple[float, float, float, float]] = set()
                    for f_idx in sample_frames:
                        t_sec = f_idx / fps
                        await page.evaluate('(t) => window.renderFrame(t)', t_sec)
                        raw_rects = await page.evaluate(
                            '(t) => (typeof window.occupiedRects === "function" ? window.occupiedRects(t) : [])',
                            t_sec,
                        )
                        for raw in raw_rects or []:
                            norm = _normalize_occupied_rect(raw, width, height)
                            if norm is None:
                                continue
                            key = (norm['x'], norm['y'], norm['w'], norm['h'])
                            if key not in seen_keys:
                                seen_keys.add(key)
                                union_rects.append(norm)
                    spans.append({
                        'start': a,
                        'end': b,
                        'occupied': {
                            'status': 'reported',
                            'has_rendered_layers': bool(union_rects),
                            'rects': union_rects,
                        },
                    })
        finally:
            try:
                await browser.close()
            except Exception:  # noqa: BLE001
                pass
    return spans


def measure_template_occupancy(
    template: str,
    fill: dict,
    windows: list[tuple[int, int]],
    *,
    fps: int | float = 30,
    caption_safe_rect: dict | None = None,
    entry: str = 'index.html',
    automotion_mode: str = 'caption_only',
) -> list[dict]:
    """Synchronously measure normalized `occupiedRects` (`caption_only` or `normal` mode) for AutoMotion."""
    if not windows:
        return []
    return _run_capture_coro(
        _playwright_measure_occupancy(
            template,
            fill,
            windows,
            fps=fps,
            caption_safe_rect=caption_safe_rect,
            entry=entry,
            automotion_mode=automotion_mode,
        )
    )


async def _playwright_capture_caption_windows(
    template: str,
    fill: dict,
    windows: list[tuple[int, int]],
    *,
    fps_num: int = 30,
    fps_den: int = 1,
    caption_safe_rect: dict | None = None,
    out_dir: Path,
    entry: str = 'index.html',
) -> dict[tuple[int, int], list[dict]]:
    """Capture transparent `caption_only` frames ONLY for the specified half-open cutaway windows.

    Launches a single Chromium instance and evaluates only the cutaway frame spans
    (~90-150 frames each) instead of the full clip (1,800+ frames), deduplicating
    consecutive frames with identical render digests.
    """
    from backend.core.optional_deps import safe_import_optional

    async_playwright = safe_import_optional('playwright.async_api', attr='async_playwright', reason='html_packaging_render')
    if async_playwright is None:
        raise OverlayEncodeError('playwright_unavailable')

    from backend.services.packaging_runtime import launch_kwargs
    from backend.services.studio.caption_appearance import build_html_caption_css
    from backend.services.studio.chromium_sandbox import install_async_sandbox
    from backend.services.studio.templates.registry import ASSET_ROOT, get, resolve_dir
    from backend.services.studio.templates.user_vars import resolved_vars

    spec = get(template)
    canvas = fill.get('canvas') if isinstance(fill, dict) else None
    if (
        isinstance(canvas, dict)
        and isinstance(canvas.get('width'), int)
        and isinstance(canvas.get('height'), int)
        and canvas['width'] > 0
        and canvas['height'] > 0
    ):
        width, height = int(canvas['width']), int(canvas['height'])
    else:
        width, height = spec.canvas.overlay_px

    effective_fill = dict(fill)
    if spec.variables and 'vars' not in effective_fill:
        effective_fill['vars'] = resolved_vars(spec)
    effective_fill['automotion'] = {
        'mode': 'caption_only',
        'caption_safe_rect': caption_safe_rect,
    }

    template_dir = resolve_dir(template).resolve()
    page_url = (template_dir / entry).as_uri()
    shared_dir = (ASSET_ROOT / '_shared').resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    sandbox_roots = [template_dir, shared_dir, out_dir.resolve()]

    async def _fallback_shared(route):
        url = str(getattr(route.request, 'url', '') or '')
        if not url.lower().startswith('file://'):
            await route.fallback()
            return
        name = url.rsplit('/_shared/', 1)[-1].split('?', 1)[0].split('#', 1)[0]
        cand = (shared_dir / name).resolve()
        if '/' not in name and '\\' not in name and cand.parent == shared_dir and cand.is_file():
            ctype = 'text/css' if name.endswith('.css') else 'application/javascript'
            await route.fulfill(body=cand.read_bytes(), content_type=ctype)
        else:
            await route.fallback()

    fps_frac = Fraction(max(1, int(fps_num)), max(1, int(fps_den)))
    results: dict[tuple[int, int], list[dict]] = {}

    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(**launch_kwargs())
        try:
            page = await browser.new_page(viewport={'width': width, 'height': height}, device_scale_factor=1)
            await install_async_sandbox(page, sandbox_roots)
            await page.route('**/_shared/*', _fallback_shared)
            await page.goto(page_url)
            await page.evaluate('(payload) => window.setData(payload)', effective_fill)
            appearance_css = build_html_caption_css(effective_fill.get('caption_appearance'))
            if appearance_css:
                await page.add_style_tag(content=appearance_css)
            await page.evaluate('(t) => window.renderFrame(t)', 0)
            await page.evaluate('''async () => {
              if (!document.fonts) return;
              const specs = [
                ['36px Anton', 'AG'],
                ['700 48px "Noto Sans CJK SC"', '中'],
                ['700 64px "Noto Sans CJK SC"', '中'],
                ['600 42px "Noto Sans CJK SC"', '中'],
                ['500 40px "Noto Sans CJK SC"', '中'],
                ['500 52px "Noto Sans CJK SC"', '中'],
                ['900 96px "Noto Serif SC"', '中'],
                ['italic 44px "Instrument Serif"', 'Ag'],
                ['italic 36px "Instrument Serif"', 'Ag'],
                ['500 22px "Inter Tight"', 'AG'],
              ];
              await Promise.all(specs.map(([spec, text]) => document.fonts.load(spec, text)));
              await document.fonts.ready;
            }''')

            for win_start, win_end in sorted((int(a), int(b)) for a, b in windows if int(b) > int(a)):
                win_dir = out_dir / f'win_{win_start}_{win_end}'
                win_dir.mkdir(parents=True, exist_ok=True)
                frames: list[dict] = []
                last_digest = None
                for local_idx, global_idx in enumerate(range(win_start, win_end)):
                    t_sec = float(Fraction(global_idx, 1) / fps_frac)
                    digest = await page.evaluate('(t) => window.renderFrame(t)', t_sec)
                    if not isinstance(digest, str) or not digest:
                        raise OverlayEncodeError('capture')
                    if frames and digest == last_digest:
                        frames[-1]['count'] += 1
                        continue
                    target = win_dir / f'{local_idx:05d}.png'
                    await page.screenshot(path=str(target), omit_background=True, type='png')
                    frames.append({'index': local_idx, 'hash': digest, 'count': 1, 'png': target})
                    last_digest = digest
                results[(win_start, win_end)] = frames
        finally:
            try:
                await page.unroute_all(behavior='ignoreErrors')
            except Exception:  # noqa: BLE001
                pass
            try:
                await browser.close()
            except Exception:  # noqa: BLE001
                pass
    return results


def prepare_caption_window_overlays(
    template: str,
    fill: dict,
    windows: list[tuple[int, int]],
    *,
    fps_num: int = 30,
    fps_den: int = 1,
    caption_safe_rect: dict | None = None,
    folder: Path,
    entry: str = 'index.html',
    timeout: float = 90.0,
) -> dict[tuple[int, int], Path]:
    """Capture and encode short RGBA FFV1 caption overlays ONLY for cutaway windows."""
    valid_windows = sorted((int(a), int(b)) for a, b in windows if int(b) > int(a))
    if not valid_windows:
        return {}
    folder.mkdir(parents=True, exist_ok=True)
    png_root = folder / 'pngs'
    started = time.monotonic()
    capture_budget = max(0.01, float(timeout))
    try:
        captured = _run_capture_coro(
            asyncio.wait_for(
                _playwright_capture_caption_windows(
                    template,
                    fill,
                    valid_windows,
                    fps_num=fps_num,
                    fps_den=fps_den,
                    caption_safe_rect=caption_safe_rect,
                    out_dir=png_root,
                    entry=entry,
                ),
                timeout=capture_budget,
            )
        )
    except (asyncio.TimeoutError, TimeoutError):
        raise OverlayEncodeError('timeout') from None
    fps_frac = Fraction(max(1, int(fps_num)), max(1, int(fps_den)))
    overlays: dict[tuple[int, int], Path] = {}
    for win, frames in captured.items():
        if not frames:
            continue
        rem = max(5.0, float(timeout) - (time.monotonic() - started))
        win_dir = png_root / f'win_{win[0]}_{win[1]}'
        holds = _write_holds(frames, win_dir)
        dest = folder / f'caption_win_{win[0]}_{win[1]}.mkv'
        encode_ffv1(holds, dest, fps=fps_frac, timeout=rem)
        overlays[win] = dest
    return overlays


def prepare_overlay(project_id: str, template: str, packaging, duration: float, *, features: dict | None, safe_area: str = 'xiaohongshu', capture=None, clock=None, scenes=None, word_timing=None, creator_pack_overrides: dict | None = None, entry: str = 'index.html', strip_caption_punctuation=False, subtitle_mode: str | None = None, caption_appearance=None, canvas_size: tuple[int, int] | None = None, automotion_intervals: list[dict] | tuple[dict, ...] | None = None, budget_override: float | None = None) -> OverlayJob:
    """Capture the overlay, or return a classic result. This does not raise.

    ``capture(frame_count, fps)`` is the test seam. Without it, Playwright runs
    only when the packaging runtime is installed. The whole capture, including
    browser startup, and the ffv1 encode share ``budget_seconds()``. ``duration_ms``
    is that overlay work, not the rest of the render.
    """
    from backend.services.studio.overlay_fill import build_fill, paint_fill
    from backend.services.studio.template_choice import blocking_reason
    from backend.services.studio.templates import registry as template_registry

    started_wall = time.monotonic()
    is_html = template_registry.is_html_template(template)
    requested = template if is_html else 'classic'

    def finish(job: OverlayJob) -> OverlayJob:
        return _stamp(job, started_wall)

    reason = blocking_reason(features, runtime_ready=True if capture else None)
    if reason:
        if reason == 'missing_runtime' and is_html:
            try:
                from backend.services.packaging_runtime import maybe_warmup_background
                maybe_warmup_background()
            except Exception:  # noqa: BLE001 - best-effort warmup must never block render
                pass
        return finish(_downgrade(reason, requested=requested))
    if not is_html:
        return finish(_downgrade('flag_off', requested=requested))
    fps = 30
    frames = overlay_frame_count(duration, fps)
    timing = load_project_word_timing(project_id) if word_timing is None else word_timing
    fill = paint_fill(
        build_fill(
            packaging, duration, fps=fps, safe_area=safe_area, scenes=scenes, template=template,
            word_timing=timing, transcript=load_project_transcript(project_id),
            creator_pack_overrides=creator_pack_overrides, strip_caption_punctuation=strip_caption_punctuation,
            subtitle_mode=subtitle_mode, caption_appearance=caption_appearance,
        ),
        packaging,
        template,
    )
    if canvas_size is not None and len(canvas_size) == 2 and canvas_size[0] > 0 and canvas_size[1] > 0:
        cw, ch = int(canvas_size[0]), int(canvas_size[1])
        fill = {
            **fill,
            'canvas': {'width': cw, 'height': ch},
            'aspect': 'landscape' if cw > ch else 'portrait',
        }
        if cw > ch:
            from backend.services.studio.overlay_fill_parts.landscape import landscape_shots

            if shots := landscape_shots(scenes, duration):
                fill['shot_states'] = shots
    if automotion_intervals:
        fill = {
            **fill,
            'automotion_intervals': _normalize_automotion_intervals(automotion_intervals),
        }
    dest = (
        overlay_cache_path(project_id, template, fill, frames=frames, entry=entry)
        if entry != 'index.html'
        else overlay_cache_path(project_id, template, fill, frames=frames)
    )
    _enforce_overlay_cap(dest.parent)
    if _cached_overlay_fits(dest, frames, fps):
        return finish(OverlayJob(dest, template, False, 'none', 'none', 'completed', requested_template=template))
    # A valid movie of the wrong length used to stay cached and fail every retry.
    dest.unlink(missing_ok=True)
    now = clock or time.monotonic
    budget_started = now()
    base_budget = budget_seconds(duration)
    budget = (
        min(base_budget, max(5.0, float(budget_override)))
        if isinstance(budget_override, (int, float)) and not isinstance(budget_override, bool) and budget_override > 0
        else base_budget
    )

    def remaining() -> float:
        return budget - (now() - budget_started)

    try:
        if remaining() <= 0:
            return finish(_downgrade('over_budget', requested=template))
        with tempfile.TemporaryDirectory(prefix='ac-overlay-') as temp:
            temp_dir = Path(temp)
            token = _capture_out_dir.set(temp_dir)
            try:
                produced = _run_capture_coro(asyncio.wait_for(
                    _bounded_capture(template, fill, frames, fps, capture, entry=entry)
                    if entry != 'index.html'
                    else _bounded_capture(template, fill, frames, fps, capture),
                    timeout=remaining(),
                ))
            finally:
                _capture_out_dir.reset(token)
            left = remaining()
            if left <= 0:
                return finish(_downgrade('over_budget', requested=template))
            holds = _write_holds(produced, temp_dir)
            del produced
            # Capture already succeeded; give ffv1 a bounded minimum encode window (up to the clip
            # budget) so slow Windows CPUs do not abort right before the finish line (PYTHON-FASTAPI-62).
            encode_timeout = min(budget, max(left, min(60.0, budget)))
            encode_ffv1(holds, dest, fps=fps, timeout=encode_timeout)
    except (ProjectDeleted, JobStopped, ServiceRestarted):
        raise
    except (TimeoutError, asyncio.TimeoutError):
        return finish(_downgrade('over_budget', requested=template))
    except OverlayEncodeError as error:
        if error.reason == 'timeout' or remaining() <= 0:
            return finish(_downgrade('over_budget', requested=template, error_detail=_sanitize_overlay_error(error)))
        detail = report_overlay_failure(error)
        if error.reason == 'runtime':
            try:
                from backend.services.packaging_runtime import maybe_warmup_background
                maybe_warmup_background()
            except Exception:  # noqa: BLE001
                pass
        return finish(_downgrade('missing_runtime' if error.reason == 'runtime' else 'none', failure=error.reason, requested=template, error_detail=detail))
    except Exception as error:  # noqa: BLE001 - a capture failure must not fail the export
        # Playwright's TimeoutError inherits from playwright.Error, not builtin TimeoutError.
        if type(error).__name__ == 'TimeoutError' or remaining() <= 0:
            return finish(_downgrade('over_budget', requested=template, error_detail=_sanitize_overlay_error(error)))
        if type(error).__name__ == 'TargetClosedError':
            detail = _sanitize_overlay_error(error)
            logger.warning('HTML overlay browser target closed unexpectedly (%s); downgrading to classic', detail)
            return finish(_downgrade('none', failure='capture', requested=template, error_detail=detail))
        detail = report_overlay_failure(error)
        return finish(_downgrade('none', failure='capture', requested=template, error_detail=detail))
    if not _cached_overlay_fits(dest, frames, fps):
        dest.unlink(missing_ok=True)
        return finish(_downgrade('none', failure='encode', requested=template))
    _enforce_overlay_cap(dest.parent, keep=dest)
    return finish(OverlayJob(dest, template, False, 'none', 'none', 'completed', requested_template=template))
