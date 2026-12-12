"""AutoMotion v12 Pure-Editorial High-Taste Recipes (Zero ClipArt, Zero PPT Cards).

Implements the 4 Visual-Radar-grounded editorial recipes + luminance/contrast
and Silence > Slop gating:
1. `behind_head_masthead` (V3 老陳影像研究室): 3-layer depth masthead behind
   portrait matte + tiny JetBrains Mono issue/chapter index; degrades to
   `clean_breathe` when matte confidence or top-band contrast fails.
2. `borderless_editorial_qa` (V5 Salone & V1 Ali Abdaal): 100% borderless
   Instrument Serif + Noto Serif SC headline/question + Inter/Noto Sans SC
   subline with dynamic bright-background gradient vignette (zero solid boxes).
3. `hero_stat_tabular` (H5 何同学 & Apple/Jitter): borderless JetBrains Mono
   `tabular-nums` hero metric counter + 1 concise label (zero SVG clipart).
4. `negative_space_title` + `editorial_lower_third` (H2 Linksphotograph &
   H4 Johnny Harris): face-bbox-gated negative-space typography (actively
   declines when speaker is centered -> `clean_breathe`) + minimalist
   editorial identity plate.

Strict portable-Python contract: pure stdlib + ffmpeg CLI only (zero top-level
cv2/numpy/PIL/playwright imports).
"""
from __future__ import annotations

from dataclasses import dataclass
import html as html_lib
import logging
from pathlib import Path
import subprocess
from typing import Any, Literal

from backend.utils.ffmpeg_utils import get_ffmpeg_path

logger = logging.getLogger(__name__)

EDITORIAL_RECIPE_KINDS: tuple[str, ...] = (
    "behind_head_masthead",
    "borderless_editorial_qa",
    "hero_stat_tabular",
    "negative_space_title",
    "editorial_lower_third",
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
    sample_times: tuple[float, ...] = (1.5, 4.5, 8.0),
) -> RegionLuminance:
    """Sample lightweight 32x18 RGB frames via ffmpeg to estimate zone luminance.

    Returns safe dark-background defaults if ffmpeg fails so callers never crash.
    """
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
                # ITU-R BT.709 relative luminance normalized to [0, 1]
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


def resolve_contrast_mode(luminance: float, *, allow_dark_ink: bool = True) -> ContrastMode:
    """Choose adaptive typography contrast mode from measured zone luminance."""
    lum = max(0.0, min(1.0, float(luminance)))
    if lum < 0.50:
        return "light_on_dark"
    if allow_dark_ink and lum >= 0.74:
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


def render_editorial_recipe_css(*, is_vertical: bool) -> str:
    """Pure editorial CSS for the 4 zero-ClipArt recipes (16:9 & 9:16 adaptive)."""
    qa_title_sz = 36 if is_vertical else 44
    qa_sub_sz = 16 if is_vertical else 18
    stat_num_sz = 64 if is_vertical else 76
    stat_label_sz = 17 if is_vertical else 19
    neg_title_sz = 34 if is_vertical else 42
    neg_sub_sz = 14 if is_vertical else 16
    lt_name_sz = 22 if is_vertical else 24
    lt_role_sz = 12 if is_vertical else 13
    mast_sz = 92 if is_vertical else 118

    return f"""
  /* ===== AutoMotion v12 Editorial Recipes (Zero ClipArt, Zero PPT Boxes) ===== */
  .ed-recipe {{
    position: absolute;
    pointer-events: none;
    opacity: 0;
    will-change: transform, opacity;
  }}

  /* 1. borderless_editorial_qa (V5 Salone & V1 Ali Abdaal) */
  .ed-qa {{
    left: {'7%' if is_vertical else '12%'};
    right: {'7%' if is_vertical else '12%'};
    top: {'8%' if is_vertical else '6%'};
    text-align: center;
    padding: 18px 20px 26px;
    background: transparent;
    border: none;
  }}
  .ed-qa.contrast-light_with_scrim {{
    background: linear-gradient(180deg, rgba(10,11,14,0.52) 0%, rgba(10,11,14,0.22) 68%, rgba(10,11,14,0.0) 100%);
    border-radius: 0;
  }}
  .ed-qa-kicker {{
    font-family: var(--font-editorial-mono);
    font-size: 11px;
    font-weight: 500;
    letter-spacing: 0.18em;
    text-transform: uppercase;
    margin-bottom: 10px;
    opacity: 0.78;
  }}
  .ed-qa-title {{
    font-family: var(--font-editorial-serif);
    font-size: {qa_title_sz}px;
    font-weight: 400;
    line-height: 1.18;
    letter-spacing: -0.01em;
    color: #F6F2E9;
    text-shadow: 0 2px 22px rgba(0,0,0,0.68), 0 1px 4px rgba(0,0,0,0.55);
  }}
  .ed-qa.contrast-dark_on_light .ed-qa-title,
  .ed-qa.contrast-dark_on_light .ed-qa-kicker,
  .ed-qa.contrast-dark_on_light .ed-qa-sub {{
    color: #141418;
    text-shadow: 0 1px 16px rgba(255,255,255,0.72);
  }}
  .ed-qa-rule {{
    width: 32px;
    height: 1.5px;
    margin: 12px auto;
    background: rgba(246,242,233,0.65);
  }}
  .ed-qa.contrast-dark_on_light .ed-qa-rule {{ background: rgba(20,20,24,0.55); }}
  .ed-qa-sub {{
    font-family: var(--font-editorial-sans);
    font-size: {qa_sub_sz}px;
    font-weight: 400;
    line-height: 1.4;
    color: rgba(246,242,233,0.88);
    text-shadow: 0 1px 14px rgba(0,0,0,0.72);
  }}

  /* 2. hero_stat_tabular (H5 何同学 & Apple/Jitter — Zero SVG Clipart) */
  .ed-stat {{
    top: {'12%' if is_vertical else '16%'};
    width: {'82%' if is_vertical else '34%'};
    padding: 12px 16px;
    background: transparent;
    border: none;
  }}
  .ed-stat.pos-left {{ left: {'9%' if is_vertical else '5%'}; text-align: left; }}
  .ed-stat.pos-right {{ right: {'9%' if is_vertical else '5%'}; text-align: right; }}
  .ed-stat.contrast-light_with_scrim {{
    background: radial-gradient(ellipse at center, rgba(10,11,14,0.44) 0%, rgba(10,11,14,0.0) 74%);
  }}
  .ed-stat-num {{
    font-family: var(--font-editorial-mono);
    font-variant-numeric: tabular-nums;
    font-feature-settings: 'tnum' 1;
    font-size: {stat_num_sz}px;
    font-weight: 700;
    line-height: 1.02;
    letter-spacing: -0.04em;
    color: #F6F2E9;
    text-shadow: 0 4px 28px rgba(0,0,0,0.72), 0 1px 4px rgba(0,0,0,0.55);
  }}
  .ed-stat-rule {{
    width: 44px;
    height: 2px;
    margin: 10px 0 10px;
    background: var(--ac-accent, #E8C56B);
  }}
  .ed-stat.pos-right .ed-stat-rule {{ margin-left: auto; }}
  .ed-stat-label {{
    font-family: var(--font-editorial-sans);
    font-size: {stat_label_sz}px;
    font-weight: 600;
    line-height: 1.32;
    color: #F6F2E9;
    text-shadow: 0 2px 16px rgba(0,0,0,0.75);
  }}
  .ed-stat-note {{
    margin-top: 4px;
    font-family: var(--font-editorial-sans);
    font-size: 13px;
    font-weight: 400;
    color: rgba(246,242,233,0.78);
    text-shadow: 0 1px 12px rgba(0,0,0,0.75);
  }}
  .ed-stat.contrast-dark_on_light .ed-stat-num,
  .ed-stat.contrast-dark_on_light .ed-stat-label,
  .ed-stat.contrast-dark_on_light .ed-stat-note {{
    color: #141418;
    text-shadow: 0 1px 16px rgba(255,255,255,0.75);
  }}

  /* 3. negative_space_title (H2 Linksphotograph) */
  .ed-neg {{
    top: {'24%' if is_vertical else '26%'};
    width: {'44%' if is_vertical else '32%'};
    background: transparent;
    border: none;
  }}
  .ed-neg.pos-left {{ left: 5.5%; text-align: left; }}
  .ed-neg.pos-right {{ right: 5.5%; text-align: right; }}
  .ed-neg-kicker {{
    font-family: var(--font-editorial-mono);
    font-size: 11px;
    letter-spacing: 0.16em;
    text-transform: uppercase;
    color: rgba(246,242,233,0.74);
    margin-bottom: 8px;
    text-shadow: 0 1px 10px rgba(0,0,0,0.68);
  }}
  .ed-neg-title {{
    font-family: var(--font-editorial-serif);
    font-size: {neg_title_sz}px;
    font-weight: 400;
    line-height: 1.16;
    color: #F6F2E9;
    text-shadow: 0 2px 20px rgba(0,0,0,0.72);
  }}
  .ed-neg-sub {{
    margin-top: 8px;
    font-family: var(--font-editorial-sans);
    font-size: {neg_sub_sz}px;
    font-weight: 400;
    line-height: 1.4;
    color: rgba(246,242,233,0.82);
    text-shadow: 0 1px 12px rgba(0,0,0,0.72);
  }}
  .ed-neg.contrast-dark_on_light .ed-neg-kicker,
  .ed-neg.contrast-dark_on_light .ed-neg-title,
  .ed-neg.contrast-dark_on_light .ed-neg-sub {{
    color: #141418;
    text-shadow: 0 1px 14px rgba(255,255,255,0.72);
  }}

  /* 4. editorial_lower_third (H4 Johnny Harris) */
  .ed-lt {{
    left: {'6%' if is_vertical else '4.5%'};
    bottom: {'18%' if is_vertical else '16%'};
    display: flex;
    align-items: stretch;
    gap: 12px;
    max-width: {'78%' if is_vertical else '42%'};
    background: transparent;
    border: none;
  }}
  .ed-lt-bar {{
    width: 2px;
    background: var(--ac-accent, #E8C56B);
    flex: 0 0 auto;
  }}
  .ed-lt-name {{
    font-family: var(--font-editorial-serif);
    font-size: {lt_name_sz}px;
    font-weight: 400;
    line-height: 1.15;
    color: #F6F2E9;
    text-shadow: 0 2px 14px rgba(0,0,0,0.78);
  }}
  .ed-lt-role {{
    margin-top: 3px;
    font-family: var(--font-editorial-sans);
    font-size: {lt_role_sz}px;
    font-weight: 500;
    letter-spacing: 0.06em;
    color: rgba(246,242,233,0.80);
    text-shadow: 0 1px 10px rgba(0,0,0,0.78);
  }}

  .ed-lt.contrast-dark_on_light .ed-lt-name,
  .ed-lt.contrast-dark_on_light .ed-lt-role {{
    color: #141418;
    text-shadow: 0 1px 14px rgba(255,255,255,0.78);
  }}

  /* 5. behind_head_masthead front-layer index (V3 老陳影像研究室) */
  .ed-issue {{
    top: {'4%' if is_vertical else '4.5%'};
    left: {'5%' if is_vertical else '4%'};
    font-family: var(--font-editorial-mono);
    font-variant-numeric: tabular-nums;
    font-size: 11px;
    font-weight: 500;
    letter-spacing: 0.18em;
    text-transform: uppercase;
    color: rgba(246,242,233,0.82);
    text-shadow: 0 1px 10px rgba(0,0,0,0.72);
  }}
  .ed-issue.contrast-dark_on_light {{
    color: rgba(20,20,24,0.82);
    text-shadow: 0 1px 10px rgba(255,255,255,0.72);
  }}

  /* 5b. behind_head_masthead BACK-LAYER huge editorial display title */
  .ed-masthead-back {{
    position: absolute;
    left: 4%;
    right: 4%;
    top: {'7%' if is_vertical else '5%'};
    text-align: center;
    font-family: var(--font-editorial-serif);
    font-size: {mast_sz}px;
    font-weight: 900;
    line-height: 1.02;
    letter-spacing: 0.04em;
    color: rgba(246,242,233,0.92);
    text-shadow: 0 6px 32px rgba(0,0,0,0.45);
    opacity: 0;
  }}
  .ed-masthead-back.contrast-dark_on_light {{
    color: rgba(20,20,24,0.88);
    text-shadow: 0 4px 24px rgba(255,255,255,0.42);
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
        return (
            f'<div class="ed-recipe ed-qa contrast-{contrast}" id="{bid}" data-kind="borderless_editorial_qa">'
            f'{f"<div class=ed-qa-kicker>{kicker}</div>" if kicker else ""}'
            f'<div class="ed-qa-title">{title}</div>'
            f'{f"<div class=ed-qa-rule></div><div class=ed-qa-sub>{sub}</div>" if sub else ""}'
            f"</div>"
        )

    if beat.kind == "hero_stat_tabular":
        side = "pos-left" if str(p.get("side") or "right") == "left" else "pos-right"
        target_val = float(p.get("target_value", 0))
        suffix = html_lib.escape(str(p.get("suffix", "")))
        prefix = html_lib.escape(str(p.get("prefix", "")))
        decimals = int(p.get("decimals", 0))
        label = html_lib.escape(str(p.get("label") or beat.title))
        raw_note = str(p.get("note") or "").strip()
        note = "" if raw_note == str(p.get("label") or beat.title).strip() else html_lib.escape(raw_note)
        init_txt = f"{prefix}0{suffix}"
        return (
            f'<div class="ed-recipe ed-stat {side} contrast-{contrast}" id="{bid}" data-kind="hero_stat_tabular">'
            f'<div class="ed-stat-num tabular-nums" data-counter-target="{target_val}" '
            f'data-counter-prefix="{prefix}" data-counter-suffix="{suffix}" data-counter-decimals="{decimals}">{init_txt}</div>'
            f'<div class="ed-stat-rule"></div>'
            f'<div class="ed-stat-label">{label}</div>'
            f'{f"<div class=ed-stat-note>{note}</div>" if note else ""}'
            f"</div>"
        )

    if beat.kind == "negative_space_title":
        side = "pos-left" if str(p.get("side") or "right") == "left" else "pos-right"
        kicker = html_lib.escape(str(beat.kicker or p.get("kicker") or ""))
        title = html_lib.escape(str(p.get("headline") or beat.title))
        sub = html_lib.escape(str(p.get("sub") or ""))
        return (
            f'<div class="ed-recipe ed-neg {side} contrast-{contrast}" id="{bid}" data-kind="negative_space_title">'
            f'{f"<div class=ed-neg-kicker>{kicker}</div>" if kicker else ""}'
            f'<div class="ed-neg-title">{title}</div>'
            f'{f"<div class=ed-neg-sub>{sub}</div>" if sub else ""}'
            f"</div>"
        )

    if beat.kind == "editorial_lower_third":
        name = html_lib.escape(str(p.get("name") or beat.title))
        role = html_lib.escape(str(p.get("role") or beat.kicker or ""))
        return (
            f'<div class="ed-recipe ed-lt contrast-{contrast}" id="{bid}" data-kind="editorial_lower_third">'
            f'<div class="ed-lt-bar"></div>'
            f'<div class="ed-lt-body">'
            f'<div class="ed-lt-name">{name}</div>'
            f'{f"<div class=ed-lt-role>{role}</div>" if role else ""}'
            f"</div></div>"
        )

    if beat.kind == "behind_head_masthead":
        issue = html_lib.escape(str(p.get("issue") or beat.kicker or "NO. 01"))
        return (
            f'<div class="ed-recipe ed-issue contrast-{contrast}" id="{bid}" data-kind="behind_head_masthead">'
            f"{issue}</div>"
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
            f'<div class="ed-masthead-back contrast-{contrast}" id="{bid}">{masthead}</div>'
        )
        meta.append({"id": b.beat_id, "start": float(b.start), "end": float(b.end)})

    import json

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
  tl.fromTo(el, {{ opacity: 0, y: 22 }}, {{ opacity: 1, y: 0, duration: 0.5, ease: "power3.out" }}, b.start);
  tl.to(el, {{ opacity: 0, y: -12, duration: 0.32, ease: "power2.in" }}, Math.max(b.start + 0.6, b.end - 0.32));
}}
window.seekTo = function(sec) {{ tl.time(sec, false); }};
window.seekTo(0);
</script>
</body>
</html>
"""
