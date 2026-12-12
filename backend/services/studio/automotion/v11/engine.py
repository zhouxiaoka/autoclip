"""AutoMotion v11 Production Engine — Main Pipeline Bridge (`studio_bridge` -> `AutoMotionV11Engine`).

Consumes an ALREADY-FRAMED, semantically complete clip MP4 (from Editorial Clip Engine
+ `framing.py` face-tracking) and its time-aligned (single or bilingual) SRT, then:
1. Detects aspect (16:9 vs 9:16) and per-shot face-side negative space (1.5s hysteresis).
2. Selects a measured `extract-taste` Style Kit from the 20-kit registry (zero repetition).
3. Plans grounded high-information-gain beats from real spoken metrics & narrative cues,
   enforcing minimum readable dwell time (`>= 3.0s-4.5s`).
4. Renders deterministic HTML/CSS + GSAP 3.12 transparent Alpha `.mov` via headless Chromium
   and composites onto the face-tracked clip MP4 (100% fail-safe fallback if runtime missing).

Strict portable-Python contract: zero top-level `numpy`, `PIL`, `cv2`, or `playwright` imports.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import hashlib
import logging
from pathlib import Path
import re
import subprocess
import tempfile
from typing import Any, Literal

from backend.services.studio.automotion.v10.semantic_director import extract_spoken_metrics
from backend.services.studio.automotion.v10.signals import AsrCue
from backend.services.studio.automotion.v11.editorial_fonts import (
    build_editorial_font_face_css,
)
from backend.services.studio.automotion.v11.editorial_recipes import (
    RegionLuminance,
    build_beat_zoom_filter,
    evaluate_behind_head_gate,
    evaluate_negative_space_gate,
    measure_matte_fg_coverage,
    measure_region_luminance,
    plan_v12_beats_with_llm,
    render_back_masthead_html,
    resolve_contrast_mode,
    snap_beat_to_trigger_word,
)
from backend.services.studio.automotion.v11.editorial_sfx import (
    build_sfx_audio_mix_graph,
    plan_sfx_events,
)
from backend.services.studio.automotion.v11.editorial_styles import (
    resolve_editorial_master_style,
)
from backend.services.studio.automotion.v11.face_layout import (
    PipScreencastProfile,
    build_pip_split_filter_complex,
    build_placement_timeline,
    detect_pip_screencast_layout,
    detect_shot_face_zones,
)
from backend.services.studio.automotion.v11.html_overlay import (
    HtmlOverlayScene,
    OverlayBeat,
    SubtitleCue,
    enforce_beat_dwell_guardrails,
    render_html_to_alpha_mov,
    render_overlay_html,
)
from backend.services.studio.automotion.v11.style_kits import (
    GLOBAL_STYLE_KIT_REGISTRY,
    StyleKit,
)
from backend.utils.ffmpeg_utils import get_ffmpeg_path, get_ffprobe_path

logger = logging.getLogger(__name__)

_SRT_TIME_RE = re.compile(
    r"(\d{1,2}):(\d{2}):(\d{2})[,.](\d{3})\s*-->\s*(\d{1,2}):(\d{2}):(\d{2})[,.](\d{3})"
)


@dataclass
class AutoMotionV11RunResult:
    """Result contract compatible with `studio_bridge.apply_automotion_post_packaging`."""

    output_mp4_path: str
    kit_id: str
    aspect: Literal["16:9", "9:16"]
    duration_sec: float
    approved_artifacts: list[dict[str, Any]] = field(default_factory=list)
    placement_windows: list[dict[str, Any]] = field(default_factory=list)
    clean_breathe_ratio: float = 1.0
    master_style_id: str | None = None
    sfx_events_count: int = 0
    snapped_beats_count: int = 0
    fallback_reason: str | None = None


def _to_sec(h: str, m: str, s: str, ms: str) -> float:
    return int(h) * 3600 + int(m) * 60 + int(s) + int(ms) / 1000.0


def parse_bilingual_srt_cues(srt_path: Path | str | None) -> list[SubtitleCue]:
    """Parse single-line or 2-line bilingual SRT into `SubtitleCue` entries (pure stdlib)."""
    if srt_path is None:
        return []
    path = Path(srt_path)
    if not path.is_file():
        return []
    try:
        raw = path.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return []

    cues: list[SubtitleCue] = []
    for block in re.split(r"\r?\n\s*\r?\n", raw.strip()):
        lines = [ln.strip() for ln in block.splitlines() if ln.strip()]
        if len(lines) < 2:
            continue
        match_idx = -1
        match_obj = None
        for idx, line in enumerate(lines):
            m = _SRT_TIME_RE.search(line)
            if m:
                match_idx = idx
                match_obj = m
                break
        if match_obj is None:
            continue
        start = _to_sec(*match_obj.groups()[:4])
        end = _to_sec(*match_obj.groups()[4:])
        text_lines = lines[match_idx + 1 :]
        if not text_lines or end <= start:
            continue
        primary = text_lines[0]
        secondary = " ".join(text_lines[1:]).strip() if len(text_lines) >= 2 else ""
        cues.append(SubtitleCue(start=round(start, 3), end=round(end, 3), text=primary, secondary_text=secondary))
    return cues


def _probe_video_meta(video_path: Path) -> tuple[int, int, float, float]:
    """Return `(width, height, duration_sec, fps)` via ffprobe."""
    cmd = [
        get_ffprobe_path(),
        "-v", "error",
        "-select_streams", "v:0",
        "-show_entries", "stream=width,height,r_frame_rate:format=duration",
        "-of", "default=nw=1",
        str(video_path),
    ]
    out = subprocess.check_output(cmd, text=True, encoding="utf-8", errors="replace", timeout=15)
    vals: dict[str, str] = {}
    for line in out.splitlines():
        if "=" in line:
            k, v = line.split("=", 1)
            vals[k.strip()] = v.strip()
    w = int(vals.get("width", "1280"))
    h = int(vals.get("height", "720"))
    dur = float(vals.get("duration", "0.0"))
    fps_raw = vals.get("r_frame_rate", "30/1")
    if "/" in fps_raw:
        num, den = fps_raw.split("/", 1)
        fps = float(num) / max(1.0, float(den))
    else:
        fps = float(fps_raw or 30.0)
    fps = max(15.0, min(60.0, fps))
    return w, h, dur, fps


def select_style_kit(
    *,
    kit_id: str | None = None,
    genre: str | None = None,
    title: str = "",
) -> StyleKit:
    """Resolve a Style Kit from the 20-kit registry (explicit -> genre -> deterministic variety)."""
    if kit_id and kit_id in GLOBAL_STYLE_KIT_REGISTRY.list_ids():
        return GLOBAL_STYLE_KIT_REGISTRY.get(kit_id)
    if genre:
        return GLOBAL_STYLE_KIT_REGISTRY.resolve_for_genre(genre)
    ids = GLOBAL_STYLE_KIT_REGISTRY.list_ids()
    if title.strip():
        digest = int(hashlib.sha256(title.strip().encode("utf-8")).hexdigest()[:8], 16)
        return GLOBAL_STYLE_KIT_REGISTRY.get(ids[digest % len(ids)])
    return GLOBAL_STYLE_KIT_REGISTRY.get("studio-dark-glass")


def _kpi_value_and_suffix(display_value: str, numeric_value: float) -> tuple[float, str]:
    """Extract clean counter target and display suffix from a spoken metric without bogus `%`."""
    raw = display_value.strip()
    low = raw.lower()
    m = re.search(r"(\d+(?:\.\d+)?)", raw)
    num = float(m.group(1)) if m else abs(float(numeric_value))
    if "%" in raw:
        return num, "%"
    if "trillion" in low or "万亿" in raw:
        return num, "万亿" if "万亿" in raw else "T"
    if "billion" in low or "十亿" in raw:
        return num, "B"
    if "million" in low or "百万" in raw:
        return num, "M"
    if "亿" in raw:
        return num, "亿"
    if "万" in raw:
        return num, "万"
    if low.endswith("x") or "倍" in raw:
        return num, "倍" if "倍" in raw else "x"
    if low.endswith("k"):
        return num, "K"
    return num, ""


def plan_v11_beats_from_cues(
    cues: list[SubtitleCue],
    *,
    duration_sec: float,
    title: str = "",
) -> tuple[OverlayBeat, ...]:
    """Synthesize grounded, readable high-info-gain beats from real spoken cues."""
    if duration_sec < 6.0:
        return ()

    asr_cues = [AsrCue(start=c.start, end=c.end, text=f"{c.text} {c.secondary_text}".strip()) for c in cues]
    metrics = extract_spoken_metrics(asr_cues)

    beats: list[OverlayBeat] = []
    if len(metrics) >= 2:
        # Beat 1: KPI / Spoken Figure highlight (prefer non-calendar-year figures)
        non_year = [m for m in metrics if not (1900 <= abs(m.numeric_value) <= 2099 and "%" not in m.display_value)]
        m0 = non_year[0] if non_year else metrics[0]
        kpi_val, kpi_suffix = _kpi_value_and_suffix(m0.display_value, m0.numeric_value)
        b1_start = max(0.8, min(duration_sec - 5.0, m0.start))
        b1_end = min(duration_sec - 0.8, max(b1_start + 5.5, m0.end + 3.5))
        beats.append(
            OverlayBeat(
                beat_id="auto_kpi",
                kind="kpi_counter",
                start=round(b1_start, 2),
                end=round(b1_end, 2),
                kicker="",
                title=(title or m0.label)[:26],
                payload={
                    "target_value": kpi_val,
                    "suffix": kpi_suffix,
                    "mark_pct": min(100.0, max(18.0, kpi_val if kpi_suffix == "%" else 78.0)),
                    "note": m0.cue_text[:48],
                },
            )
        )
        # Beat 2: Grounded bar comparison in the second half
        b2_start = max(b1_end + 1.2, duration_sec * 0.45)
        b2_end = min(duration_sec - 0.6, max(b2_start + 7.0, duration_sec * 0.88))
        if b2_end - b2_start >= 4.8:
            bars = [
                {
                    "label": m.display_value[:10],
                    "value": max(1e-3, abs(m.numeric_value)),
                    "display": m.display_value,
                    "highlight": idx == len(metrics[:3]) - 1,
                    "reveal_at": round(b2_start + 0.6 + idx * 1.4, 2),
                }
                for idx, m in enumerate(metrics[:3])
            ]
            beats.append(
                OverlayBeat(
                    beat_id="auto_bars",
                    kind="svg_bar_curve",
                    start=round(b2_start, 2),
                    end=round(b2_end, 2),
                    kicker="",
                    title=(title or "核心数据脉络")[:26],
                    payload={
                        "foot_left": "",
                        "foot_right": " · ".join(m.display_value for m in metrics[:3]),
                        "bars": bars,
                    },
                )
            )
    elif cues and duration_sec >= 12.0:
        # Silence > Slop: NEVER force a generic checklist/ladder card onto pure story or
        # data-free interviews. Emit at most 1 ultra-restrained frameless kinetic_quote
        # ONLY if a strong standalone punchline exists; otherwise let the speaker breathe.
        punchline = _pick_strongest_punchline_cue(cues, duration_sec)
        if punchline is not None:
            q_start = max(1.2, min(duration_sec - 3.6, punchline.start))
            q_end = min(duration_sec - 0.8, max(q_start + 3.4, punchline.end + 1.2))
            if q_end - q_start >= 2.2:
                beats.append(
                    OverlayBeat(
                        beat_id="auto_quote",
                        kind="kinetic_quote",
                        start=round(q_start, 2),
                        end=round(q_end, 2),
                        kicker="",
                        title=punchline.text[:36],
                        payload={
                            "quote": punchline.text[:36],
                            "sub": punchline.secondary_text[:48] if punchline.secondary_text else "",
                        },
                    )
                )
    return tuple(beats)


_INSIGHT_MARKERS = (
    "不是", "而是", "真正", "核心", "本质", "其实", "关键", "最重要", "换句话说", "因为", "所以",
    "never", "always", "truth", "actually", "instead", "because", "most people", "the real", "matters",
)
_FILLER_ONLY_RE = re.compile(
    r"^[\s,，.。!！?？~～]*(?:嗯+|啊+|哦+|哈+|对+|是的|好的|行|然后|就是|那个|yeah|yep|right|okay|ok|uh+|um+|hmm+)[\s,，.。!！?？~～]*$",
    re.IGNORECASE,
)


def _pick_strongest_punchline_cue(cues: list[SubtitleCue], duration_sec: float) -> SubtitleCue | None:
    """Select at most 1 high-conviction quote cue for pure-story clips, or None (Silence > Slop)."""
    best_cue: SubtitleCue | None = None
    best_score = 0.0
    for cue in cues:
        text = cue.text.strip()
        if not text or _FILLER_ONLY_RE.match(text):
            continue
        # Too short = conversational fragment; too long = rambling run-on
        if len(text) < 10 or len(text) > 42:
            continue
        if cue.start >= duration_sec - 3.0:
            continue
        low = text.lower()
        score = 0.0
        if any(m in low for m in _INSIGHT_MARKERS):
            score += 3.0
        if any(p in text for p in ("？", "！", "?", "!", "—", "：")):
            score += 1.2
        if 14 <= len(text) <= 32:
            score += 1.0
        if score >= 3.0 and score > best_score:
            best_score = score
            best_cue = cue
    return best_cue


def _detect_source_burned_subtitle_band(video_path: Path, duration_sec: float) -> tuple[float, float] | None:
    """Reuse Studio's burned_subtitles detector lazily (portable-Python safe)."""
    try:
        from backend.services.studio.burned_subtitles import detect

        found, band = detect(video_path, float(duration_sec or 0.0))
        if found and isinstance(band, (tuple, list)) and len(band) == 2:
            return (float(band[0]), float(band[1]))
    except Exception as exc:  # noqa: BLE001
        logger.debug("v11 burned-subtitle probe skipped (%s)", type(exc).__name__)
    return None


def plan_v12_editorial_beats(
    cues: list[SubtitleCue],
    *,
    duration_sec: float,
    title: str = "",
    speaker_name: str = "",
    speaker_role: str = "",
    luminance: RegionLuminance | None = None,
    median_face_cx: float | None = None,
    matte_available: bool = False,
    matte_fg_coverage: float | None = None,
) -> tuple[OverlayBeat, ...]:
    """Plan pure-editorial, zero-ClipArt beats grounded in real spoken cues & frame geometry.

    Applies Silence > Slop throughout:
    - `behind_head_masthead`: only when portrait matte & top-band contrast gate pass.
    - `editorial_lower_third`: only when speaker/source identity is explicitly known.
    - `hero_stat_tabular`: only when real spoken metrics exist (zero SVG clipart).
    - `negative_space_title`: only when speaker face is clearly off-center & negative space readable.
    - `borderless_editorial_qa`: only when a high-conviction question or punchline cue exists.
    """
    if duration_sec < 6.0:
        return ()

    lum = luminance or RegionLuminance()
    top_contrast = resolve_contrast_mode(lum.top_band, allow_dark_ink=True)
    beats: list[OverlayBeat] = []

    # 1. Optional 3-layer `behind_head_masthead` opening (V3 老陳影像研究室)
    short_title = (title or "").strip()[:16]
    if short_title:
        ok_bh, _ = evaluate_behind_head_gate(
            matte_available=matte_available,
            fg_coverage=matte_fg_coverage,
            top_luminance=lum.top_band,
        )
        if ok_bh:
            beats.append(
                OverlayBeat(
                    beat_id="ed_masthead",
                    kind="behind_head_masthead",
                    start=0.5,
                    end=min(duration_sec - 1.0, 4.0),
                    kicker="NO. 01 · FEATURE",
                    title=short_title,
                    payload={
                        "masthead": short_title,
                        "issue": "NO. 01 · FEATURE",
                        "contrast_mode": top_contrast,
                    },
                )
            )

    # 2. Minimalist documentary lower-third identity plate (H4 Johnny Harris)
    if speaker_name.strip() and duration_sec >= 10.0:
        lt_start = 1.4 if not beats else min(duration_sec - 4.0, 4.6)
        lt_end = min(duration_sec - 1.0, lt_start + 3.6)
        if lt_end - lt_start >= 2.2:
            beats.append(
                OverlayBeat(
                    beat_id="ed_lower_third",
                    kind="editorial_lower_third",
                    start=round(lt_start, 2),
                    end=round(lt_end, 2),
                    kicker=speaker_role.strip()[:36],
                    title=speaker_name.strip()[:28],
                    payload={
                        "name": speaker_name.strip()[:28],
                        "role": speaker_role.strip()[:36],
                        "contrast_mode": resolve_contrast_mode(lum.bottom_band, allow_dark_ink=True),
                    },
                )
            )

    # 3. `hero_stat_tabular` when real spoken metrics exist (H5 何同学 / Apple — zero SVG!)
    asr_cues = [AsrCue(start=c.start, end=c.end, text=f"{c.text} {c.secondary_text}".strip()) for c in cues]
    metrics = extract_spoken_metrics(asr_cues)
    non_year = [m for m in metrics if not (1900 <= abs(m.numeric_value) <= 2099 and "%" not in m.display_value)]
    chosen_metric = non_year[0] if non_year else (metrics[0] if metrics else None)

    occupied_windows = [(b.start, b.end) for b in beats]

    def _free_window(s: float, e: float) -> bool:
        return all(e <= os_ - 0.6 or s >= oe + 0.6 for os_, oe in occupied_windows)

    if chosen_metric is not None:
        val, suffix = _kpi_value_and_suffix(chosen_metric.display_value, chosen_metric.numeric_value)
        decimals = 1 if ("." in chosen_metric.display_value and val % 1 != 0) else 0
        s_start = max(1.0, min(duration_sec - 4.0, chosen_metric.start))
        if not _free_window(s_start, min(duration_sec - 0.8, s_start + 3.8)) and occupied_windows:
            s_start = max(oe for _, oe in occupied_windows) + 0.8
        s_end = min(duration_sec - 0.8, max(s_start + 3.8, chosen_metric.end + 2.0))
        if s_end - s_start >= 3.0 and _free_window(s_start, s_end):
            neg_side, _ = evaluate_negative_space_gate(face_cx=median_face_cx, luminance=lum)
            stat_side = neg_side or "right"
            stat_lum = lum.right_zone if stat_side == "right" else lum.left_zone
            beats.append(
                OverlayBeat(
                    beat_id="ed_hero_stat",
                    kind="hero_stat_tabular",
                    start=round(s_start, 2),
                    end=round(s_end, 2),
                    kicker="",
                    title=(chosen_metric.label or title or "核心数据")[:24],
                    payload={
                        "target_value": val,
                        "suffix": suffix,
                        "decimals": decimals,
                        "label": (chosen_metric.label or title or "核心数据")[:24],
                        "note": chosen_metric.cue_text[:36],
                        "side": stat_side,
                        "contrast_mode": resolve_contrast_mode(stat_lum, allow_dark_ink=True),
                    },
                )
            )
            occupied_windows.append((s_start, s_end))

    # 4. `negative_space_title` ONLY when speaker is clearly off-center (H2 Linksphotograph)
    neg_side, _ = evaluate_negative_space_gate(face_cx=median_face_cx, luminance=lum)
    if neg_side is not None and short_title and duration_sec >= 14.0:
        n_start = max(5.5, duration_sec * 0.25)
        if not _free_window(n_start, min(duration_sec - 1.0, n_start + 3.8)) and occupied_windows:
            n_start = max(oe for _, oe in occupied_windows) + 0.8
        n_end = min(duration_sec - 1.0, n_start + 3.8)
        if n_end - n_start >= 2.4 and _free_window(n_start, n_end):
            zone_lum = lum.right_zone if neg_side == "right" else lum.left_zone
            beats.append(
                OverlayBeat(
                    beat_id="ed_neg_title",
                    kind="negative_space_title",
                    start=round(n_start, 2),
                    end=round(n_end, 2),
                    kicker="EDITORIAL NOTE",
                    title=short_title,
                    payload={
                        "headline": short_title,
                        "sub": (speaker_role or "")[:32],
                        "side": neg_side,
                        "contrast_mode": resolve_contrast_mode(zone_lum, allow_dark_ink=True),
                    },
                )
            )
            occupied_windows.append((n_start, n_end))

    # 5. `borderless_editorial_qa` when a strong question or punchline cue exists (V5 Salone / V1 Ali)
    punchline = _pick_strongest_punchline_cue(cues, duration_sec)
    if punchline is not None and duration_sec >= 10.0:
        q_start = max(1.2, min(duration_sec - 3.6, punchline.start))
        q_end = min(duration_sec - 0.8, max(q_start + 3.4, punchline.end + 1.2))
        if q_end - q_start >= 2.2 and _free_window(q_start, q_end):
            beats.append(
                OverlayBeat(
                    beat_id="ed_borderless_qa",
                    kind="borderless_editorial_qa",
                    start=round(q_start, 2),
                    end=round(q_end, 2),
                    kicker="",
                    title=punchline.text[:36],
                    payload={
                        "question": punchline.text[:36],
                        "sub": punchline.secondary_text[:48] if punchline.secondary_text else "",
                        "contrast_mode": top_contrast,
                    },
                )
            )

    return tuple(sorted(beats, key=lambda b: b.start))


def _compute_clean_breathe_ratio(beats: tuple[OverlayBeat, ...], duration_sec: float) -> float:
    """Return fraction of clip duration with zero editorial graphic beats (Silence > Slop metric)."""
    if duration_sec <= 0.0:
        return 1.0
    if not beats:
        return 1.0
    intervals = sorted((max(0.0, b.start), min(duration_sec, b.end)) for b in beats if b.end > b.start)
    merged: list[tuple[float, float]] = []
    for s, e in intervals:
        if merged and s <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], e))
        else:
            merged.append((s, e))
    covered = sum(e - s for s, e in merged)
    return round(max(0.0, min(1.0, 1.0 - covered / duration_sec)), 4)


def _find_bundled_gsap_path() -> Path | None:
    repo_root = Path(__file__).resolve().parents[5]
    cand = repo_root / "backend/assets/automotion_sdk/gsap.min.js"
    if cand.is_file():
        return cand
    return None


class AutoMotionV11Engine:
    """Production AutoMotion v11 HTML/GSAP engine wired into Studio's main export pipeline."""

    def __init__(self, *, capability_tier: str = "balanced") -> None:
        self.capability_tier = capability_tier

    def run_clip(
        self,
        video_path: Path | str,
        srt_path: Path | str | None = None,
        output_mp4_path: Path | str | None = None,
        work_dir: Path | str | None = None,
        title: str = "",
        language: str = "",
        render_timeline_sheet: bool = False,
        burn_captions: bool = True,
        kit_id: str | None = None,
        genre: str | None = None,
        beats: tuple[OverlayBeat, ...] | None = None,
        bilingual_cues: tuple[SubtitleCue, ...] | None = None,
        native_graphic_windows: tuple[tuple[float, float], ...] = (),
        target_aspect: Literal["16:9", "9:16"] | None = None,
        pip_profile: PipScreencastProfile | None = None,
        burned_subtitle_band: tuple[float, float] | None = None,
        speaker_name: str = "",
        speaker_role: str = "",
        use_editorial_recipes: bool = True,
        enable_beat_zoom: bool = True,
        enable_sfx: bool = True,
        master_style_id: str | None = None,
        openai_key: str = "",
        openai_base: str = "https://api.openai.com/v1",
        gemini_key: str = "",
        **_: Any,
    ) -> AutoMotionV11RunResult:
        del language, render_timeline_sheet
        src = Path(video_path)
        if not src.is_file():
            raise FileNotFoundError(f"AutoMotion v11 input video not found: {src}")

        out_path = Path(output_mp4_path) if output_mp4_path else src.with_suffix(".v11.mp4")
        resolved_work = (
            Path(work_dir)
            if work_dir is not None
            else Path(tempfile.mkdtemp(prefix="automotion_v11_", dir=str(out_path.parent)))
        )
        resolved_work.mkdir(parents=True, exist_ok=True)

        w, h, dur, fps = _probe_video_meta(src)
        src_is_landscape = w > h
        aspect: Literal["16:9", "9:16"] = target_aspect or ("9:16" if h > w else "16:9")
        overlay_w, overlay_h = (720, 1280) if aspect == "9:16" else (1280, 720)
        render_fps = min(24, max(20, int(round(fps))))

        active_pip: PipScreencastProfile | None = None
        if aspect == "9:16" and src_is_landscape:
            active_pip = pip_profile or detect_pip_screencast_layout(src, max_sec=min(dur, 20.0))

        resolved_burned_band = burned_subtitle_band
        if resolved_burned_band is None and burn_captions:
            resolved_burned_band = _detect_source_burned_subtitle_band(src, dur)

        kit = select_style_kit(kit_id=kit_id, genre=genre, title=title)
        master_style = (
            resolve_editorial_master_style(
                style_id=master_style_id,
                genre=genre,
                title=title,
                scenario=speaker_role,
            )
            if use_editorial_recipes
            else None
        )
        cues = list(bilingual_cues) if bilingual_cues is not None else parse_bilingual_srt_cues(srt_path)
        snapped_count = 0

        placements: list[dict[str, Any]] = []
        zones = detect_shot_face_zones(src, sample_interval_sec=0.5, max_sec=dur)
        if aspect == "16:9":
            placements = build_placement_timeline(zones, default_side="right", min_window_sec=1.5)
        face_cxs = sorted(z.face_cx for z in zones if z.has_face and z.face_cx is not None)
        median_face_cx = face_cxs[len(face_cxs) // 2] if face_cxs else None
        face_cys = sorted(z.face_cy for z in zones if z.has_face and z.face_cy is not None)
        median_face_cy = face_cys[len(face_cys) // 2] if face_cys else None
        qa_position = "lower" if (median_face_cy is not None and median_face_cy < 0.44) else "top"

        luminance = measure_region_luminance(src) if use_editorial_recipes and beats is None else None
        matte_ready = False
        if use_editorial_recipes and beats is None:
            try:
                from backend.services.studio import subject_matte
                matte_ready = bool(subject_matte.available())
            except Exception:  # noqa: BLE001
                matte_ready = False

        if beats is not None:
            planned_beats = beats
        elif use_editorial_recipes:
            llm_raw = (
                plan_v12_beats_with_llm(
                    cues,
                    duration_sec=dur,
                    title=title,
                    creator=speaker_name,
                    scenario=speaker_role,
                    aspect=aspect,
                    luminance=luminance,
                    median_face_cx=median_face_cx,
                    matte_available=matte_ready,
                    openai_key=openai_key,
                    openai_base=openai_base,
                    gemini_key=gemini_key,
                )
                if (openai_key or gemini_key) and cues
                else None
            )
            if llm_raw:
                lum = luminance or RegionLuminance()
                top_contrast = resolve_contrast_mode(lum.top_band, allow_dark_ink=True)
                neg_side, _ = evaluate_negative_space_gate(face_cx=median_face_cx, luminance=lum)
                converted: list[OverlayBeat] = []
                for idx, item in enumerate(llm_raw[:5]):
                    kind = str(item.get("kind") or "")
                    bs = max(0.3, min(dur - 2.6, float(item.get("start", 0.5))))
                    be = min(dur - 0.5, max(bs + 3.0, float(item.get("end", bs + 3.8))))
                    # Word-level millisecond trigger snapping (Module A)
                    trig = str(item.get("trigger_word") or "").strip()
                    if trig and kind != "behind_head_masthead":
                        snapped = snap_beat_to_trigger_word(trig, bs, cues, pre_roll_sec=0.08)
                        if snapped is not None:
                            span = max(3.0, be - bs)
                            new_bs = max(0.3, min(dur - 2.8, snapped))
                            if all(new_bs >= prev.end + 0.35 or (new_bs + span) <= prev.start - 0.35 for prev in converted):
                                bs = new_bs
                                be = min(dur - 0.5, bs + span)
                                snapped_count += 1
                    if be - bs < 2.2:
                        continue
                    if kind == "negative_space_title" and neg_side is None:
                        kind = "borderless_editorial_qa"
                    if kind == "behind_head_masthead":
                        mt = str(item.get("masthead") or title or "")[:12]
                        converted.append(
                            OverlayBeat(
                                beat_id=f"llm_bh_{idx}",
                                kind="behind_head_masthead",
                                start=round(bs, 2),
                                end=round(be, 2),
                                kicker=str(item.get("issue") or "NO. 01 · EDITORIAL")[:28],
                                title=mt,
                                payload={
                                    "masthead": mt,
                                    "issue": str(item.get("issue") or "NO. 01 · EDITORIAL")[:28],
                                    "contrast_mode": top_contrast,
                                },
                            )
                        )
                    elif kind == "editorial_lower_third":
                        converted.append(
                            OverlayBeat(
                                beat_id=f"llm_lt_{idx}",
                                kind="editorial_lower_third",
                                start=round(bs, 2),
                                end=round(be, 2),
                                kicker=str(item.get("role") or speaker_role)[:36],
                                title=str(item.get("name") or speaker_name)[:28],
                                payload={
                                    "name": str(item.get("name") or speaker_name)[:28],
                                    "role": str(item.get("role") or speaker_role)[:36],
                                    "contrast_mode": resolve_contrast_mode(lum.bottom_band, allow_dark_ink=True),
                                },
                            )
                        )
                    elif kind == "hero_stat_tabular":
                        raw_tv = item.get("target_value", 0)
                        m_num = re.search(r"-?\d+(?:\.\d+)?", str(raw_tv if raw_tv is not None else ""))
                        tv_val = float(m_num.group(0)) if m_num else 0.0
                        side = neg_side or "right"
                        s_lum = lum.right_zone if side == "right" else lum.left_zone
                        converted.append(
                            OverlayBeat(
                                beat_id=f"llm_stat_{idx}",
                                kind="hero_stat_tabular",
                                start=round(bs, 2),
                                end=round(be, 2),
                                kicker="",
                                title=str(item.get("label") or title)[:24],
                                payload={
                                    "target_value": tv_val,
                                    "prefix": str(item.get("prefix") or "")[:6],
                                    "suffix": str(item.get("suffix") or "")[:8],
                                    "decimals": int(item.get("decimals", 0) or 0),
                                    "label": str(item.get("label") or title)[:24],
                                    "note": str(item.get("note") or "")[:36],
                                    "side": side,
                                    "contrast_mode": resolve_contrast_mode(s_lum, allow_dark_ink=True),
                                },
                            )
                        )
                    elif kind == "negative_space_title" and neg_side is not None:
                        z_lum = lum.right_zone if neg_side == "right" else lum.left_zone
                        converted.append(
                            OverlayBeat(
                                beat_id=f"llm_neg_{idx}",
                                kind="negative_space_title",
                                start=round(bs, 2),
                                end=round(be, 2),
                                kicker=str(item.get("kicker") or "KEY IDEA")[:24],
                                title=str(item.get("headline") or title)[:20],
                                payload={
                                    "kicker": str(item.get("kicker") or "KEY IDEA")[:24],
                                    "headline": str(item.get("headline") or title)[:20],
                                    "sub": str(item.get("sub") or "")[:36],
                                    "side": neg_side,
                                    "contrast_mode": resolve_contrast_mode(z_lum, allow_dark_ink=True),
                                },
                            )
                        )
                    elif kind == "evidence_spotlight":
                        converted.append(
                            OverlayBeat(
                                beat_id=f"llm_spot_{idx}",
                                kind="evidence_spotlight",
                                start=round(bs, 2),
                                end=round(be, 2),
                                kicker=str(item.get("tag") or "EVIDENCE FOCUS")[:24],
                                title=str(item.get("headline") or title)[:28],
                                payload={
                                    "tag": str(item.get("tag") or "EVIDENCE FOCUS")[:24],
                                    "headline": str(item.get("headline") or title)[:28],
                                    "focus_x": float(item.get("focus_x", 0.52) or 0.52),
                                    "focus_y": float(item.get("focus_y", 0.44) or 0.44),
                                    "contrast_mode": "light_on_dark",
                                },
                            )
                        )
                    else:
                        converted.append(
                            OverlayBeat(
                                beat_id=f"llm_qa_{idx}",
                                kind="borderless_editorial_qa",
                                start=round(bs, 2),
                                end=round(be, 2),
                                kicker=str(item.get("kicker") or "")[:24],
                                title=str(item.get("question") or item.get("headline") or title)[:36],
                                payload={
                                    "kicker": str(item.get("kicker") or "")[:24],
                                    "question": str(item.get("question") or item.get("headline") or title)[:36],
                                    "sub": str(item.get("sub") or "")[:44],
                                    "position": qa_position,
                                    "contrast_mode": (
                                        resolve_contrast_mode(lum.bottom_band, allow_dark_ink=True)
                                        if qa_position == "lower"
                                        else top_contrast
                                    ),
                                },
                            )
                        )
                planned_beats = tuple(sorted(converted, key=lambda b: b.start))
            else:
                planned_beats = plan_v12_editorial_beats(
                    cues,
                    duration_sec=dur,
                    title=title,
                    speaker_name=speaker_name,
                    speaker_role=speaker_role,
                    luminance=luminance,
                    median_face_cx=median_face_cx,
                    matte_available=matte_ready,
                )
        else:
            planned_beats = plan_v11_beats_from_cues(cues, duration_sec=dur, title=title)

        safe_beats = enforce_beat_dwell_guardrails(
            planned_beats,
            placement_windows=tuple(placements),
            broll_windows=native_graphic_windows,
        )
        breathe_ratio = _compute_clean_breathe_ratio(safe_beats, dur)
        if not safe_beats:
            return AutoMotionV11RunResult(
                output_mp4_path="",
                kit_id=kit.kit_id,
                aspect=aspect,
                duration_sec=dur,
                approved_artifacts=[],
                placement_windows=placements,
                clean_breathe_ratio=1.0,
                fallback_reason="zero_approved_cues",
            )

        gsap_path = _find_bundled_gsap_path()
        if gsap_path is None:
            return AutoMotionV11RunResult(
                output_mp4_path="",
                kit_id=kit.kit_id,
                aspect=aspect,
                duration_sec=dur,
                approved_artifacts=[],
                placement_windows=placements,
                fallback_reason="runtime_missing",
            )

        # Optional 3-layer behind-head matte compositing for `behind_head_masthead` beats.
        # Compute matte BEFORE rendering front HTML so if matte fails or has no person silhouette,
        # we cleanly convert `behind_head_masthead` -> `borderless_editorial_qa` (zero orphan issue tags!).
        behind_head_beats = [b for b in safe_beats if b.kind == "behind_head_masthead"]
        back_mov: Path | None = None
        matte_mp4: Path | None = None
        matte_dur = 0.0
        if behind_head_beats and active_pip is None:
            try:
                from backend.services.studio import subject_matte
                if subject_matte.available():
                    matte_dur = min(dur, max(b.end for b in behind_head_beats) + 0.5)
                    mw, mh = (270, 480) if h > w else (480, 270)
                    matte_dest = resolved_work / "v12_subject_matte.mp4"
                    cand_matte = subject_matte.generate_scene_matte(
                        src,
                        start=0.0,
                        duration=matte_dur,
                        picture_filter=f"[0:v]scale={w}:{h}[pic]",
                        picture_label="pic",
                        fps=render_fps,
                        dest=matte_dest,
                        work_w=mw,
                        work_h=mh,
                    )
                    if cand_matte is not None and cand_matte.is_file():
                        fg_cov = measure_matte_fg_coverage(
                            cand_matte,
                            sample_sec=min(matte_dur * 0.5, behind_head_beats[0].start + 1.0),
                        )
                        ok_cov, _ = evaluate_behind_head_gate(
                            matte_available=True,
                            fg_coverage=fg_cov,
                            top_luminance=(luminance.top_band if luminance else 0.28),
                        )
                        if ok_cov:
                            matte_mp4 = cand_matte
            except Exception as exc:  # noqa: BLE001
                logger.debug("v12 behind-head matte skipped (%s)", type(exc).__name__)
                matte_mp4 = None

        if behind_head_beats and matte_mp4 is None:
            # Never leave an orphan NO. 01 tag without the masthead — upgrade to borderless_editorial_qa
            downgraded: list[OverlayBeat] = []
            for b in safe_beats:
                if b.kind == "behind_head_masthead":
                    p = dict(b.payload or {})
                    downgraded.append(
                        OverlayBeat(
                            beat_id=b.beat_id,
                            kind="borderless_editorial_qa",
                            start=b.start,
                            end=b.end,
                            kicker=str(p.get("issue") or b.kicker or "EDITORIAL"),
                            title=str(p.get("masthead") or b.title),
                            payload={
                                "kicker": str(p.get("issue") or b.kicker or "EDITORIAL"),
                                "question": str(p.get("masthead") or b.title),
                                "sub": "",
                                "contrast_mode": p.get("contrast_mode", "light_on_dark"),
                            },
                        )
                    )
                else:
                    downgraded.append(b)
            safe_beats = tuple(downgraded)

        scene = HtmlOverlayScene(
            chapter_label="",
            duration_sec=dur,
            beats=safe_beats,
            subtitles=tuple(cues) if burn_captions else (),
            default_side="right" if aspect == "16:9" else "left",
            placement_windows=tuple(placements),
            native_graphic_windows=native_graphic_windows,
            burned_subtitle_band=resolved_burned_band,
            aspect=aspect,
            width=overlay_w,
            height=overlay_h,
        )
        html_file = resolved_work / "v11_overlay.html"
        html_file.write_text(
            render_overlay_html(
                scene,
                kit,
                gsap_src=gsap_path.resolve().as_uri(),
                master_style=master_style,
            ),
            encoding="utf-8",
        )

        alpha_mov = resolved_work / "v11_alpha.mov"
        rendered_mov = render_html_to_alpha_mov(
            html_file,
            alpha_mov,
            dur,
            width=overlay_w,
            height=overlay_h,
            fps=render_fps,
        )
        if rendered_mov is None:
            return AutoMotionV11RunResult(
                output_mp4_path="",
                kit_id=kit.kit_id,
                aspect=aspect,
                duration_sec=dur,
                approved_artifacts=[],
                placement_windows=placements,
                clean_breathe_ratio=breathe_ratio,
                fallback_reason="runtime_missing",
            )

        if matte_mp4 is not None and any(b.kind == "behind_head_masthead" for b in safe_beats):
            back_html = resolved_work / "v12_back_masthead.html"
            back_html.write_text(
                render_back_masthead_html(
                    safe_beats,
                    width=overlay_w,
                    height=overlay_h,
                    gsap_src=gsap_path.resolve().as_uri(),
                    font_face_css=build_editorial_font_face_css(),
                ),
                encoding="utf-8",
            )
            back_mov = render_html_to_alpha_mov(
                back_html,
                resolved_work / "v12_back_alpha.mov",
                matte_dur,
                width=overlay_w,
                height=overlay_h,
                fps=render_fps,
            )

        # Composite transparent HTML/GSAP overlay onto the source clip (Eye-line punch-in + solid 3-layer matte + Micro-SFX)
        zoom_vf = (
            build_beat_zoom_filter(
                w,
                h,
                safe_beats,
                max_zoom=0.10,
                focus_cx=median_face_cx if median_face_cx is not None else 0.50,
                focus_cy=median_face_cy if median_face_cy is not None else 0.36,
            )
            if (enable_beat_zoom and use_editorial_recipes and active_pip is None)
            else None
        )
        ffmpeg_inputs = ["-i", str(src), "-i", str(rendered_mov)]
        if active_pip is not None:
            out_w, out_h = 1080, 1920
            split_fc = build_pip_split_filter_complex(w, h, out_w, out_h, active_pip)
            fc = (
                f"{split_fc};"
                f"[1:v]scale={out_w}:{out_h}:flags=lanczos[ov];"
                f"[base_split][ov]overlay=0:0:shortest=1[vout]"
            )
        elif back_mov is not None and matte_mp4 is not None:
            ffmpeg_inputs += ["-i", str(back_mov), "-i", str(matte_mp4)]
            base_chain = f"[0:v]{zoom_vf}[vbase]" if zoom_vf else "[0:v]null[vbase]"
            matte_zoom = f",{zoom_vf}" if zoom_vf else ""
            # Full-range temporal-smoothed solid foreground matte (zero forehead ghosting!)
            fc = (
                f"{base_chain};"
                f"[vbase]split=2[bg0][fg0];"
                f"[2:v]scale={w}:{h}:flags=lanczos[back_ov];"
                f"[bg0][back_ov]overlay=0:0:eof_action=pass[bg_with_mast];"
                f"[3:v]scale={w}:{h}:flags=bilinear:out_range=full,format=gray,"
                f"tmix=frames=3:weights='1 2 1',"
                f"lut=y='if(gt(val\\,95)\\,255\\,if(lt(val\\,45)\\,0\\,(val-45)*5.1))'{matte_zoom},"
                f"tpad=stop_duration={max(1.0, dur - matte_dur + 1.0):.2f}:stop_mode=add:color=black[m_gray];"
                f"[bg_with_mast][fg0][m_gray]maskedmerge[mid];"
                f"[1:v]scale={w}:{h}:flags=lanczos[front_ov];"
                f"[mid][front_ov]overlay=0:0:shortest=1[vout]"
            )
        else:
            base_chain = f"[0:v]{zoom_vf}[vbase]" if zoom_vf else "[0:v]null[vbase]"
            fc = (
                f"{base_chain};"
                f"[1:v]scale={w}:{h}:flags=lanczos[ov];"
                f"[vbase][ov]overlay=0:0:shortest=1[vout]"
            )

        # Module C: Micro-SFX auto-mix onto original audio track (-19 to -21 dB)
        sfx_events = []
        audio_map = "0:a?"
        audio_codec_args = ["-c:a", "copy"]
        if enable_sfx and use_editorial_recipes:
            try:
                from backend.services.studio import audio as studio_audio
                if studio_audio.has_audio(src):
                    gain_off = (master_style.sfx_gain_db + 20.0) if master_style is not None else 0.0
                    sfx_events = plan_sfx_events(safe_beats, base_gain_offset_db=gain_off)
                    if sfx_events:
                        first_sfx_idx = len(ffmpeg_inputs) // 2
                        sfx_in, sfx_fc, a_lbl = build_sfx_audio_mix_graph(
                            sfx_events,
                            first_sfx_input_idx=first_sfx_idx,
                            base_audio_label="0:a",
                        )
                        if sfx_in and sfx_fc:
                            ffmpeg_inputs += sfx_in
                            fc = f"{fc};{sfx_fc}"
                            audio_map = a_lbl
                            audio_codec_args = ["-c:a", "aac", "-b:a", "192k"]
            except Exception as exc:  # noqa: BLE001
                logger.debug("v12 Micro-SFX mix skipped (%s)", type(exc).__name__)
                sfx_events = []

        subprocess.run(
            [
                get_ffmpeg_path(), "-v", "error", "-y",
                *ffmpeg_inputs,
                "-filter_complex", fc,
                "-map", "[vout]", "-map", audio_map,
                "-c:v", "libx264", "-preset", "fast", "-crf", "19", "-pix_fmt", "yuv420p",
                *audio_codec_args,
                str(out_path),
            ],
            check=True,
            timeout=240,
        )

        approved = [
            {
                "beat_id": b.beat_id,
                "kind": b.kind,
                "start": b.start,
                "end": b.end,
                "kit_id": kit.kit_id,
            }
            for b in safe_beats
        ]
        return AutoMotionV11RunResult(
            output_mp4_path=str(out_path),
            kit_id=kit.kit_id,
            aspect=aspect,
            duration_sec=dur,
            approved_artifacts=approved,
            placement_windows=placements,
            clean_breathe_ratio=breathe_ratio,
            master_style_id=master_style.style_id if master_style is not None else None,
            sfx_events_count=len(sfx_events),
            snapped_beats_count=snapped_count,
            fallback_reason=None,
        )
