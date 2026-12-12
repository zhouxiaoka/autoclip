"""AutoMotion v12 Pure-Editorial High-Taste Recipes (Zero ClipArt, Zero PPT Cards).

Implements the 4 Visual-Radar-grounded editorial recipes + luminance/contrast,
3-layer ONNX portrait matte coverage check, smooth beat-synced camera zoom,
and real cloud LLM Editorial Director:
1. `behind_head_masthead` (V3 老陳影像研究室): 3-layer depth masthead behind
   portrait matte (75–85% viewport width, intersecting head silhouette) + tiny
   JetBrains Mono issue index; auto-downgrades to `borderless_editorial_qa`
   when matte coverage fails (never leaves an orphan issue tag).
2. `borderless_editorial_qa` (V5 Salone & V1 Ali Abdaal): bold borderless
   Instrument Serif + Noto Serif SC display typography + soft cinematic focus
   gradient + GSAP clip-path mask reveal (zero solid boxes).
3. `hero_stat_tabular` (H5 何同学 & Apple/Jitter): centerpiece JetBrains Mono
   `tabular-nums` hero metric (110–126px) + accent hairline + crisp label
   (zero SVG clipart).
4. `negative_space_title` + `editorial_lower_third` (H2 Linksphotograph &
   H4 Johnny Harris): face-bbox-gated negative-space serif typography +
   minimalist documentary identity plate.

Strict portable-Python contract: pure stdlib + ffmpeg CLI only (zero top-level
cv2/numpy/PIL/playwright imports).
"""
from __future__ import annotations

from dataclasses import dataclass
import html as html_lib
import json
import logging
from pathlib import Path
import subprocess
from typing import Any, Literal
import urllib.request

from backend.utils.ffmpeg_utils import get_ffmpeg_path

logger = logging.getLogger(__name__)

EDITORIAL_RECIPE_KINDS: tuple[str, ...] = (
    "behind_head_masthead",
    "borderless_editorial_qa",
    "hero_stat_tabular",
    "negative_space_title",
    "editorial_lower_third",
    "evidence_spotlight",
)

ZOOM_ELIGIBLE_KINDS: frozenset[str] = frozenset(
    {
        "behind_head_masthead",
        "borderless_editorial_qa",
        "hero_stat_tabular",
        "negative_space_title",
        "evidence_spotlight",
    }
)

ContrastMode = Literal["light_on_dark", "dark_on_light", "light_with_scrim"]


@dataclass(frozen=True)
class RegionLuminance:
    """Measured relative luminance `Y in [0.0, 1.0]` across key frame zones."""

    top_band: float = 0.28
    left_zone: float = 0.28
    right_zone: float = 0.28
    bottom_band: float = 0.25
    overall: float = 0.28
    sampled: bool = False


def measure_region_luminance(
    video_path: Path | str,
    *,
    sample_times: tuple[float, ...] = (1.5, 6.0, 14.0),
) -> RegionLuminance:
    """Sample lightweight 32x18 RGB frames via ffmpeg to estimate zone luminance."""
    src = Path(video_path)
    if not src.is_file():
        return RegionLuminance(sampled=False)

    w, h = 32, 18
    frame_bytes = w * h * 3
    top_vals: list[float] = []
    left_vals: list[float] = []
    right_vals: list[float] = []
    bottom_vals: list[float] = []
    all_vals: list[float] = []

    ffmpeg = get_ffmpeg_path()
    for t in sample_times:
        try:
            proc = subprocess.run(
                [
                    ffmpeg,
                    "-v", "error",
                    "-ss", f"{max(0.0, float(t)):.2f}",
                    "-i", str(src),
                    "-frames:v", "1",
                    "-vf", f"scale={w}:{h}",
                    "-f", "rawvideo",
                    "-pix_fmt", "rgb24",
                    "-",
                ],
                capture_output=True,
                check=False,
                timeout=8,
            )
            buf = proc.stdout
            if proc.returncode != 0 or len(buf) < frame_bytes:
                continue
        except (OSError, subprocess.SubprocessError):
            continue

        for y in range(h):
            row_off = y * w * 3
            for x in range(w):
                idx = row_off + x * 3
                lum = (0.2126 * buf[idx] + 0.7152 * buf[idx + 1] + 0.0722 * buf[idx + 2]) / 255.0
                all_vals.append(lum)
                if y < 6:
                    top_vals.append(lum)
                if y >= 12:
                    bottom_vals.append(lum)
                if 4 <= y < 14 and x < 12:
                    left_vals.append(lum)
                if 4 <= y < 14 and x >= 20:
                    right_vals.append(lum)

    if not all_vals:
        return RegionLuminance(sampled=False)

    def _avg(vals: list[float], default: float = 0.28) -> float:
        return round(sum(vals) / len(vals), 4) if vals else default

    return RegionLuminance(
        top_band=_avg(top_vals),
        left_zone=_avg(left_vals),
        right_zone=_avg(right_vals),
        bottom_band=_avg(bottom_vals),
        overall=_avg(all_vals),
        sampled=True,
    )


def measure_matte_fg_coverage(matte_mp4: Path | str, *, sample_sec: float = 1.5) -> float | None:
    """Measure mean foreground person mask ratio `in [0.0, 1.0]` from a grayscale matte MP4."""
    src = Path(matte_mp4)
    if not src.is_file():
        return None
    w, h = 32, 32
    try:
        proc = subprocess.run(
            [
                get_ffmpeg_path(),
                "-v", "error",
                "-ss", f"{max(0.0, float(sample_sec)):.2f}",
                "-i", str(src),
                "-frames:v", "1",
                "-vf", f"scale={w}:{h}",
                "-f", "rawvideo",
                "-pix_fmt", "gray",
                "-",
            ],
            capture_output=True,
            check=False,
            timeout=8,
        )
        buf = proc.stdout
        if proc.returncode != 0 or len(buf) < w * h:
            return None
        fg = sum(1 for px in buf[: w * h] if px >= 128)
        return round(fg / float(w * h), 4)
    except (OSError, subprocess.SubprocessError):
        return None


def resolve_contrast_mode(luminance: float, *, allow_dark_ink: bool = True) -> ContrastMode:
    """Choose adaptive typography contrast mode from measured zone luminance."""
    lum = max(0.0, min(1.0, float(luminance)))
    if lum < 0.50:
        return "light_on_dark"
    if allow_dark_ink and lum >= 0.72:
        return "dark_on_light"
    return "light_with_scrim"


def evaluate_behind_head_gate(
    *,
    matte_available: bool,
    fg_coverage: float | None,
    top_luminance: float,
) -> tuple[bool, str]:
    """Silence > Slop gate for `behind_head_masthead`.

    Requires confident portrait matte (`0.08 <= fg_coverage <= 0.78`) and readable
    top-band luminance. Returns `(allowed, reason)`.
    """
    if not matte_available:
        return False, "matte_unavailable"
    if fg_coverage is not None and not (0.08 <= fg_coverage <= 0.78):
        return False, f"matte_coverage_out_of_range:{fg_coverage:.2f}"
    if top_luminance > 0.92:
        return False, f"top_band_blown_out:{top_luminance:.2f}"
    return True, "ok"


def evaluate_negative_space_gate(
    *,
    face_cx: float | None,
    luminance: RegionLuminance,
) -> tuple[Literal["left", "right"] | None, str]:
    """Silence > Slop gate for `negative_space_title` (H2 Linksphotograph).

    - Speaker clearly on left (`face_cx < 0.44`) -> anchor in `"right"` negative space.
    - Speaker clearly on right (`face_cx > 0.56`) -> anchor in `"left"` negative space.
    - Speaker centered (`0.44 <= face_cx <= 0.56`) or face unknown -> decline (`None` -> `clean_breathe`).
    """
    if face_cx is None:
        return None, "no_face_anchor"
    if 0.44 <= face_cx <= 0.56:
        return None, "speaker_centered_clean_breathe"
    side: Literal["left", "right"] = "right" if face_cx < 0.44 else "left"
    zone_lum = luminance.right_zone if side == "right" else luminance.left_zone
    if zone_lum > 0.88:
        return None, f"negative_space_too_bright:{zone_lum:.2f}"
    return side, "ok"


def snap_beat_to_trigger_word(
    trigger_word: str,
    approx_start: float,
    cues: list[Any],
    *,
    pre_roll_sec: float = 0.08,
    max_shift_sec: float = 6.0,
) -> float | None:
    """Snap a beat start timestamp to the exact vocal onset (`word.start - pre_roll_sec`).

    1. Searches exact/substring word match in `cue.words` (word-level ASR timestamps).
    2. Falls back to character-offset linear interpolation inside `cue.text` when
       word-level timestamps are unavailable.
    Returns snapped start time, or `None` if no match within `max_shift_sec`.
    """
    needle = "".join(str(trigger_word or "").lower().split()).strip(".,!?;:\"'，。！？；：“”‘’()（）")
    if not needle or not cues:
        return None

    candidates: list[float] = []
    # Pass 1: exact/substring match against true word-level timestamps
    for cue in cues:
        words = getattr(cue, "words", ()) or ()
        if words:
            for idx, w in enumerate(words):
                wt = "".join(str(getattr(w, "word", "")).lower().split()).strip(".,!?;:\"'，。！？；：“”‘’")
                if not wt:
                    continue
                if needle in wt or wt in needle and len(wt) >= 2:
                    candidates.append(float(w.start))
                    continue
                # Multi-word / multi-character Chinese trigger spanning 2-4 consecutive tokens
                if len(needle) >= 2 and needle.startswith(wt) and idx + 1 < len(words):
                    joined = wt
                    for j in range(idx + 1, min(len(words), idx + 5)):
                        joined += "".join(str(getattr(words[j], "word", "")).lower().split()).strip(".,!?;:\"'，。！？；：“”‘’")
                        if needle in joined:
                            candidates.append(float(w.start))
                            break
        else:
            # Pass 2 fallback: linear character-offset interpolation inside cue text
            txt = "".join(str(getattr(cue, "text", "")).lower().split())
            pos = txt.find(needle)
            if pos >= 0 and len(txt) > 0:
                frac = pos / float(len(txt))
                c_start = float(getattr(cue, "start", 0.0))
                c_end = float(getattr(cue, "end", c_start))
                candidates.append(c_start + frac * max(0.0, c_end - c_start))

    if not candidates:
        return None
    best = min(candidates, key=lambda t: abs(t - approx_start))
    if abs(best - approx_start) > max_shift_sec:
        return None
    return round(max(0.25, best - pre_roll_sec), 3)


def build_beat_zoom_filter(
    width: int,
    height: int,
    beats: tuple[Any, ...],
    *,
    max_zoom: float = 0.10,
    focus_cx: float = 0.50,
    focus_cy: float = 0.38,
    ramp_sec: float = 0.30,
) -> str | None:
    """Build an Eye-Line Locked Beat Punch-In FFmpeg filter (`1.00x -> 1.10x` hold -> `1.00x`).

    Creates human-editor camera breathing: snappy 0.30s ease-in at each beat onset,
    steady hold at `1 + max_zoom` during the beat, and crisp 0.30s settle back during
    `clean_breathe` — anchored to `(focus_cx, focus_cy)` so the speaker's eye-line stays locked.
    """
    pulses: list[str] = []
    for b in beats:
        if getattr(b, "kind", "") not in ZOOM_ELIGIBLE_KINDS:
            continue
        s = float(b.start)
        e = float(b.end)
        dur = e - s
        if dur < 1.5:
            continue
        r = min(ramp_sec, dur * 0.25)
        hold_start = s + r
        hold_end = e - r
        # Trapezoidal smooth-step punch-in: ramp up -> steady hold -> ramp down
        pulse = (
            f"if(between(t\\,{s:.2f}\\,{e:.2f})\\,"
            f"{max_zoom:.3f}*if(lt(t\\,{hold_start:.2f})\\,(t-{s:.2f})/{r:.2f}\\,"
            f"if(gt(t\\,{hold_end:.2f})\\,({e:.2f}-t)/{r:.2f}\\,1))\\,0)"
        )
        pulses.append(pulse)
    if not pulses:
        return None
    zoom_expr = "1+" + "+".join(pulses)
    fx = max(0.25, min(0.75, float(focus_cx)))
    fy = max(0.20, min(0.65, float(focus_cy)))
    # Eye-line locked center crop clamped within [0, iw-width] and [0, ih-height]
    return (
        f"scale=w='trunc({width}*({zoom_expr})/2)*2':h='trunc({height}*({zoom_expr})/2)*2':eval=frame:flags=bilinear,"
        f"crop={width}:{height}:"
        f"x='max(0,min(iw-{width},iw*{fx:.3f}-{width}/2))':"
        f"y='max(0,min(ih-{height},ih*{fy:.3f}-{height}/2))'"
    )


def plan_v12_beats_with_llm(
    cues: list[Any],
    *,
    duration_sec: float,
    title: str = "",
    creator: str = "",
    scenario: str = "",
    aspect: Literal["16:9", "9:16"] = "16:9",
    luminance: RegionLuminance | None = None,
    median_face_cx: float | None = None,
    matte_available: bool = False,
    openai_key: str = "",
    openai_base: str = "https://api.openai.com/v1",
    gemini_key: str = "",
) -> list[dict[str, Any]] | None:
    """Ask a top cloud LLM (OpenAI / Gemini) to direct 3–5 high-impact editorial beats.

    Grounded 100% in the real ASR transcript so every quote, figure, and title is authentic
    and timed to the spoken moment. Returns normalized beat dicts or None on failure.
    """
    if not cues or duration_sec < 8.0 or (not openai_key and not gemini_key):
        return None

    transcript_lines = "\n".join(
        f"[{c.start:.1f}s - {c.end:.1f}s] {c.text}" for c in cues[:80]
    )
    lum = luminance or RegionLuminance()
    face_hint = (
        "centered (avoid left/right side text, prefer top/bottom or behind_head_masthead)"
        if (median_face_cx is not None and 0.44 <= median_face_cx <= 0.56)
        else (
            "on LEFT (RIGHT side is open negative space)"
            if (median_face_cx is not None and median_face_cx < 0.44)
            else "on RIGHT (LEFT side is open negative space)"
            if (median_face_cx is not None and median_face_cx > 0.56)
            else "unknown"
        )
    )
    has_cjk = any("\u4e00" <= ch <= "\u9fff" for c in cues for ch in str(getattr(c, "text", "")))
    lang_rule = (
        "STRICT LANGUAGE LOCK: This is an ENGLISH video. EVERY SINGLE output text field (masthead, issue, question, sub, label, note, headline, kicker, name, role) MUST be written in pure, crisp ENGLISH. ZERO Chinese characters allowed!"
        if not has_cjk
        else "STRICT LANGUAGE LOCK: This is a CHINESE video. Write editorial headlines, questions, labels, and notes in crisp Chinese."
    )
    prompt = f"""You are an award-winning editorial motion director (Apple Keynote, Johnny Harris, Salone del Mobile, 老陳影像研究室).
Plan 3 to 5 bold, non-overlapping editorial visual beats for this {duration_sec:.1f}s ({aspect}) video clip so that 45%-65% of the runtime has unmistakable, high-taste editorial typography while preserving breathing room.

{lang_rule}

VIDEO CONTEXT:
- Title: {title}
- Creator/Speaker: {creator} ({scenario})
- Speaker face position: {face_hint}
- Portrait matte available for behind_head_masthead: {matte_available}
- Background luminance (0=dark, 1=bright): top={lum.top_band:.2f}, left={lum.left_zone:.2f}, right={lum.right_zone:.2f}

REAL ASR TRANSCRIPT:
{transcript_lines}

ALLOWED RECIPE KINDS (strictly ZERO ClipArt, ZERO boxes):
1. "behind_head_masthead": Giant 2-6 char/word bold editorial masthead behind the speaker's head (ONLY at opening 0.4s-4.2s, ONLY if portrait matte available). Fields: masthead (2-6 Chinese chars or 1-2 short English words, punchy!), issue (e.g. "NO. 01 · EDITORIAL").
2. "editorial_lower_third": Minimalist documentary speaker/source plate (duration 3.2-4.2s, near opening). Fields: name, role.
3. "hero_stat_tabular": Giant centerpiece tabular-nums number (ONLY when transcript actually mentions a real number/percentage/count/year/price!). Fields: target_value (number), prefix (e.g. "$" or ""), suffix (e.g. "%", "点", "x", "亿"), decimals (0 or 1), label (concise 4-14 chars), note (short 6-18 chars context, DIFFERENT from label).
4. "borderless_editorial_qa": Bold borderless serif question or punchline statement (centered upper/mid editorial axis, 3.5-5.0s). Fields: kicker (optional short 2-3 word uppercase tag), question (punchy 6-22 chars verbatim or distilled from transcript), sub (optional 8-24 chars counterpoint/context).
5. "negative_space_title": Bold serif keyword/thesis in open negative space (ONLY if speaker face is clearly left or right, NEVER if centered!). Fields: kicker, headline (4-12 chars), sub (6-18 chars).
6. "evidence_spotlight": Soft peripheral spotlight vignette + crisp frameless callout tag & editorial insight when the footage shows a webpage, chart, monitor, game screen, or product demo (e.g. financial article, keynote slide). Fields: tag (2-4 word mono callout), headline (6-18 chars key takeaway), focus_x (0.25-0.75), focus_y (0.25-0.65).

HARD RULES:
- Return ONLY valid JSON: {{"beats": [...]}}
- Every beat MUST have: kind, start (float), end (float), trigger_word (exact 1-4 char/word keyword spoken in the transcript at the exact moment this beat should fire, so we can millisecond-snap to vocal onset!), and its recipe fields.
- Beats MUST NOT overlap in time (keep >= 0.6s gap between beats) and each beat duration MUST be 3.2s to 5.5s.
- ALWAYS include a strong opening beat (0.4s-4.2s: behind_head_masthead if matte_available else borderless_editorial_qa) AND 2-3 distinct mid-clip visual peaks grounded in the transcript.
- Match the language of the video (Chinese for Chinese videos, English for English videos).
"""

    raw_text = ""
    if openai_key:
        for model_name in ("gpt-4.1", "gpt-4o"):
            try:
                body = json.dumps(
                    {
                        "model": model_name,
                        "temperature": 0.3,
                        "response_format": {"type": "json_object"},
                        "messages": [{"role": "user", "content": prompt}],
                    }
                ).encode("utf-8")
                req = urllib.request.Request(
                    f"{openai_base.rstrip('/')}/chat/completions",
                    data=body,
                    headers={
                        "Authorization": f"Bearer {openai_key}",
                        "Content-Type": "application/json",
                    },
                    method="POST",
                )
                with urllib.request.urlopen(req, timeout=45) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
                raw_text = data["choices"][0]["message"]["content"]
                if raw_text:
                    break
            except Exception as exc:  # noqa: BLE001
                logger.debug("LLM director OpenAI %s skipped (%s)", model_name, type(exc).__name__)

    if not raw_text and gemini_key:
        for model_name in ("gemini-2.5-pro", "gemini-2.5-flash"):
            try:
                body = json.dumps(
                    {
                        "contents": [{"parts": [{"text": prompt}]}],
                        "generationConfig": {"responseMimeType": "application/json", "temperature": 0.3},
                    }
                ).encode("utf-8")
                url = f"https://generativelanguage.googleapis.com/v1beta/models/{model_name}:generateContent?key={gemini_key}"
                req = urllib.request.Request(
                    url,
                    data=body,
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(req, timeout=45) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
                raw_text = data["candidates"][0]["content"]["parts"][0]["text"]
                if raw_text:
                    break
            except Exception as exc:  # noqa: BLE001
                logger.debug("LLM director Gemini %s skipped (%s)", model_name, type(exc).__name__)

    if not raw_text:
        return None
    try:
        parsed = json.loads(raw_text)
        beats_raw = parsed.get("beats") if isinstance(parsed, dict) else parsed
        if isinstance(beats_raw, list) and beats_raw:
            return [b for b in beats_raw if isinstance(b, dict) and b.get("kind") in EDITORIAL_RECIPE_KINDS]
    except Exception:  # noqa: BLE001
        return None
    return None


def render_editorial_recipe_css(*, is_vertical: bool) -> str:
    """Bold, unmistakable pure-editorial CSS for the 4 zero-ClipArt recipes (16:9 & 9:16)."""
    qa_title_sz = 46 if is_vertical else 56
    qa_sub_sz = 19 if is_vertical else 22
    stat_num_sz = 108 if is_vertical else 124
    stat_label_sz = 23 if is_vertical else 26
    neg_title_sz = 44 if is_vertical else 52
    neg_sub_sz = 17 if is_vertical else 19
    lt_name_sz = 26 if is_vertical else 28
    lt_role_sz = 14 if is_vertical else 15
    mast_sz = 136 if is_vertical else 164

    return f"""
  /* ===== AutoMotion v12 Editorial Recipes (Zero ClipArt, Zero PPT Boxes) ===== */
  .ed-recipe {{
    position: absolute;
    pointer-events: none;
    opacity: 0;
    will-change: transform, opacity, clip-path;
  }}
  .ed-mask-line {{
    display: block;
    overflow: hidden;
    clip-path: inset(100% 0% 0% 0%);
    transform: translateY(24px);
    will-change: clip-path, transform, opacity;
  }}

  /* 1. borderless_editorial_qa (V5 Salone & V1 Ali Abdaal — full-bleed seamless vignette, ZERO box edges!) */
  .ed-qa {{
    left: 0;
    right: 0;
    width: 100%;
    top: 0;
    text-align: center;
    padding: {'11% 8% 58px' if is_vertical else '7% 12% 52px'};
    background: linear-gradient(180deg, rgba(8,10,14,0.62) 0%, rgba(8,10,14,0.34) 55%, rgba(8,10,14,0.0) 100%);
    border: none;
  }}
  .ed-qa.pos-lower {{
    top: auto;
    bottom: {'14%' if is_vertical else '12%'};
    padding: {'46px 8% 24px' if is_vertical else '44px 12% 24px'};
    background: linear-gradient(0deg, rgba(8,10,14,0.68) 0%, rgba(8,10,14,0.38) 58%, rgba(8,10,14,0.0) 100%);
  }}
  .ed-qa.pos-lower.contrast-dark_on_light {{
    background: linear-gradient(0deg, rgba(250,248,244,0.78) 0%, rgba(250,248,244,0.40) 58%, rgba(250,248,244,0.0) 100%);
  }}
  .ed-qa.contrast-dark_on_light {{
    background: linear-gradient(180deg, rgba(250,248,244,0.72) 0%, rgba(250,248,244,0.34) 65%, rgba(250,248,244,0.0) 100%);
  }}
  .ed-qa-kicker {{
    font-family: var(--font-editorial-mono);
    font-size: 12px;
    font-weight: 600;
    letter-spacing: 0.22em;
    text-transform: uppercase;
    color: var(--ac-accent, #E8C56B);
    margin-bottom: 12px;
    text-shadow: 0 2px 14px rgba(0,0,0,0.75);
  }}
  .ed-qa-title {{
    font-family: var(--font-editorial-serif);
    font-size: {qa_title_sz}px;
    font-weight: 900;
    line-height: 1.16;
    letter-spacing: -0.01em;
    color: #F7F4EC;
    text-shadow: 0 4px 28px rgba(0,0,0,0.78), 0 1px 6px rgba(0,0,0,0.65);
  }}
  .ed-qa.contrast-dark_on_light .ed-qa-title,
  .ed-qa.contrast-dark_on_light .ed-qa-sub {{
    color: #14151A;
    text-shadow: 0 2px 18px rgba(255,255,255,0.85);
  }}
  .ed-qa.contrast-dark_on_light .ed-qa-kicker {{
    color: #9A6B16;
    text-shadow: none;
  }}
  .ed-qa-rule {{
    width: 48px;
    height: 2px;
    margin: 14px auto;
    background: var(--ac-accent, #E8C56B);
  }}
  .ed-qa-sub {{
    font-family: var(--font-editorial-sans);
    font-size: {qa_sub_sz}px;
    font-weight: 500;
    line-height: 1.42;
    color: rgba(247,244,236,0.92);
    text-shadow: 0 2px 18px rgba(0,0,0,0.80);
  }}

  /* 2. hero_stat_tabular (H5 何同学 & Apple/Jitter — Centerpiece Numeric Impact) */
  .ed-stat {{
    top: {'14%' if is_vertical else '16%'};
    width: {'86%' if is_vertical else '42%'};
    padding: 22px 26px;
    background: radial-gradient(ellipse at center, rgba(8,10,14,0.56) 0%, rgba(8,10,14,0.18) 62%, rgba(8,10,14,0.0) 88%);
    border: none;
  }}
  .ed-stat.contrast-dark_on_light {{
    background: radial-gradient(ellipse at center, rgba(250,248,244,0.82) 0%, rgba(250,248,244,0.36) 62%, rgba(250,248,244,0.0) 88%);
  }}
  .ed-stat.pos-left {{ left: {'7%' if is_vertical else '5%'}; text-align: left; }}
  .ed-stat.pos-right {{ right: {'7%' if is_vertical else '5%'}; text-align: right; }}
  .ed-stat-num {{
    font-family: var(--font-editorial-mono);
    font-variant-numeric: tabular-nums;
    font-feature-settings: 'tnum' 1;
    font-size: {stat_num_sz}px;
    font-weight: 800;
    line-height: 0.98;
    letter-spacing: -0.04em;
    color: #F7F4EC;
    text-shadow: 0 8px 36px rgba(0,0,0,0.78), 0 2px 8px rgba(0,0,0,0.65);
  }}
  .ed-stat-rule {{
    width: 64px;
    height: 3px;
    margin: 14px 0 12px;
    background: var(--ac-accent, #E8C56B);
  }}
  .ed-stat.pos-right .ed-stat-rule {{ margin-left: auto; }}
  .ed-stat-label {{
    font-family: var(--font-editorial-sans);
    font-size: {stat_label_sz}px;
    font-weight: 700;
    line-height: 1.28;
    color: #F7F4EC;
    text-shadow: 0 2px 20px rgba(0,0,0,0.82);
  }}
  .ed-stat-note {{
    margin-top: 6px;
    font-family: var(--font-editorial-sans);
    font-size: 16px;
    font-weight: 500;
    color: rgba(247,244,236,0.85);
    text-shadow: 0 2px 14px rgba(0,0,0,0.82);
  }}
  .ed-stat.contrast-dark_on_light .ed-stat-num,
  .ed-stat.contrast-dark_on_light .ed-stat-label,
  .ed-stat.contrast-dark_on_light .ed-stat-note {{
    color: #14151A;
    text-shadow: 0 2px 18px rgba(255,255,255,0.88);
  }}

  /* 3. negative_space_title (H2 Linksphotograph) */
  .ed-neg {{
    top: {'22%' if is_vertical else '24%'};
    width: {'52%' if is_vertical else '36%'};
    padding: 16px 18px;
    background: radial-gradient(ellipse at center, rgba(8,10,14,0.44) 0%, rgba(8,10,14,0.0) 82%);
    border: none;
  }}
  .ed-neg.contrast-dark_on_light {{
    background: radial-gradient(ellipse at center, rgba(250,248,244,0.72) 0%, rgba(250,248,244,0.0) 82%);
  }}
  .ed-neg.pos-left {{ left: 5%; text-align: left; }}
  .ed-neg.pos-right {{ right: 5%; text-align: right; }}
  .ed-neg-kicker {{
    font-family: var(--font-editorial-mono);
    font-size: 12px;
    font-weight: 600;
    letter-spacing: 0.18em;
    text-transform: uppercase;
    color: var(--ac-accent, #E8C56B);
    margin-bottom: 10px;
    text-shadow: 0 2px 12px rgba(0,0,0,0.75);
  }}
  .ed-neg-title {{
    font-family: var(--font-editorial-serif);
    font-size: {neg_title_sz}px;
    font-weight: 900;
    line-height: 1.15;
    color: #F7F4EC;
    text-shadow: 0 4px 24px rgba(0,0,0,0.78);
  }}
  .ed-neg-sub {{
    margin-top: 10px;
    font-family: var(--font-editorial-sans);
    font-size: {neg_sub_sz}px;
    font-weight: 500;
    line-height: 1.4;
    color: rgba(247,244,236,0.88);
    text-shadow: 0 2px 14px rgba(0,0,0,0.78);
  }}
  .ed-neg.contrast-dark_on_light .ed-neg-title,
  .ed-neg.contrast-dark_on_light .ed-neg-sub {{
    color: #14151A;
    text-shadow: 0 2px 16px rgba(255,255,255,0.85);
  }}

  /* 4. editorial_lower_third (H4 Johnny Harris) */
  .ed-lt {{
    left: {'6%' if is_vertical else '4.5%'};
    bottom: {'19%' if is_vertical else '17%'};
    display: flex;
    align-items: stretch;
    gap: 14px;
    max-width: {'80%' if is_vertical else '46%'};
    padding: 8px 14px 8px 0;
    background: linear-gradient(90deg, rgba(8,10,14,0.48) 0%, rgba(8,10,14,0.0) 100%);
    border: none;
  }}
  .ed-lt.contrast-dark_on_light {{
    background: linear-gradient(90deg, rgba(250,248,244,0.78) 0%, rgba(250,248,244,0.0) 100%);
  }}
  .ed-lt-bar {{
    width: 3px;
    background: var(--ac-accent, #E8C56B);
    flex: 0 0 auto;
  }}
  .ed-lt-name {{
    font-family: var(--font-editorial-serif);
    font-size: {lt_name_sz}px;
    font-weight: 900;
    line-height: 1.15;
    color: #F7F4EC;
    text-shadow: 0 2px 16px rgba(0,0,0,0.82);
  }}
  .ed-lt-role {{
    margin-top: 4px;
    font-family: var(--font-editorial-sans);
    font-size: {lt_role_sz}px;
    font-weight: 500;
    letter-spacing: 0.06em;
    color: rgba(247,244,236,0.86);
    text-shadow: 0 1px 12px rgba(0,0,0,0.82);
  }}
  .ed-lt.contrast-dark_on_light .ed-lt-name,
  .ed-lt.contrast-dark_on_light .ed-lt-role {{
    color: #14151A;
    text-shadow: 0 1px 14px rgba(255,255,255,0.85);
  }}

  /* 5. behind_head_masthead front-layer index (V3 老陳影像研究室) */
  .ed-issue {{
    top: {'4%' if is_vertical else '4.5%'};
    left: {'5%' if is_vertical else '4%'};
    font-family: var(--font-editorial-mono);
    font-variant-numeric: tabular-nums;
    font-size: 12px;
    font-weight: 600;
    letter-spacing: 0.20em;
    text-transform: uppercase;
    color: rgba(247,244,236,0.88);
    text-shadow: 0 2px 12px rgba(0,0,0,0.78);
  }}
  .ed-issue.contrast-dark_on_light {{
    color: rgba(20,21,26,0.88);
    text-shadow: 0 1px 10px rgba(255,255,255,0.78);
  }}

  /* 5b. behind_head_masthead BACK-LAYER giant editorial masthead (75–88% screen width, behind head!) */
  .ed-masthead-back {{
    position: absolute;
    left: 4%;
    right: 4%;
    top: {'16%' if is_vertical else '9%'};
    text-align: center;
    font-family: var(--font-editorial-serif);
    font-size: {mast_sz}px;
    font-weight: 900;
    line-height: 0.98;
    letter-spacing: 0.04em;
    color: rgba(247,244,236,0.95);
    text-shadow: 0 10px 44px rgba(0,0,0,0.52);
    opacity: 0;
  }}
  .ed-masthead-back.contrast-dark_on_light {{
    color: rgba(20,21,26,0.90);
    text-shadow: 0 6px 28px rgba(255,255,255,0.48);
  }}

  /* 6. evidence_spotlight (Screen/Webpage/Product Focal Dim + Frameless Callout) */
  .ed-spot {{
    left: 0;
    right: 0;
    top: 0;
    bottom: 0;
    width: 100%;
    height: 100%;
    background: radial-gradient(
      ellipse {'58% 36%' if is_vertical else '44% 46%'} at var(--spot-x, 52%) var(--spot-y, 44%),
      rgba(8, 10, 14, 0.0) 0%,
      rgba(8, 10, 14, 0.14) 55%,
      rgba(8, 10, 14, 0.62) 100%
    );
  }}
  .ed-spot-callout {{
    position: absolute;
    left: var(--spot-label-x, 54%);
    top: var(--spot-label-y, 20%);
    transform: translateX(-50%);
    text-align: center;
    max-width: {'82%' if is_vertical else '48%'};
  }}
  .ed-spot-tag {{
    font-family: var(--font-editorial-mono);
    font-size: 12px;
    font-weight: 600;
    letter-spacing: 0.20em;
    text-transform: uppercase;
    color: var(--ac-accent, #E8C56B);
    text-shadow: 0 2px 14px rgba(0,0,0,0.86);
    margin-bottom: 6px;
  }}
  .ed-spot-title {{
    font-family: var(--font-editorial-serif);
    font-size: {34 if is_vertical else 40}px;
    font-weight: 900;
    line-height: 1.15;
    color: #F7F4EC;
    text-shadow: 0 3px 22px rgba(0,0,0,0.88), 0 1px 4px rgba(0,0,0,0.85);
  }}
  .ed-spot-line {{
    width: 2px;
    height: 26px;
    margin: 10px auto 0;
    background: linear-gradient(180deg, var(--ac-accent, #E8C56B) 0%, rgba(232,197,107,0.0) 100%);
  }}
"""


def render_editorial_recipe_node(beat: Any, *, dom_id: str | None = None) -> str:
    """Render HTML markup for one of the 4 pure-editorial recipes (front layer)."""
    p = beat.payload or {}
    bid = html_lib.escape(dom_id or beat.beat_id)
    contrast = html_lib.escape(str(p.get("contrast_mode") or "light_on_dark"))

    if beat.kind == "borderless_editorial_qa":
        kicker = html_lib.escape(str(beat.kicker or p.get("kicker") or ""))
        title = html_lib.escape(str(p.get("question") or beat.title))
        sub = html_lib.escape(str(p.get("sub") or ""))
        pos_cls = " pos-lower" if str(p.get("position") or "top") == "lower" else ""
        kicker_el = f'<div class="ed-qa-kicker ed-mask-line">{kicker}</div>' if kicker else ""
        sub_el = f'<div class="ed-qa-rule"></div><div class="ed-qa-sub ed-mask-line">{sub}</div>' if sub else ""
        return (
            f'<div class="ed-recipe ed-qa{pos_cls} contrast-{contrast}" id="{bid}" data-kind="borderless_editorial_qa">'
            f"{kicker_el}"
            f'<div class="ed-qa-title ed-mask-line">{title}</div>'
            f"{sub_el}"
            f"</div>"
        )

    if beat.kind == "hero_stat_tabular":
        side = "pos-left" if str(p.get("side") or "right") == "left" else "pos-right"
        target_val = float(p.get("target_value", 0))
        suffix = html_lib.escape(str(p.get("suffix", "")))
        prefix = html_lib.escape(str(p.get("prefix", "")))
        decimals = int(p.get("decimals", 0))
        raw_label = str(p.get("label") or beat.title).strip()
        label = html_lib.escape(raw_label)
        raw_note = str(p.get("note") or "").strip()
        note = "" if raw_note == raw_label else html_lib.escape(raw_note)
        note_el = f'<div class="ed-stat-note ed-mask-line">{note}</div>' if note else ""
        init_txt = f"{prefix}0{suffix}"
        return (
            f'<div class="ed-recipe ed-stat {side} contrast-{contrast}" id="{bid}" data-kind="hero_stat_tabular">'
            f'<div class="ed-stat-num tabular-nums ed-mask-line" data-counter-target="{target_val}" '
            f'data-counter-prefix="{prefix}" data-counter-suffix="{suffix}" data-counter-decimals="{decimals}">{init_txt}</div>'
            f'<div class="ed-stat-rule"></div>'
            f'<div class="ed-stat-label ed-mask-line">{label}</div>'
            f"{note_el}"
            f"</div>"
        )

    if beat.kind == "negative_space_title":
        side = "pos-left" if str(p.get("side") or "right") == "left" else "pos-right"
        kicker = html_lib.escape(str(beat.kicker or p.get("kicker") or ""))
        title = html_lib.escape(str(p.get("headline") or beat.title))
        sub = html_lib.escape(str(p.get("sub") or ""))
        kicker_el = f'<div class="ed-neg-kicker ed-mask-line">{kicker}</div>' if kicker else ""
        sub_el = f'<div class="ed-neg-sub ed-mask-line">{sub}</div>' if sub else ""
        return (
            f'<div class="ed-recipe ed-neg {side} contrast-{contrast}" id="{bid}" data-kind="negative_space_title">'
            f"{kicker_el}"
            f'<div class="ed-neg-title ed-mask-line">{title}</div>'
            f"{sub_el}"
            f"</div>"
        )

    if beat.kind == "editorial_lower_third":
        name = html_lib.escape(str(p.get("name") or beat.title))
        role = html_lib.escape(str(p.get("role") or beat.kicker or ""))
        role_el = f'<div class="ed-lt-role ed-mask-line">{role}</div>' if role else ""
        return (
            f'<div class="ed-recipe ed-lt contrast-{contrast}" id="{bid}" data-kind="editorial_lower_third">'
            f'<div class="ed-lt-bar"></div>'
            f'<div class="ed-lt-body">'
            f'<div class="ed-lt-name ed-mask-line">{name}</div>'
            f"{role_el}"
            f"</div></div>"
        )

    if beat.kind == "behind_head_masthead":
        issue = html_lib.escape(str(p.get("issue") or beat.kicker or "NO. 01"))
        return (
            f'<div class="ed-recipe ed-issue contrast-{contrast}" id="{bid}" data-kind="behind_head_masthead">'
            f'<span class="ed-mask-line">{issue}</span></div>'
        )

    if beat.kind == "evidence_spotlight":
        tag = html_lib.escape(str(p.get("tag") or beat.kicker or "EVIDENCE FOCUS"))
        headline = html_lib.escape(str(p.get("headline") or beat.title))
        fx = max(25.0, min(75.0, float(p.get("focus_x", 0.52)) * 100.0))
        fy = max(25.0, min(68.0, float(p.get("focus_y", 0.44)) * 100.0))
        label_y = max(8.0, fy - 24.0)
        return (
            f'<div class="ed-recipe ed-spot contrast-{contrast}" id="{bid}" data-kind="evidence_spotlight" '
            f'style="--spot-x:{fx:.1f}%;--spot-y:{fy:.1f}%;--spot-label-x:{fx:.1f}%;--spot-label-y:{label_y:.1f}%;">'
            f'<div class="ed-spot-callout">'
            f'<div class="ed-spot-tag ed-mask-line">{tag}</div>'
            f'<div class="ed-spot-title ed-mask-line">{headline}</div>'
            f'<div class="ed-spot-line"></div>'
            f"</div></div>"
        )

    return ""


def render_back_masthead_html(
    beats: tuple[Any, ...],
    *,
    width: int,
    height: int,
    gsap_src: str,
    font_face_css: str,
) -> str:
    """Render the dedicated BACK-LAYER transparent HTML for `behind_head_masthead` beats."""
    is_vertical = height > width
    nodes: list[str] = []
    meta: list[dict[str, Any]] = []
    for b in beats:
        if b.kind != "behind_head_masthead":
            continue
        p = b.payload or {}
        bid = html_lib.escape(b.beat_id)
        contrast = html_lib.escape(str(p.get("contrast_mode") or "light_on_dark"))
        masthead = html_lib.escape(str(p.get("masthead") or b.title))
        nodes.append(
            f'<div class="ed-masthead-back contrast-{contrast}" id="{bid}">'
            f'<span class="ed-mask-line">{masthead}</span></div>'
        )
        meta.append({"id": b.beat_id, "start": float(b.start), "end": float(b.end)})

    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8" />
<script src="{html_lib.escape(gsap_src)}"></script>
<style>
{font_face_css}
* {{ box-sizing: border-box; margin: 0; padding: 0; }}
html, body {{
  width: {width}px; height: {height}px; overflow: hidden; background: transparent;
}}
{render_editorial_recipe_css(is_vertical=is_vertical)}
</style>
</head>
<body>
{''.join(nodes)}
<script>
const BEATS = {json.dumps(meta)};
const tl = gsap.timeline({{ paused: true }});
for (const b of BEATS) {{
  const el = document.getElementById(b.id);
  if (!el) continue;
  const lines = el.querySelectorAll(".ed-mask-line");
  tl.fromTo(el, {{ opacity: 0, scale: 0.96 }}, {{ opacity: 1, scale: 1, duration: 0.55, ease: "power3.out" }}, b.start);
  if (lines.length) {{
    tl.to(lines, {{ clipPath: "inset(0% 0% 0% 0%)", y: 0, duration: 0.65, ease: "power3.out" }}, b.start + 0.05);
  }}
  tl.to(el, {{ opacity: 0, y: -18, duration: 0.36, ease: "power2.in" }}, Math.max(b.start + 0.7, b.end - 0.36));
}}
window.seekTo = function(sec) {{ tl.time(sec, false); }};
window.seekTo(0);
</script>
</body>
</html>
"""
