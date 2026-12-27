"""Production pipeline bridge for Editing & Motion Spec v3 (PR-3).

Wires MotionPlanner + motion_validator + ac-motion-kit (8 permanent built-in cards x 3 skins)
+ windowed on-demand 3D ONNX depth matting + lightweight local SFX into AutoClip's render flow.

Strict safety contracts:
  - Gated behind ``studio_motion_spec_v3`` (default False, forced False in safe mode).
  - Windowed on-demand 3D matting runs ONLY for the 3-5s ``depth_layer='back'`` window, never
    on the full clip, keeping render overhead within budget.
  - 100% silent fallback: any LLM, Playwright, ONNX, or FFmpeg error logs a warning and returns
    ``False``/``None`` so the classic rendered output is preserved untouched.
"""
from __future__ import annotations

import hashlib
import json
import logging
import math
import os
import re
import shutil
import struct
import subprocess
import tempfile
import wave
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from backend.pipeline.quality import to_seconds
from backend.services import video_encoder
from backend.services.studio import audio, subject_matte
from backend.services.studio.motion_planner import LlmCallable, plan_motion_spec_v3
from backend.services.studio.motion_spec_v3 import (
    MotionSkin,
    WordToken,
    motion_spec_v3_enabled,
)
from backend.utils.ffmpeg_utils import get_ffmpeg_path

logger = logging.getLogger(__name__)
_WIN_NO_WINDOW = int(getattr(subprocess, 'CREATE_NO_WINDOW', 0x08000000))


def _is_windows() -> bool:
    return os.name == 'nt'


def _run_ffmpeg(
    cmd: list[str],
    *,
    timeout: float,
    check: bool = True,
    capture_output: bool = True,
) -> subprocess.CompletedProcess:
    """Run FFmpeg with mandatory timeout, Windows CREATE_NO_WINDOW, and project cancellation."""
    from backend.core import project_cancellation

    extra: dict[str, Any] = {}
    if _is_windows():
        extra['creationflags'] = _WIN_NO_WINDOW
    if project_cancellation._current.get():
        return project_cancellation.run(
            cmd,
            timeout=timeout,
            check=check,
            capture_output=capture_output,
            **extra,
        )
    return subprocess.run(
        cmd,
        timeout=timeout,
        check=check,
        capture_output=capture_output,
        **extra,
    )

ROOT = Path(__file__).resolve().parents[3]
BUNDLED_KIT_DIR = ROOT / 'backend' / 'assets' / 'templates' / '_shared'
CATALOG_KIT_DIR = ROOT / 'templates-catalog' / '_shared'
FONTS_DIR = ROOT / 'backend' / 'assets' / 'fonts'
FPS = 30
W, H = 1080, 1920


def _shared_kit_dir() -> Path:
    """Resolve ac-motion-kit directory; desktop bundles ship backend/ without templates-catalog/."""
    if (BUNDLED_KIT_DIR / 'ac-motion-kit.css').is_file() and (BUNDLED_KIT_DIR / 'ac-motion-kit.js').is_file():
        return BUNDLED_KIT_DIR
    return CATALOG_KIT_DIR


def _entry_time_sec(row: dict[str, Any], primary: str, fallback: str) -> float:
    raw = row.get(primary)
    if raw is None or raw == '':
        raw = row.get(fallback, 0.0)
    if isinstance(raw, (int, float)):
        return float(raw)
    return float(to_seconds(str(raw)))


@dataclass
class MotionV3Bundle:
    payload: dict[str, Any]
    front_overlay: Path
    back_overlay: Path | None = None
    back_window: tuple[float, float] | None = None
    sfx_files: dict[str, Path] = field(default_factory=dict)


_CJK_CHAR_RE = re.compile(r'[\u4e00-\u9fff\u3040-\u30ff\uac00-\ud7af]')
_CJK_SPLIT_RE = re.compile(r'[，。！？；：、,.!?;:\s]+')
_CJK_RUN_RE = re.compile(r'[A-Za-z0-9]+(?:[._-][A-Za-z0-9]+)*|[\u4e00-\u9fff\u3040-\u30ff\uac00-\ud7af]+|[^\s]')


def _slice_text_for_overlap(text: str, r_start: float, r_end: float, ov0: float, ov1: float) -> str:
    """Proportionally slice a long SRT entry when Auto Edit splits it across multiple speech scenes."""
    r_dur = r_end - r_start
    if not text or r_dur <= 0.25 or (ov0 <= r_start + 0.15 and ov1 >= r_end - 0.15):
        return text
    n = len(text)
    i0 = max(0, min(n, int(round(((ov0 - r_start) / r_dur) * n))))
    i1 = max(i0, min(n, int(round(((ov1 - r_start) / r_dur) * n))))
    if not _CJK_CHAR_RE.search(text):
        # Snap Latin/space-delimited text to nearest word boundary
        while i0 > 0 and i0 < n and not text[i0 - 1].isspace():
            i0 -= 1
        while i1 < n and not text[i1].isspace():
            i1 += 1
    else:
        # Never slice mid-acronym for embedded ASCII alphanumeric tokens (e.g. SOC, POP, VC)
        while i0 > 0 and i0 < i1 and text[i0 - 1].isascii() and text[i0 - 1].isalnum():
            i0 += 1
        while i1 > 0 and i1 < n and text[i1].isascii() and text[i1].isalnum():
            i1 += 1
    sliced = text[i0:i1].strip(' ，。！？；：、,.!?;:')
    return sliced or text


def _tokenize_caption_text(text: str) -> list[str]:
    """Tokenize caption text into anchorable WordTokens (space-split for Latin, clause/chunk split for CJK)."""
    cleaned = (text or '').strip()
    if not cleaned:
        return []
    if not _CJK_CHAR_RE.search(cleaned):
        return cleaned.split()
    tokens: list[str] = []
    for clause in _CJK_SPLIT_RE.split(cleaned):
        clause = clause.strip()
        if not clause:
            continue
        if len(clause) <= 6:
            tokens.append(clause)
            continue
        # Keep embedded Latin/number acronyms (e.g. SOC, POP, VC, A20) intact while chunking long CJK runs
        buf = ''
        for seg in _CJK_RUN_RE.findall(clause):
            if _CJK_CHAR_RE.search(seg):
                for ch in seg:
                    buf += ch
                    if len(buf) >= 5:
                        tokens.append(buf)
                        buf = ''
            else:
                if buf and len(buf) + len(seg) > 7:
                    tokens.append(buf)
                    buf = seg
                else:
                    buf += seg
                if len(buf) >= 6:
                    tokens.append(buf)
                    buf = ''
        if buf:
            tokens.append(buf)
    return tokens


def extract_word_tokens_from_entries(entries: list[dict[str, Any]], scenes: list[Any]) -> tuple[list[WordToken], float]:
    """Build output-timeline WordTokens from AutoClip subtitle entries + Draft scenes."""
    words: list[WordToken] = []
    offset = 0.0
    w_idx = 0
    for sc in scenes:
        s_start = float(getattr(sc, 'start', 0.0))
        s_end = float(getattr(sc, 'end', 0.0))
        seg_dur = max(0.0, s_end - s_start)
        if seg_dur <= 0:
            continue
        for row in entries or []:
            r_start = _entry_time_sec(row, 'start_time', 'start')
            r_end = _entry_time_sec(row, 'end_time', 'end')
            if r_end <= s_start or r_start >= s_end:
                continue
            ov0 = max(s_start, r_start)
            ov1 = min(s_end, r_end)
            text = _slice_text_for_overlap(str(row.get('text') or '').strip(), r_start, r_end, ov0, ov1)
            parts = _tokenize_caption_text(text)
            if not parts:
                continue
            step = max(0.08, (ov1 - ov0) / len(parts))
            for i, tok in enumerate(parts):
                w_idx += 1
                t0 = (ov0 - s_start) + offset + i * step
                t1 = min(offset + seg_dur, t0 + step)
                words.append(WordToken(id=f'w_{w_idx:03d}', text=tok, start=round(t0, 3), end=round(max(t0 + 0.08, t1), 3)))
        offset += seg_dur
    return words, round(offset, 3)


def synth_local_sfx(sfx_dir: Path) -> dict[str, Path]:
    """Generate 3 tiny deterministic local WAV sound effects (<40 KB total, zero external deps)."""
    sfx_dir.mkdir(parents=True, exist_ok=True)
    sr = 44100

    def _write(path: Path, samples: list[float]) -> Path:
        with wave.open(str(path), 'wb') as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(sr)
            raw = b''.join(struct.pack('<h', max(-32767, min(32767, int(s * 32767)))) for s in samples)
            wf.writeframes(raw)
        return path

    pop_n = int(sr * 0.11)
    pop = [math.sin(2 * math.pi * (520 - 260 * (i / pop_n)) * (i / sr)) * math.exp(-i / (sr * 0.028)) * 0.65 for i in range(pop_n)]
    tick_n = int(sr * 0.065)
    tick = [math.sin(2 * math.pi * 1180 * (i / sr)) * math.exp(-i / (sr * 0.012)) * 0.45 for i in range(tick_n)]
    whoosh_n = int(sr * 0.24)
    whoosh: list[float] = []
    phase = 0.0
    for i in range(whoosh_n):
        p = i / whoosh_n
        env = math.sin(math.pi * p) ** 1.4
        phase += 2 * math.pi * (160 + 520 * (p ** 1.6)) / sr
        whoosh.append((0.55 * math.sin(phase) + 0.25 * math.sin(phase * 1.73) + 0.20 * math.sin(phase * 2.41)) * env * 0.45)

    return {
        'pop_crisp': _write(sfx_dir / 'pop_crisp.wav', pop),
        'tick_soft': _write(sfx_dir / 'tick_soft.wav', tick),
        'whoosh_in': _write(sfx_dir / 'whoosh_in.wav', whoosh),
    }


def sample_portrait_framing(
    video: Path,
    duration: float,
    *,
    max_samples: int = 60,
) -> list[dict[str, Any]] | None:
    """Sample real speaker face boxes on a portrait video using AutoClip's framing YuNet detector.

    Returns ``[{'t': float, 'has_face': bool, 'face_box': [x, y, w, h]}]`` in 1080x1920 pixel
    coordinates, or ``None`` cleanly when OpenCV/YuNet is unavailable.
    """
    if duration <= 0.2 or not video.is_file():
        return None
    try:
        from backend.services.studio import framing

        cv2 = framing.load_cv2()
        if cv2 is None or not framing.MODEL.is_file():
            return None
        sample_w, sample_h = 270, 480
        fps_sample = min(1.0, max_samples / max(1.0, duration))
        proc = _run_ffmpeg(
            [
                get_ffmpeg_path(),
                '-v', 'error',
                '-i', str(video),
                '-vf', f'fps={fps_sample:.4f},scale={sample_w}:{sample_h}',
                '-f', 'rawvideo',
                '-pix_fmt', 'bgr24',
                '-',
            ],
            capture_output=True,
            timeout=max(15.0, min(60.0, duration)),
            check=False,
        )
        if proc.returncode != 0 or not proc.stdout:
            return None

        import numpy as np

        frame_bytes = sample_w * sample_h * 3
        n_frames = len(proc.stdout) // frame_bytes
        if n_frames <= 0:
            return None
        sx, sy = W / float(sample_w), H / float(sample_h)
        samples: list[dict[str, Any]] = []
        with framing._detector_lock:
            detector = framing._detector(cv2, sample_w, sample_h, score=framing.TRACK_SCORE)
            for idx in range(min(n_frames, max_samples)):
                raw = proc.stdout[idx * frame_bytes : (idx + 1) * frame_bytes]
                frame = np.frombuffer(raw, dtype=np.uint8).reshape((sample_h, sample_w, 3))
                _, faces = detector.detect(frame)
                t = round(idx / fps_sample, 3)
                if faces is not None and len(faces) > 0:
                    best = max(faces, key=lambda f: float(f[2]) * float(f[3]))
                    fx, fy, fw, fh = float(best[0]) * sx, float(best[1]) * sy, float(best[2]) * sx, float(best[3]) * sy
                    samples.append({'t': t, 'has_face': True, 'face_box': [round(fx), round(fy), round(fw), round(fh)]})
                else:
                    samples.append({'t': t, 'has_face': False, 'face_box': None})
        return samples or None
    except Exception as exc:  # noqa: BLE001 — optional runtime, fall back cleanly
        logger.debug('sample_portrait_framing skipped: %s', exc)
        return None


CUSTOM_SCENE_MIN_COVERAGE = 0.005
CUSTOM_SCENE_MAX_COVERAGE = 0.65


def check_custom_scene_pixel_coverage(
    png_path: Path,
    box: tuple[int, int, int, int] | None = None,
) -> tuple[bool, float]:
    """Measure non-transparent pixel coverage (alpha > 10) for a rendered custom_scene frame.

    Returns ``(passed, ratio)`` where ``passed`` requires ``0.5% <= ratio <= 65%`` to catch
    blank/broken SVGs (< 0.5%) and full-screen occluding blobs (> 65%).
    """
    from PIL import Image

    with Image.open(png_path) as im:
        rgba = im.convert('RGBA')
        if box is not None:
            x, y, w, h = box
            x0 = max(0, min(rgba.width - 1, int(x)))
            y0 = max(0, min(rgba.height - 1, int(y)))
            x1 = max(x0 + 1, min(rgba.width, int(x + w)))
            y1 = max(y0 + 1, min(rgba.height, int(y + h)))
            rgba = rgba.crop((x0, y0, x1, y1))
        alpha = rgba.getchannel('A')
        hist = alpha.histogram()
        total = max(1, rgba.width * rgba.height)
        opaque = sum(hist[11:])
        ratio = opaque / float(total)
        return (CUSTOM_SCENE_MIN_COVERAGE <= ratio <= CUSTOM_SCENE_MAX_COVERAGE), round(ratio, 5)


def degrade_custom_scene_card(payload: dict[str, Any], card_id: str) -> dict[str, Any]:
    """Silently replace a failed custom_scene card with its built-in fallback_kind or drop it."""
    from backend.services.studio.motion_spec_v3 import BUILTIN_CARD_KINDS

    new_cards: list[dict[str, Any]] = []
    for c in payload.get('cards') or []:
        if c.get('id') != card_id:
            new_cards.append(c)
            continue
        props = c.get('props') if isinstance(c.get('props'), dict) else {}
        fb_kind = props.get('fallback_kind')
        fb_props = props.get('fallback_props')
        if fb_kind in BUILTIN_CARD_KINDS and isinstance(fb_props, dict) and fb_props:
            new_cards.append({**c, 'kind': fb_kind, 'props': dict(fb_props), 'depth_layer': 'front'})
    return {**payload, 'cards': new_cards}


def _render_kit_layer_ffv1(
    payload: dict[str, Any],
    *,
    win_start: float,
    win_end: float,
    work_dir: Path,
    layer: str,
) -> Path:
    """Capture transparent ac-motion-kit layer for [win_start, win_end] with state-hash dedup."""
    from backend.core.optional_deps import safe_import_optional

    sync_playwright = safe_import_optional("playwright.sync_api", attr="sync_playwright", reason="motion_kit_render")
    if sync_playwright is None:
        raise RuntimeError("playwright is unavailable for motion kit rendering")

    kit_dir = _shared_kit_dir()
    css_text = (kit_dir / 'ac-motion-kit.css').read_text(encoding='utf-8')
    js_text = (kit_dir / 'ac-motion-kit.js').read_text(encoding='utf-8')
    barlow = FONTS_DIR / 'BarlowCondensed-Black.ttf'
    anton = FONTS_DIR / 'Anton-Regular.ttf'
    font_css = ''
    if barlow.is_file():
        font_css += f"@font-face {{ font-family: 'ACDisplayCondensed'; src: url('{barlow.resolve().as_uri()}') format('truetype'); font-weight: 900; }}\n"
    if anton.is_file():
        font_css += f"@font-face {{ font-family: 'ACDisplayAnton'; src: url('{anton.resolve().as_uri()}') format('truetype'); font-weight: 400; }}\n"

    # Cards-only overlay (captions remain owned by AutoClip's existing template/ASS path to avoid double captions)
    render_payload = {**payload, 'captions': []}
    safe_payload_json = json.dumps(render_payload, ensure_ascii=False).replace('</', '<\\/')
    safe_layer_json = json.dumps(layer).replace('</', '<\\/')
    html_path = work_dir / f'motion_v3_{layer}.html'
    html_path.write_text(
        f'<!DOCTYPE html><html><head><meta charset="utf-8"><style>'
        f'{font_css}html,body{{margin:0;padding:0;width:{W}px;height:{H}px;background:transparent;overflow:hidden;}}'
        f'{css_text}</style></head><body><div id="root"></div><script>{js_text}</script>'
        f'<script>window.__kit=window.ACMotionKit.mount(document.getElementById("root"),'
        f'{safe_payload_json},{{layer:{safe_layer_json}}});'
        f'window.renderFrame=function(t){{return window.__kit.renderFrame(t);}};'
        f'window.__AC_SEEK__=window.renderFrame;</script></body></html>',
        encoding='utf-8',
    )

    total_frames = max(1, int(math.ceil(max(0.2, win_end - win_start) * FPS)))
    png_dir = work_dir / f'pngs_{layer}'
    png_dir.mkdir(parents=True, exist_ok=True)
    unique_pngs: dict[str, Path] = {}
    runs: list[tuple[Path, int]] = []

    with sync_playwright() as p:
        try:
            browser = p.chromium.launch(headless=True)
        except Exception:
            browser = p.chromium.launch(headless=True, channel='chrome')
        from backend.services.studio.chromium_sandbox import install_sync_sandbox

        page = browser.new_page(viewport={'width': W, 'height': H}, device_scale_factor=1)
        # Hard-block all external network egress and out-of-root file:// reads
        install_sync_sandbox(page, [work_dir, html_path.parent])
        page.goto(html_path.resolve().as_uri(), wait_until='load')
        page.evaluate('() => document.fonts.ready')

        # Pixel-level QC gate for any custom_scene card: 0.5% <= non-transparent coverage <= 65%
        if layer == 'front':
            cs_cards = [c for c in (payload.get('cards') or []) if c.get('kind') == 'custom_scene']
            for cs in cs_cards:
                mid_t = (float(cs.get('start', 0.0)) + float(cs.get('end', 1.0))) / 2.0
                page.evaluate('t => window.__AC_SEEK__(t)', mid_t)
                qc_png = work_dir / f"cs_qc_{cs.get('id', 'cs')}.png"
                cs_id = str(cs.get('id', ''))
                frame_loc = page.locator(f'[data-card-id="{cs_id}"] iframe.mk-cs-frame')
                if frame_loc.count() > 0:
                    page.evaluate("() => { const s = document.querySelector('.ac-mk-chest-scrim'); if (s) s.style.display = 'none'; }")
                    try:
                        frame_loc.first.screenshot(path=str(qc_png), omit_background=True)
                    finally:
                        page.evaluate("() => { const s = document.querySelector('.ac-mk-chest-scrim'); if (s) s.style.display = ''; }")
                    ok_cov, cov = check_custom_scene_pixel_coverage(qc_png)
                else:
                    ok_cov, cov = False, 0.0
                if not ok_cov:
                    logger.warning(
                        'custom_scene %s failed pixel QC (coverage=%.4f not in [%.3f, %.2f]); degrading to fallback',
                        cs.get('id'),
                        cov,
                        CUSTOM_SCENE_MIN_COVERAGE,
                        CUSTOM_SCENE_MAX_COVERAGE,
                    )
                    browser.close()
                    degraded = degrade_custom_scene_card(payload, str(cs.get('id')))
                    return _render_kit_layer_ffv1(
                        degraded,
                        win_start=win_start,
                        win_end=win_end,
                        work_dir=work_dir,
                        layer=layer,
                    )

        last_digest = None
        for idx in range(total_frames):
            t = win_start + (idx / FPS)
            state_hash = page.evaluate('t => window.renderFrame(t)', t)
            digest = hashlib.md5(str(state_hash).encode('utf-8')).hexdigest()[:12]
            if digest not in unique_pngs:
                png = png_dir / f'f_{digest}.png'
                page.screenshot(path=str(png), omit_background=True)
                unique_pngs[digest] = png
            if runs and last_digest == digest:
                runs[-1] = (runs[-1][0], runs[-1][1] + 1)
            else:
                runs.append((unique_pngs[digest], 1))
                last_digest = digest
        browser.close()

    from backend.services.studio.packaging_html import concat_quote

    concat_txt = work_dir / f'concat_{layer}.txt'
    lines: list[str] = []
    for png, count in runs:
        lines.append(f'file {concat_quote(png.resolve())}')
        lines.append(f'duration {count / FPS:.6f}')
    if runs:
        lines.append(f'file {concat_quote(runs[-1][0].resolve())}')
    concat_txt.write_text('\n'.join(lines) + '\n', encoding='utf-8')

    out_mkv = work_dir / f'overlay_{layer}.mkv'
    overlay_timeout = max(120.0, max(1.0, float(win_end) - float(win_start)) * 8.0 + 60.0)
    _run_ffmpeg(
        [
            get_ffmpeg_path(), '-y', '-loglevel', 'error',
            '-f', 'concat', '-safe', '0', '-i', str(concat_txt),
            '-r', str(FPS),
            '-c:v', 'ffv1', '-level', '3', '-threads', '4', '-slices', '4', '-slicecrc', '0', '-g', '1',
            '-pix_fmt', 'yuva420p',
            str(out_mkv),
        ],
        timeout=overlay_timeout,
        check=True,
    )
    return out_mkv


def _composite_motion_v3(
    base_video: Path,
    bundle: MotionV3Bundle,
    dest_video: Path,
    work_dir: Path,
) -> None:
    """Composite front overlay + optional windowed 3D depth back layer + SFX via hardware encoder."""
    ffmpeg = get_ffmpeg_path()
    ff_inputs = ['-i', str(base_video), '-i', str(bundle.front_overlay)]
    sfx_in_offset = 2

    matte_mp4: Path | None = None
    if bundle.back_window and bundle.back_overlay and subject_matte.available():
        d0, d1 = bundle.back_window
        cand = work_dir / 'subject_matte_window.mp4'
        res = subject_matte.generate_scene_matte(
            base_video,
            start=d0,
            duration=max(0.2, d1 - d0),
            picture_filter='[0:v]null[pic]',
            picture_label='pic',
            fps=FPS,
            dest=cand,
        )
        if res is not None and cand.exists():
            matte_mp4 = cand

    if bundle.back_window and bundle.back_overlay and matte_mp4 is not None:
        d0, d1 = bundle.back_window
        ff_inputs += ['-i', str(bundle.back_overlay), '-i', str(matte_mp4)]
        sfx_in_offset = 4
        video_fc = (
            '[0:v]split=2[bg][fgsrc];'
            f'[2:v]setpts=PTS+{d0:.3f}/TB[back_s];'
            f"[bg][back_s]overlay=0:0:eof_action=pass:enable='between(t,{d0:.3f},{d1:.3f})'[with_back];"
            f'[3:v]scale={W}:{H}:flags=bilinear,format=gray,setpts=PTS+{d0:.3f}/TB[mgray];'
            f"[fgsrc]trim=start={d0:.3f}:end={d1:.3f},format=rgba[fgrgba];"
            '[fgrgba][mgray]alphamerge[fgcut];'
            f"[with_back][fgcut]overlay=0:0:eof_action=pass:enable='between(t,{d0:.3f},{d1:.3f})'[with_depth];"
            '[with_depth][1:v]overlay=0:0:shortest=1[vout]'
        )
    else:
        video_fc = '[0:v][1:v]overlay=0:0:shortest=1[vout]'

    base_has_audio = audio.has_audio(base_video)
    enc = video_encoder.encoder()
    if base_has_audio:
        audio_filters: list[str] = []
        mix_labels = ['[0:a]']
        for idx, ev in enumerate(bundle.payload.get('sfx_events') or []):
            wav = bundle.sfx_files.get(str(ev.get('sfx', '')))
            if not wav or not wav.is_file():
                continue
            in_idx = sfx_in_offset + len(audio_filters)
            ff_inputs += ['-i', str(wav)]
            delay_ms = max(0, int(round(float(ev.get('t', 0.0)) * 1000)))
            gain_db = float(ev.get('gain_db', -14.0))
            lbl = f'[sfx{idx}]'
            audio_filters.append(f'[{in_idx}:a]adelay={delay_ms}|{delay_ms},volume={gain_db:.1f}dB{lbl}')
            mix_labels.append(lbl)

        if audio_filters:
            audio_fc = ';'.join(audio_filters) + f';{"".join(mix_labels)}amix=inputs={len(mix_labels)}:duration=first:normalize=0[aout]'
        else:
            audio_fc = '[0:a]anull[aout]'

        cmd_prefix = [ffmpeg, '-y', '-loglevel', 'error', *ff_inputs, '-filter_complex', f'{video_fc};{audio_fc}', '-map', '[vout]', '-map', '[aout]']
        tail = ['-c:a', 'aac', '-b:a', '128k', str(dest_video)]
    else:
        cmd_prefix = [ffmpeg, '-y', '-loglevel', 'error', *ff_inputs, '-filter_complex', video_fc, '-map', '[vout]']
        tail = ['-an', str(dest_video)]
    clip_duration = float((bundle.payload or {}).get('duration') or 60.0)
    composite_timeout = max(180.0, max(1.0, clip_duration) * 10.0 + 60.0)
    try:
        _run_ffmpeg(
            [*cmd_prefix, *video_encoder.h264_args(W, H, enc), *tail],
            timeout=composite_timeout,
            check=True,
        )
    except subprocess.CalledProcessError:
        if enc == video_encoder.SOFTWARE:
            raise
        _run_ffmpeg(
            [*cmd_prefix, *video_encoder.h264_args(W, H, video_encoder.SOFTWARE), *tail],
            timeout=composite_timeout,
            check=True,
        )


def enhance_rendered_clip(
    *,
    draft: Any,
    entries: list[dict[str, Any]],
    rendered_path: Path,
    features: dict[str, Any] | None,
    html_template: str | None = None,
    preferred_skin: MotionSkin = 'kinetic_frameless',
    brand_kit: dict[str, Any] | None = None,
    framing_samples: list[dict[str, Any]] | None = None,
    llm_call: LlmCallable | None = None,
) -> bool:
    """Apply Motion Spec v3 storytelling overlays & windowed 3D depth in-place onto ``rendered_path``.

    Returns ``True`` only when enhanced successfully. On flag-off or ANY runtime failure,
    leaves ``rendered_path`` completely untouched and returns ``False`` (100% silent fallback).
    """
    if not motion_spec_v3_enabled(features):
        return False
    if getattr(draft, 'aspect', None) != 'portrait':
        return False
    if not rendered_path.is_file():
        return False

    try:
        words, duration = extract_word_tokens_from_entries(entries, list(getattr(draft, 'scenes', []) or []))
        if not words or duration < 4.0:
            return False

        if framing_samples is None:
            framing_samples = sample_portrait_framing(rendered_path, duration)

        payload = plan_motion_spec_v3(
            words,
            duration=duration,
            features=features,
            template_id=html_template or 'kinetic_slam_pro',
            preferred_skin=preferred_skin,
            brand_kit=brand_kit,
            framing_samples=framing_samples,
            llm_call=llm_call,
        )
        if not payload or not payload.get('cards'):
            return False

        with tempfile.TemporaryDirectory(prefix='ac-motion-v3-', ignore_cleanup_errors=True) as tmp:
            work_dir = Path(tmp)
            front_mkv = _render_kit_layer_ffv1(payload, win_start=0.0, win_end=duration, work_dir=work_dir, layer='front')

            back_cards = [c for c in payload['cards'] if c.get('depth_layer') == 'back']
            back_window: tuple[float, float] | None = None
            back_mkv: Path | None = None
            if back_cards:
                # Defensively matte only the single primary back-layer window (validator caps at 1).
                primary_back = back_cards[0]
                d0 = max(0.0, float(primary_back['start']) - 0.1)
                d1 = min(duration, float(primary_back['end']) + 0.1)
                back_window = (round(d0, 3), round(d1, 3))
                back_mkv = _render_kit_layer_ffv1(payload, win_start=d0, win_end=d1, work_dir=work_dir, layer='back')

            sfx_files = synth_local_sfx(work_dir / 'sfx')
            bundle = MotionV3Bundle(
                payload=payload,
                front_overlay=front_mkv,
                back_overlay=back_mkv,
                back_window=back_window,
                sfx_files=sfx_files,
            )
            enhanced_tmp = work_dir / 'enhanced.motionv3.mp4'
            _composite_motion_v3(rendered_path, bundle, enhanced_tmp, work_dir)
            if enhanced_tmp.is_file() and enhanced_tmp.stat().st_size > 0:
                staged = rendered_path.with_name(f'.{rendered_path.name}.motionv3.tmp')
                try:
                    from backend.services.studio import store as _studio_store
                    shutil.copy2(str(enhanced_tmp), str(staged))
                    _studio_store._replace_state(staged, rendered_path)
                    return True
                finally:
                    if staged.exists():
                        staged.unlink(missing_ok=True)
            return False
    except Exception as exc:  # noqa: BLE001 — 100% silent fallback contract (except cancellation)
        from backend.core.project_cancellation import JobStopped, ProjectDeleted, ServiceRestarted
        if isinstance(exc, (JobStopped, ProjectDeleted, ServiceRestarted)):
            raise
        logger.warning('Motion Spec v3 pipeline degraded silently to classic render: %s', exc)
        return False
