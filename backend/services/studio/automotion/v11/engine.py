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


def _find_bundled_gsap_path() -> Path | None:
    backend_root = Path(__file__).resolve().parents[4]
    cand = backend_root / "assets" / "automotion_sdk" / "gsap.min.js"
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
        cues = list(bilingual_cues) if bilingual_cues is not None else parse_bilingual_srt_cues(srt_path)
        planned_beats = beats if beats is not None else plan_v11_beats_from_cues(cues, duration_sec=dur, title=title)

        placements: list[dict[str, Any]] = []
        if aspect == "16:9":
            zones = detect_shot_face_zones(src, sample_interval_sec=0.5, max_sec=dur)
            placements = build_placement_timeline(zones, default_side="right", min_window_sec=1.5)

        safe_beats = enforce_beat_dwell_guardrails(
            planned_beats,
            placement_windows=tuple(placements),
            broll_windows=native_graphic_windows,
        )
        if not safe_beats:
            return AutoMotionV11RunResult(
                output_mp4_path="",
                kit_id=kit.kit_id,
                aspect=aspect,
                duration_sec=dur,
                approved_artifacts=[],
                placement_windows=placements,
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
        html_file.write_text(render_overlay_html(scene, kit, gsap_src=gsap_path.resolve().as_uri()), encoding="utf-8")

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
                fallback_reason="runtime_missing",
            )

        # Composite transparent HTML/GSAP overlay onto the source clip (or 9:16 PiP split base)
        if active_pip is not None:
            out_w, out_h = 1080, 1920
            split_fc = build_pip_split_filter_complex(w, h, out_w, out_h, active_pip)
            fc = (
                f"{split_fc};"
                f"[1:v]scale={out_w}:{out_h}:flags=lanczos[ov];"
                f"[base_split][ov]overlay=0:0:shortest=1[vout]"
            )
        else:
            fc = (
                f"[1:v]scale={w}:{h}:flags=lanczos[ov];"
                f"[0:v][ov]overlay=0:0:shortest=1[vout]"
            )
        subprocess.run(
            [
                get_ffmpeg_path(), "-v", "error", "-y",
                "-i", str(src),
                "-i", str(rendered_mov),
                "-filter_complex", fc,
                "-map", "[vout]", "-map", "0:a?",
                "-c:v", "libx264", "-preset", "fast", "-crf", "19", "-pix_fmt", "yuv420p",
                "-c:a", "copy",
                str(out_path),
            ],
            check=True,
            timeout=180,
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
            fallback_reason=None,
        )
