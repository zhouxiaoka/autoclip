"""AutoMotion v11.1 HTML/CSS + GSAP Transparent Alpha Overlay & Taste Canvas Generator.

Strict portable-Python contract:
- Zero top-level imports of playwright, numpy, PIL, or cv2.
- Deterministic `window.seekTo(sec)` driven by a single paused GSAP 3.12 timeline.
- Per-shot face-side auto-flip (`left` / `right` / `corner_micro`) baked directly
  into `seekTo(t)` so overlays never obscure centered hosts or speakers.
- `render_html_to_alpha_mov` degrades gracefully (returns `None`) if Playwright or
  Chrome/Chromium is not installed.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import html as html_lib
import json
import logging
import math
from pathlib import Path
import shutil
import subprocess
from typing import Any, Literal

from backend.services.studio.automotion.v11.editorial_fonts import (
    build_editorial_font_face_css,
)
from backend.services.studio.automotion.v11.editorial_recipes import (
    EDITORIAL_RECIPE_KINDS,
    render_editorial_recipe_css,
    render_editorial_recipe_node,
)
from backend.services.studio.automotion.v11.editorial_styles import (
    EditorialMasterStyle,
    render_editorial_master_css,
)
from backend.services.studio.automotion.v11.style_kits import StyleKit
from backend.utils.ffmpeg_utils import get_ffmpeg_path

logger = logging.getLogger(__name__)

BeatKind = Literal[
    "kpi_counter",
    "ladder_steps",
    "svg_bar_curve",
    "svg_architecture",
    "svg_cycle_loop",
    "broll_badge",
    "kinetic_quote",
    "sankey_flow",
    "compounding_scale",
    "timeline_route",
    "era_comparison",
    "dual_line_crossover",
    "bespoke_broll",
    "behind_head_masthead",
    "borderless_editorial_qa",
    "hero_stat_tabular",
    "negative_space_title",
    "editorial_lower_third",
    "evidence_spotlight",
]


@dataclass(frozen=True)
class WordTiming:
    """Single word-level ASR timestamp for millisecond beat trigger snapping."""

    word: str
    start: float
    end: float


@dataclass(frozen=True)
class SubtitleCue:
    """Single timed editorial subtitle line with optional highlights, bilingual & word timestamps."""

    start: float
    end: float
    text: str
    highlights: tuple[str, ...] = ()
    secondary_text: str = ""
    words: tuple[WordTiming, ...] = ()


@dataclass(frozen=True)
class OverlayBeat:
    """Single timed visual graphic beat rendered inside the HTML/GSAP overlay."""

    beat_id: str
    kind: BeatKind
    start: float
    end: float
    kicker: str
    title: str
    payload: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class HtmlOverlayScene:
    """Complete declarative scene specification for HTML/GSAP Alpha rendering."""

    chapter_label: str
    duration_sec: float
    beats: tuple[OverlayBeat, ...]
    subtitles: tuple[SubtitleCue, ...]
    default_side: Literal["left", "right"] = "right"
    placement_windows: tuple[dict[str, Any], ...] = ()
    broll_windows: tuple[tuple[float, float], ...] = ()
    native_graphic_windows: tuple[tuple[float, float], ...] = ()
    split_windows: tuple[tuple[float, float], ...] = ()
    split_subtitle_top_px: int | None = None
    burned_subtitle_band: tuple[float, float] | None = None
    aspect: Literal["16:9", "9:16"] = "16:9"
    width: int = 1280
    height: int = 720
    banner_top: float | None = None
    native_captions: bool = False
    bright_caption_windows: tuple[tuple[float, float], ...] = ()


MIN_DWELL_FLOOR_SEC = 2.2
MIN_FRAGMENT_SEC = 2.2


def resolve_burned_caption_guard(
    burned_subtitle_band: tuple[float, float] | None,
    canvas_h: int,
    *,
    aspect: Literal["16:9", "9:16"] = "16:9",
    banner_top: float | None = None,
) -> dict[str, Any]:
    """Compute collision-free subtitle placement when the source video carries burned hard subtitles.

    - Lower-strip burned subtitles (`y0 >= 0.80`): elevate our subtitle pill cleanly above the band.
    - Higher/taller burned subtitles (`0.62 <= y0 < 0.80`): apply a soft frosted veil (`frosted_cover`)
      so bilingual subtitles stay crisp without double-text ghosting or chin occlusion.
    """
    default_bottom = 30
    if banner_top is not None:
        existing = resolve_burned_caption_guard(burned_subtitle_band, canvas_h, aspect=aspect)
        lift = round(canvas_h * (1 - banner_top + .065))
        return {"mode": "elevate", "bottom_px": max(lift, existing["bottom_px"]), "frosted_band": None}
    if not burned_subtitle_band or len(burned_subtitle_band) != 2 or canvas_h <= 0:
        return {"mode": "none", "bottom_px": default_bottom, "frosted_band": None}
    y0, y1 = float(burned_subtitle_band[0]), float(burned_subtitle_band[1])
    if y0 > 1.5 or y1 > 1.5:
        y0 /= float(canvas_h)
        y1 /= float(canvas_h)
    y0 = max(0.0, min(1.0, y0))
    y1 = max(y0, min(1.0, y1))
    if y0 < 0.62 or (y1 - y0) < 0.02:
        return {"mode": "none", "bottom_px": default_bottom, "frosted_band": None}

    if y0 >= 0.80:
        max_elevated = int(round(canvas_h * (0.28 if aspect == "9:16" else 0.30)))
        elevated = int(round((1.0 - y0) * canvas_h)) + 24
        bottom_px = max(default_bottom + 24, min(max_elevated, elevated))
        return {"mode": "elevate", "bottom_px": bottom_px, "frosted_band": None}

    return {
        "mode": "frosted_cover",
        "bottom_px": default_bottom,
        "frosted_band": (round(y0, 4), round(y1, 4)),
    }


def compute_min_dwell_sec(beat: OverlayBeat) -> float:
    """Compute minimum readable dwell time (seconds) based on beat complexity & text (>= 2.2s floor)."""
    if beat.kind == "bespoke_broll":
        return 3.5
    if beat.kind in ("broll_badge", "editorial_lower_third", "behind_head_masthead", "evidence_spotlight"):
        return MIN_DWELL_FLOOR_SEC
    if beat.kind in ("kinetic_quote", "borderless_editorial_qa", "negative_space_title"):
        q_len = len(str(beat.payload.get("quote", "") or beat.payload.get("question", "") or beat.payload.get("headline", "") or beat.title))
        return round(max(MIN_DWELL_FLOOR_SEC, min(4.5, 2.2 + q_len * 0.05)), 2)
    if beat.kind in ("kpi_counter", "hero_stat_tabular"):
        note_len = len(str(beat.payload.get("note", "") or beat.payload.get("label", "")))
        extra = max(0, note_len - 30) * 0.03
        return round(max(MIN_DWELL_FLOOR_SEC, min(4.5, 3.0 + extra)), 2)
    # Multi-item cards / diagrams / charts need >= 4.5s for comfortable reading
    items = (
        beat.payload.get("rows")
        or beat.payload.get("bars")
        or beat.payload.get("children")
        or beat.payload.get("steps")
        or []
    )
    return round(max(4.5, 2.5 + 0.7 * len(items)), 2)


def _longest_unobstructed_span(
    start: float,
    end: float,
    blocked: list[tuple[float, float]],
) -> float:
    """Return the longest contiguous sub-interval in [start, end] not covered by `blocked`."""
    spans: list[tuple[float, float]] = [(start, end)]
    for bs, be in blocked:
        next_spans: list[tuple[float, float]] = []
        for ss, se in spans:
            if be <= ss or bs >= se:
                next_spans.append((ss, se))
            else:
                if bs > ss:
                    next_spans.append((ss, bs))
                if be < se:
                    next_spans.append((be, se))
        spans = next_spans
    return max((se - ss for ss, se in spans), default=0.0)


def enforce_beat_dwell_guardrails(
    beats: tuple[OverlayBeat, ...],
    *,
    placement_windows: tuple[dict[str, Any], ...] = (),
    broll_windows: tuple[tuple[float, float], ...] = (),
) -> tuple[OverlayBeat, ...]:
    """Drop beats that cannot satisfy minimum readable dwell time (never flash a card)."""
    micro_blocks = [
        (float(w["start"]), float(w["end"]))
        for w in placement_windows
        if w.get("placement") == "corner_micro"
    ]
    kept: list[OverlayBeat] = []
    for beat in beats:
        dur = beat.end - beat.start
        min_dwell = compute_min_dwell_sec(beat)
        if dur + 1e-6 < min_dwell:
            logger.info(
                "Dropping beat %s (%s): duration %.2fs < min_dwell %.2fs",
                beat.beat_id,
                beat.kind,
                dur,
                min_dwell,
            )
            continue
        if beat.kind not in ("broll_badge", "bespoke_broll"):
            safe_band = beat.kind in {"behind_head_masthead", "borderless_editorial_qa", "editorial_lower_third", "evidence_spotlight"}
            blocked = list(broll_windows) if safe_band else (list(broll_windows) + micro_blocks)
            longest_span = _longest_unobstructed_span(beat.start, beat.end, blocked)
            if longest_span < MIN_FRAGMENT_SEC:
                logger.info(
                    "Dropping fragmented beat %s (%s): longest visible span %.2fs < %.2fs",
                    beat.beat_id,
                    beat.kind,
                    longest_span,
                    MIN_FRAGMENT_SEC,
                )
                continue
        kept.append(beat)
    return tuple(kept)


def _script_json(value: Any) -> str:
    """Serialize JSON for an inline <script> element without allowing </script> breakout (CWE-79)."""
    return json.dumps(value, ensure_ascii=False).replace("<", "\\u003c")


def _highlight_text(text: str, highlights: tuple[str, ...]) -> str:
    escaped = html_lib.escape(text)
    for term in highlights:
        if not term:
            continue
        esc_term = html_lib.escape(term)
        escaped = escaped.replace(esc_term, f'<span class="hl">{esc_term}</span>', 1)
    return escaped


def _render_beat_inner_html(beat: OverlayBeat) -> str:
    p = beat.payload
    if beat.kind == "kinetic_quote":
        quote = html_lib.escape(str(p.get("quote") or beat.title))
        sub = html_lib.escape(str(p.get("sub", "")))
        sub_html = f'<div class="kq-sub">{sub}</div>' if sub else ""
        return (
            '<div class="kq-wrap">'
            '<span class="kq-bar" aria-hidden="true"></span>'
            f'<div class="kq-body"><div class="kq-text">{quote}</div>{sub_html}</div>'
            "</div>"
        )
    if beat.kind == "kpi_counter":
        target = float(p.get("target_value", 83))
        suffix = html_lib.escape(str(p.get("suffix", "%")))
        note = html_lib.escape(str(p.get("note", "")))
        mark_pct = float(p.get("mark_pct", min(100.0, max(0.0, target))))
        return (
            f'<div class="hero-num" data-counter-target="{target}" data-counter-suffix="{suffix}">0{suffix}</div>'
            f'<div class="meter-track"><div class="meter-fill" data-fill-pct="{mark_pct}"></div>'
            f'<div class="meter-mark" style="left:{mark_pct:.1f}%;"></div></div>'
            f'<div class="card-note">{note}</div>'
        )
    if beat.kind == "ladder_steps":
        rows = p.get("rows") or []
        parts = []
        for idx, row in enumerate(rows):
            cls = "ladder-row active" if row.get("active") else "ladder-row"
            parts.append(
                f'<div class="{cls}" data-stagger-idx="{idx}">'
                f'<span class="ladder-idx">{idx + 1:02d}</span>'
                f'<span class="ladder-name">{html_lib.escape(str(row.get("name", "")))}</span>'
                f'<span class="ladder-tag">{html_lib.escape(str(row.get("tag", "")))}</span>'
                f"</div>"
            )
        return "".join(parts)
    if beat.kind == "svg_bar_curve":
        bars = p.get("bars") or []
        ceiling = p.get("ceiling_label")
        ceiling_y = float(p.get("ceiling_y", 39.0))
        foot_left = html_lib.escape(str(p.get("foot_left", "")))
        foot_right = html_lib.escape(str(p.get("foot_right", "")))
        max_v = max(1e-6, max((abs(float(b.get("value", 1))) for b in bars), default=100.0))
        svg_parts = [
            '<svg class="chart-svg" viewBox="0 0 420 246">',
            '<line x1="0" y1="205" x2="420" y2="205" stroke="var(--ac-border)" stroke-width="1" />',
            '<line x1="0" y1="155" x2="420" y2="155" stroke="var(--ac-border)" stroke-opacity="0.45" stroke-width="1" />',
            '<line x1="0" y1="105" x2="420" y2="105" stroke="var(--ac-border)" stroke-opacity="0.45" stroke-width="1" />',
            '<line x1="0" y1="55"  x2="420" y2="55"  stroke="var(--ac-border)" stroke-opacity="0.45" stroke-width="1" />',
        ]
        if ceiling:
            svg_parts.append(
                f'<line x1="0" y1="{ceiling_y:.1f}" x2="420" y2="{ceiling_y:.1f}" '
                f'stroke="var(--ac-danger)" stroke-width="1.4" stroke-dasharray="5 5" />'
                f'<text x="418" y="{ceiling_y - 6:.1f}" text-anchor="end" fill="var(--ac-danger)" '
                f'font-size="11" font-weight="700">{html_lib.escape(str(ceiling))}</text>'
            )
        pts = []
        bar_groups = []
        count = max(1, len(bars))
        spacing = 420.0 / count
        for idx, b in enumerate(bars):
            val = abs(float(b.get("value", 1)))
            bh = max(18.0, (val / max_v) * 158.0)
            by = 205.0 - bh
            cx = spacing * (idx + 0.5)
            bx = cx - 26.0
            pts.append(f"{cx:.1f} {by:.1f}")
            hl = bool(b.get("highlight"))
            fill_col = "var(--ac-accent)" if hl else "var(--ac-ink-secondary)"
            fill_op = "0.92" if hl else "0.35"
            lbl = html_lib.escape(str(b.get("label", "")))
            disp = html_lib.escape(str(b.get("display", f"{val:g}")))
            reveal_at = float(b.get("reveal_at", beat.start + 0.5 + idx * 1.2))
            bar_groups.append(
                f'<g class="bar-group" data-reveal-at="{reveal_at:.2f}">'
                f'<rect x="{bx:.1f}" y="{by:.1f}" width="52" height="{bh:.1f}" rx="4" '
                f'fill="{fill_col}" fill-opacity="{fill_op}" stroke="var(--ac-border-strong)" stroke-width="1.2" />'
                f'<text x="{cx:.1f}" y="{by - 9:.1f}" text-anchor="middle" fill="var(--ac-ink-primary)" font-size="13.5" font-weight="800">{disp}</text>'
                f'<text x="{cx:.1f}" y="226" text-anchor="middle" fill="var(--ac-ink-secondary)" font-size="12" font-weight="600">{lbl}</text>'
                f'<circle cx="{cx:.1f}" cy="{by:.1f}" r="4.5" fill="var(--ac-accent)" stroke="var(--ac-ink-primary)" stroke-width="1.5" />'
                f"</g>"
            )
        if len(pts) >= 2:
            d_attr = "M " + " L ".join(pts)
            svg_parts.append(
                f'<path class="trend-line" d="{d_attr}" fill="none" stroke="var(--ac-accent)" '
                f'stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round" stroke-dasharray="520" stroke-dashoffset="520" />'
            )
        svg_parts.extend(bar_groups)
        svg_parts.append("</svg>")
        if foot_left or foot_right:
            svg_parts.append(
                f'<div class="chart-foot"><span>{foot_left}</span>'
                f'<span style="color:var(--ac-ink-primary);font-weight:700;">{foot_right}</span></div>'
            )
        return "".join(svg_parts)
    if beat.kind == "svg_architecture":
        top_label = html_lib.escape(str(p.get("top_label", "Visual Cortex")))
        top_sub = html_lib.escape(str(p.get("top_sub", "SOLVED · CHECKMARK")))
        children = p.get("children") or [
            {"title": "Planning", "sub": "REASONING"},
            {"title": "World Model", "sub": "INTERACTION"},
            {"title": "Full Agent", "sub": "ENTITY"},
        ]
        expand_at = float(p.get("expand_at", beat.start + 3.8))
        child_svg = []
        xs = [8, 144, 280]
        for idx, ch in enumerate(children[:3]):
            x = xs[idx]
            child_svg.append(
                f'<g class="arch-child" data-expand-at="{expand_at + idx * 0.14:.2f}">'
                f'<rect x="{x}" y="136" width="126" height="62" rx="6" fill="var(--ac-surface-subtle)" stroke="var(--ac-border-strong)" stroke-width="1.3" />'
                f'<text x="{x + 63}" y="164" text-anchor="middle" fill="var(--ac-ink-primary)" font-size="14" font-weight="700">{html_lib.escape(str(ch.get("title", "")))}</text>'
                f'<text x="{x + 63}" y="182" text-anchor="middle" fill="var(--ac-accent)" font-size="10.5" font-weight="700">{html_lib.escape(str(ch.get("sub", "")))}</text>'
                f"</g>"
            )
        return (
            '<svg class="brain-svg" viewBox="0 0 414 212">'
            f'<path class="arch-conn" data-expand-at="{expand_at:.2f}" d="M 207 62 L 207 104 L 71 104 L 71 134" fill="none" stroke="var(--ac-accent)" stroke-width="1.8" stroke-dasharray="190" stroke-dashoffset="190" />'
            f'<path class="arch-conn" data-expand-at="{expand_at:.2f}" d="M 207 62 L 207 134" fill="none" stroke="var(--ac-accent)" stroke-width="1.8" stroke-dasharray="100" stroke-dashoffset="100" />'
            f'<path class="arch-conn" data-expand-at="{expand_at:.2f}" d="M 207 62 L 207 104 L 343 104 L 343 134" fill="none" stroke="var(--ac-accent)" stroke-width="1.8" stroke-dasharray="190" stroke-dashoffset="190" />'
            '<g class="arch-top">'
            '<rect x="78" y="8" width="258" height="54" rx="6" fill="var(--ac-surface-subtle)" stroke="var(--ac-positive)" stroke-width="1.5" />'
            '<circle cx="108" cy="35" r="12" fill="none" stroke="var(--ac-positive)" stroke-width="1.6" />'
            '<path class="arch-check" d="M 102 35 L 106.5 39.5 L 114.5 30.5" fill="none" stroke="var(--ac-positive)" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" stroke-dasharray="28" stroke-dashoffset="28" />'
            f'<text x="132" y="32" fill="var(--ac-ink-primary)" font-size="15" font-weight="700">{top_label}</text>'
            f'<text x="132" y="49" fill="var(--ac-positive)" font-size="10.5" font-weight="700" letter-spacing="0.08em">{top_sub}</text>'
            "</g>"
            + "".join(child_svg)
            + "</svg>"
        )
    if beat.kind == "svg_cycle_loop":
        steps = p.get("steps") or [
            {"num": "01", "label": "Perceive", "at": beat.start + 0.4},
            {"num": "02", "label": "Take Action", "at": beat.start + 2.0},
            {"num": "03", "label": "Get Reward", "at": beat.start + 3.6},
        ]
        loop_label = html_lib.escape(str(p.get("loop_label", "ENVIRONMENT FEEDBACK LOOP")))
        xs = [8, 156, 304]
        nodes = []
        for idx, st in enumerate(steps[:3]):
            x = xs[idx]
            nodes.append(
                f'<g class="loop-node" data-reveal-at="{float(st.get("at", beat.start + idx * 1.2)):.2f}">'
                f'<rect x="{x}" y="16" width="108" height="70" rx="6" fill="var(--ac-surface-subtle)" stroke="var(--ac-border-strong)" stroke-width="1.4" />'
                f'<text x="{x + 54}" y="46" text-anchor="middle" fill="var(--ac-accent)" font-size="11" font-weight="800">{html_lib.escape(str(st.get("num", f"0{idx+1}")))}</text>'
                f'<text x="{x + 54}" y="67" text-anchor="middle" fill="var(--ac-ink-primary)" font-size="14.5" font-weight="700">{html_lib.escape(str(st.get("label", "")))}</text>'
                f"</g>"
            )
        return (
            '<svg class="loop-svg" viewBox="0 0 414 176">'
            '<path class="loop-arc" d="M 358 90 C 358 148, 62 148, 62 90" fill="none" stroke="var(--ac-accent)" stroke-width="1.8" stroke-dasharray="420" stroke-dashoffset="420" />'
            f'<text class="loop-caption" x="207" y="158" text-anchor="middle" fill="var(--ac-ink-secondary)" font-size="11" font-weight="700" letter-spacing="0.12em" opacity="0">{loop_label}</text>'
            + "".join(nodes)
            + "</svg>"
        )
    if beat.kind == "sankey_flow":
        src_title = html_lib.escape(str(p.get("source_title", "SOURCE POOL")))
        src_sub = html_lib.escape(str(p.get("source_sub", "100%")))
        top_title = html_lib.escape(str(p.get("top_title", "Primary Outflow")))
        top_stat = html_lib.escape(str(p.get("top_stat", "3.5×")))
        bot_title = html_lib.escape(str(p.get("bottom_title", "Squeezed Allocation")))
        bot_stat = html_lib.escape(str(p.get("bottom_stat", "1.0×")))
        return (
            '<svg class="sankey-svg" viewBox="0 0 420 210">'
            '<rect x="6" y="48" width="112" height="114" rx="4" fill="var(--ac-surface-subtle)" stroke="var(--ac-border)" stroke-width="1.3" />'
            f'<text x="62" y="98" text-anchor="middle" fill="var(--ac-ink-primary)" font-size="13.5" font-weight="800">{src_title}</text>'
            f'<text x="62" y="120" text-anchor="middle" fill="var(--ac-ink-secondary)" font-size="11.5" font-weight="600">{src_sub}</text>'
            '<path class="mech-flow" d="M 118 82 C 170 82, 185 52, 232 52" fill="none" stroke="var(--ac-accent)" stroke-width="26" stroke-dasharray="180" stroke-dashoffset="180" />'
            '<path class="mech-flow" d="M 118 134 C 170 134, 185 158, 232 158" fill="none" stroke="var(--ac-positive)" stroke-width="9" stroke-dasharray="180" stroke-dashoffset="180" />'
            '<rect x="232" y="20" width="182" height="68" rx="4" fill="var(--ac-accent-soft)" stroke="var(--ac-accent)" stroke-width="1.5" />'
            f'<text x="244" y="47" fill="var(--ac-ink-primary)" font-size="12.5" font-weight="700">{top_title}</text>'
            f'<text x="402" y="76" text-anchor="end" fill="var(--ac-accent)" font-size="22" font-weight="900">{top_stat}</text>'
            '<rect x="232" y="126" width="182" height="62" rx="4" fill="var(--ac-surface-subtle)" stroke="var(--ac-positive)" stroke-width="1.3" />'
            f'<text x="244" y="152" fill="var(--ac-ink-primary)" font-size="12.5" font-weight="700">{bot_title}</text>'
            f'<text x="402" y="178" text-anchor="end" fill="var(--ac-positive)" font-size="16" font-weight="800">{bot_stat}</text>'
            "</svg>"
        )
    if beat.kind == "compounding_scale":
        start_yr = html_lib.escape(str(p.get("start_label", "2000")))
        start_val = html_lib.escape(str(p.get("start_value", "$1,000 亿")))
        end_yr = html_lib.escape(str(p.get("end_label", "Today")))
        end_val = html_lib.escape(str(p.get("end_value", "$1 万亿")))
        rate_note = html_lib.escape(str(p.get("rate_note", "~8% Compounding · 10×")))
        return (
            '<svg class="comp-svg" viewBox="0 0 420 210">'
            '<line x1="16" y1="182" x2="404" y2="182" stroke="var(--ac-border-strong)" stroke-width="1.6" />'
            '<path class="mech-flow" d="M 68 152 Q 196 142, 332 38" fill="none" stroke="var(--ac-accent)" stroke-width="3" stroke-dasharray="360" stroke-dashoffset="360" />'
            '<rect x="30" y="152" width="76" height="30" rx="4" fill="var(--ac-ink-primary)" />'
            f'<text x="68" y="172" text-anchor="middle" fill="var(--ac-surface)" font-size="11.5" font-weight="800">{start_val}</text>'
            f'<text x="68" y="200" text-anchor="middle" fill="var(--ac-ink-secondary)" font-size="11.5" font-weight="700">{start_yr}</text>'
            f'<text x="204" y="88" text-anchor="middle" fill="var(--ac-accent)" font-size="12.5" font-weight="800">{rate_note}</text>'
            '<rect x="290" y="38" width="90" height="144" rx="4" fill="var(--ac-accent)" stroke="var(--ac-border-strong)" stroke-width="1.5" />'
            f'<text x="335" y="74" text-anchor="middle" fill="#FBF8F1" font-size="16" font-weight="900">{end_val}</text>'
            f'<text x="335" y="200" text-anchor="middle" fill="var(--ac-accent)" font-size="11.5" font-weight="800">{end_yr}</text>'
            "</svg>"
        )
    if beat.kind == "timeline_route":
        start_yr = html_lib.escape(str(p.get("start_year", "1995")))
        start_lbl = html_lib.escape(str(p.get("start_label", "Founded")))
        mid_lbl = html_lib.escape(str(p.get("mid_label", "5 Years")))
        end_yr = html_lib.escape(str(p.get("end_year", "2000")))
        end_lbl = html_lib.escape(str(p.get("end_label", "Peak")))
        return (
            '<svg class="route-svg" viewBox="0 0 420 112">'
            '<line x1="48" y1="52" x2="372" y2="52" stroke="var(--ac-border)" stroke-width="2.5" stroke-dasharray="5 5" />'
            '<path class="mech-flow" d="M 48 52 L 372 52" fill="none" stroke="var(--ac-accent)" stroke-width="3.2" stroke-dasharray="340" stroke-dashoffset="340" />'
            '<circle cx="48" cy="52" r="9" fill="var(--ac-surface)" stroke="var(--ac-border-strong)" stroke-width="3" />'
            f'<text x="48" y="28" text-anchor="middle" fill="var(--ac-ink-primary)" font-size="14" font-weight="800">{start_yr}</text>'
            f'<text x="48" y="84" text-anchor="middle" fill="var(--ac-ink-secondary)" font-size="11.5" font-weight="600">{start_lbl}</text>'
            '<rect x="164" y="37" width="92" height="28" rx="14" fill="var(--ac-border-strong)" />'
            f'<text x="210" y="55" text-anchor="middle" fill="var(--ac-surface)" font-size="12" font-weight="800">{mid_lbl}</text>'
            '<circle cx="372" cy="52" r="10" fill="var(--ac-accent)" stroke="var(--ac-border-strong)" stroke-width="3" />'
            f'<text x="372" y="28" text-anchor="middle" fill="var(--ac-accent)" font-size="14" font-weight="900">{end_yr}</text>'
            f'<text x="372" y="84" text-anchor="middle" fill="var(--ac-ink-primary)" font-size="11.5" font-weight="700">{end_lbl}</text>'
            "</svg>"
        )
    if beat.kind == "era_comparison":
        left_yr = html_lib.escape(str(p.get("left_label", "2000")))
        left_val = html_lib.escape(str(p.get("left_value", "$100B")))
        right_yr = html_lib.escape(str(p.get("right_label", "Today")))
        right_val = html_lib.escape(str(p.get("right_value", "$1T")))
        return (
            '<div class="era-cmp-grid">'
            f'<div class="era-cmp-box"><div class="era-yr">{left_yr}</div><div class="era-val">{left_val}</div></div>'
            '<div class="era-arrow">→</div>'
            f'<div class="era-cmp-box hi"><div class="era-yr">{right_yr}</div><div class="era-val">{right_val}</div></div>'
            "</div>"
        )
    if beat.kind == "dual_line_crossover":
        base_lbl = html_lib.escape(str(p.get("base_label", "Baseline")))
        rise_lbl = html_lib.escape(str(p.get("rising_label", "Outflow")))
        cross_lbl = html_lib.escape(str(p.get("crossover_label", "2030–31")))
        return (
            '<svg class="cross-svg" viewBox="0 0 420 200">'
            '<line x1="16" y1="172" x2="404" y2="172" stroke="var(--ac-border)" stroke-width="1" />'
            '<path class="mech-flow" d="M 24 84 L 160 80 L 296 74 L 392 70" fill="none" stroke="var(--ac-positive)" stroke-width="2.4" stroke-dasharray="400" stroke-dashoffset="400" />'
            f'<text x="26" y="72" fill="var(--ac-positive)" font-size="11.5" font-weight="700">{base_lbl}</text>'
            '<path class="mech-flow" d="M 24 158 L 160 128 L 296 74 L 392 32" fill="none" stroke="var(--ac-accent)" stroke-width="3" stroke-dasharray="440" stroke-dashoffset="440" />'
            f'<text x="26" y="150" fill="var(--ac-accent)" font-size="11.5" font-weight="700">{rise_lbl}</text>'
            '<circle cx="296" cy="74" r="6" fill="var(--ac-accent)" stroke="var(--ac-ink-primary)" stroke-width="2" />'
            f'<text x="296" y="192" text-anchor="middle" fill="var(--ac-accent)" font-size="12" font-weight="800">{cross_lbl}</text>'
            "</svg>"
        )
    # broll_badge
    return ""


def _caption_words(cue: SubtitleCue) -> list[dict[str, Any]]:
    """Preserve original punctuation and spaces. Decline mismatched word tracks."""
    offset = 0
    tokens = []
    for w in cue.words:
        word = w.word.strip()
        start = cue.text.lower().find(word.lower(), offset)
        if not word or start < 0:
            return []
        tokens.append(dict(s=w.start, e=w.end, before=html_lib.escape(cue.text[offset:start]),
                           text=html_lib.escape(cue.text[start:start+len(word)])))
        offset = start + len(word)
    if tokens:
        tokens[-1]["after"] = html_lib.escape(cue.text[offset:])
    return tokens


def render_overlay_html(
    scene: HtmlOverlayScene,
    kit: StyleKit,
    *,
    gsap_src: str,
    master_style: EditorialMasterStyle | None = None,
) -> str:
    """Compile an `HtmlOverlayScene` + measured `StyleKit` into deterministic HTML/GSAP."""
    root_css = kit.to_css_root_block()
    is_frameless = kit.theme_polarity == "frameless_serif"
    is_light = kit.is_light()

    # Enforce minimum readable dwell time & anti-flash guardrails before emitting DOM
    safe_beats = enforce_beat_dwell_guardrails(
        scene.beats,
        placement_windows=scene.placement_windows,
        broll_windows=tuple(scene.broll_windows) + tuple(scene.native_graphic_windows),
    )

    # Build beat DOM nodes
    beat_nodes: list[str] = []
    beats_meta: list[dict[str, Any]] = []
    for beat in safe_beats:
        if beat.kind == "bespoke_broll":
            continue
        if beat.kind == "broll_badge":
            beat_nodes.append(
                f'<div class="broll-badge" id="beat_{beat.beat_id}">'
                f'<div class="broll-kicker">{html_lib.escape(beat.kicker)}</div>'
                f'<div class="broll-label">{html_lib.escape(beat.title)}</div>'
                f"</div>"
            )
        elif beat.kind in EDITORIAL_RECIPE_KINDS:
            beat_nodes.append(render_editorial_recipe_node(beat, dom_id=f"beat_{beat.beat_id}"))
        else:
            inner = _render_beat_inner_html(beat)
            kicker_html = (
                f'<div class="kicker"><span class="kicker-line"></span><span class="kicker-text">{html_lib.escape(beat.kicker)}</span></div>'
                if beat.kicker.strip()
                else ""
            )
            title_html = (
                ""
                if beat.kind == "kinetic_quote"
                else f'<div class="card-title">{html_lib.escape(beat.title)}</div>'
            )
            beat_nodes.append(
                f'<div class="hud-panel" id="beat_{beat.beat_id}" data-kind="{beat.kind}">'
                f"{kicker_html}"
                f"{title_html}"
                f'<div class="card-body">{inner}</div>'
                f"</div>"
            )
        beats_meta.append(
            {
                "id": f"beat_{beat.beat_id}",
                "kind": beat.kind,
                "start": beat.start,
                "end": beat.end,
                "kicker": beat.kicker,
                "title": beat.title,
            }
        )

    cues_js = [
        {
            "s": c.start,
            "e": c.end,
            "html": _highlight_text(c.text, c.highlights),
            "words": _caption_words(c) if master_style else [],
            "sub2": html_lib.escape(c.secondary_text) if c.secondary_text else "",
        }
        for c in scene.subtitles
    ]
    plates_js = [
        dict(s=b.start, e=b.end, light=(b.payload.get("tone") == "light" or b.payload.get("theme") == "light"))
        for b in safe_beats
        if b.kind == "bespoke_broll"
    ]
    placements_js = list(scene.placement_windows)
    broll_js = [{"s": s, "e": e} for s, e in scene.broll_windows]
    native_graphic_js = [{"s": s, "e": e} for s, e in scene.native_graphic_windows]
    split_js = [{"s": s, "e": e} for s, e in scene.split_windows]
    split_sub_top = scene.split_subtitle_top_px
    is_vertical = scene.aspect == "9:16"
    sub_guard = resolve_burned_caption_guard(
        scene.burned_subtitle_band, scene.height, aspect=scene.aspect, banner_top=scene.banner_top,
    )
    sub_bottom_px = int(sub_guard["bottom_px"])
    sub_wrap_cls = (
        "subtitle-wrap subtitle-wrap--frosted-cover"
        if sub_guard["mode"] == "frosted_cover"
        else ("subtitle-wrap subtitle-wrap--elevated" if sub_guard["mode"] == "elevate" else "subtitle-wrap")
    )

    # Polarity-specific visual framing rules (completely distinct across the 3 kits!)
    if is_frameless:
        panel_css = """
  .edge-scrim {
    position: absolute; top: 0; bottom: 0; width: 540px; pointer-events: none; opacity: 0;
  }
  .edge-scrim.side-right { right: 0; background: linear-gradient(270deg, rgba(10,10,12,0.78) 0%, rgba(10,10,12,0.36) 62%, rgba(10,10,12,0) 100%); }
  .edge-scrim.side-left  { left: 0;  background: linear-gradient(90deg,  rgba(10,10,12,0.78) 0%, rgba(10,10,12,0.36) 62%, rgba(10,10,12,0) 100%); }
  .hud-panel {
    position: absolute; top: 108px; width: 448px; padding: 12px 10px;
    background: transparent; border: none; box-shadow: none; opacity: 0;
  }
  .kicker { font-size: 11px; font-weight: 600; letter-spacing: 0.22em; text-transform: uppercase; color: var(--ac-accent); margin-bottom: 12px; display: flex; align-items: center; gap: 10px; }
  .kicker-line { width: 34px; height: 1px; background: var(--ac-accent); }
  .card-title { font-family: var(--ac-font-display); font-size: 32px; font-weight: 600; line-height: 1.18; color: var(--ac-ink-primary); margin-bottom: 20px; text-shadow: 0 2px 18px rgba(0,0,0,0.65); }
  .subtitle-pill {
    max-width: 920px; padding: 6px 14px; background: transparent; border: none; box-shadow: none;
    font-family: var(--ac-font-body); font-size: 26px; font-weight: 500; letter-spacing: 0.03em;
    color: var(--ac-sub-color); text-shadow: 0 2px 14px rgba(0,0,0,0.92), 0 0 4px rgba(0,0,0,0.85);
    text-align: center; opacity: 0;
  }
"""
    elif is_light:
        panel_css = """
  .edge-scrim { display: none; }
  .hud-panel {
    position: absolute; top: 82px; width: 468px; padding: 24px 26px;
    border-radius: var(--ac-radius-card);
    background: var(--ac-surface);
    border: 1.5px solid var(--ac-border-strong);
    box-shadow: var(--ac-shadow);
    opacity: 0;
  }
  .kicker {
    display: inline-flex; align-items: center; gap: 7px;
    font-family: var(--ac-font-mono); font-size: 11px; font-weight: 800; letter-spacing: 0.12em;
    text-transform: uppercase; color: #18191A;
    background: var(--ac-accent-soft); padding: 4px 10px; border-radius: 3px;
    margin-bottom: 12px;
  }
  .kicker-line { display: none; }
  .card-title { font-family: var(--ac-font-display); font-size: 25px; font-weight: 800; line-height: 1.22; letter-spacing: -0.02em; color: var(--ac-ink-primary); margin-bottom: 14px; }
  .subtitle-pill {
    max-width: 920px; padding: 9px 22px; border-radius: 4px;
    background: var(--ac-sub-bg); border: 1.5px solid var(--ac-border-strong);
    box-shadow: 4px 4px 0px rgba(24,25,26,0.88);
    font-family: var(--ac-font-body); font-size: 25px; font-weight: 700; letter-spacing: 0.01em;
    color: var(--ac-sub-color); text-align: center; opacity: 0;
  }
"""
    else:
        panel_css = """
  .edge-scrim { display: none; }
  .hud-panel {
    position: absolute; top: 86px; width: 470px; padding: 24px 26px;
    border-radius: var(--ac-radius-card);
    background: var(--ac-surface);
    border: 1px solid var(--ac-border);
    box-shadow: var(--ac-shadow);
    opacity: 0;
  }
  .kicker { font-size: 11px; font-weight: 700; letter-spacing: 0.15em; text-transform: uppercase; color: var(--ac-accent); margin-bottom: 10px; display: flex; align-items: center; gap: 8px; }
  .kicker-line { width: 18px; height: 2px; background: var(--ac-accent); border-radius: 2px; }
  .card-title { font-family: var(--ac-font-display); font-size: 25px; font-weight: 800; line-height: 1.2; color: var(--ac-ink-primary); margin-bottom: 16px; }
  .subtitle-pill {
    max-width: 920px; padding: 10px 24px; border-radius: 12px;
    background: var(--ac-sub-bg); border: 1px solid var(--ac-sub-border);
    box-shadow: 0 10px 28px rgba(0, 0, 0, 0.42);
    font-family: var(--ac-font-body); font-size: 25px; font-weight: 600;
    color: var(--ac-sub-color); text-align: center; opacity: 0;
  }
"""

    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8" />
<meta name="viewport" content="width={scene.width}, height={scene.height}, initial-scale=1.0" />
<script src="{html_lib.escape(gsap_src)}"></script>
<style>
{build_editorial_font_face_css()}
{root_css}
  :root {{ --ed-clearance: {sub_bottom_px + (106 if scene.subtitles else 18)}px; }}
  * {{ box-sizing: border-box; margin: 0; padding: 0; }}
  html, body {{
    width: {scene.width}px; height: {scene.height}px; overflow: hidden;
    background: transparent !important;
    font-family: var(--font-editorial-sans), var(--ac-font-body); color: var(--ac-ink-primary);
    -webkit-font-smoothing: antialiased;
  }}
{panel_css}
{render_editorial_recipe_css(is_vertical=is_vertical)}
{render_editorial_master_css(master_style, is_vertical=is_vertical) if master_style is not None else ""}
  .hud-panel.pos-left  {{ left: 36px; right: auto; }}
  .hud-panel.pos-right {{ right: 40px; left: auto; }}
  .hud-panel.pos-vertical {{ left: 30px; right: 30px; width: auto; top: auto; bottom: 232px; }}
  .hud-panel.pos-vertical-split {{ left: 30px; right: 30px; width: auto; top: 76px; bottom: auto; }}
  .era-cmp-grid {{ display: grid; grid-template-columns: 1fr auto 1fr; gap: 10px; align-items: center; }}
  .era-cmp-box {{ padding: 12px 14px; border-radius: var(--ac-radius-row); background: var(--ac-surface-subtle); border: 1px solid var(--ac-border); }}
  .era-cmp-box.hi {{ background: var(--ac-accent-soft); border-color: var(--ac-accent); }}
  .era-yr {{ font-size: 12px; font-weight: 700; color: var(--ac-ink-secondary); }}
  .era-val {{ font-size: 26px; font-weight: 900; color: var(--ac-ink-primary); }}
  .era-arrow {{ font-size: 20px; font-weight: 900; color: var(--ac-accent); }}
  .sub-secondary {{ display: block; margin-top: 3px; font-size: 14.5px; font-weight: 500; opacity: 0.74; }}

  /* Per-shot centered-speaker micro pill (100% zero face/shoulder overlap!) */
  .micro-pill {{
    position: absolute; top: 28px; left: 36px;
    display: inline-flex; align-items: center; gap: 10px;
    padding: 8px 16px;
    border-radius: {'4px' if is_light else ('2px' if is_frameless else '999px')};
    background: {'var(--ac-surface)' if not is_frameless else 'rgba(12,13,16,0.62)'};
    border: 1px solid {'var(--ac-border-strong)' if is_light else 'var(--ac-border)'};
    box-shadow: {'4px 4px 0 rgba(24,25,26,0.85)' if is_light else '0 10px 28px rgba(0,0,0,0.34)'};
    opacity: 0;
  }}
  .micro-dot {{ width: 7px; height: 7px; border-radius: 50%; background: var(--ac-accent); }}
  .micro-text {{ font-size: 13px; font-weight: 700; letter-spacing: 0.08em; color: var(--ac-ink-primary); }}

  .chapter-pill {{
    position: absolute; top: 28px; left: 36px;
    display: inline-flex; align-items: center; gap: 9px; padding: 7px 15px;
    border-radius: {'4px' if is_light else ('2px' if is_frameless else '999px')};
    background: {'var(--ac-surface)' if is_light else ('rgba(12,13,16,0.52)' if is_frameless else 'rgba(14,16,22,0.72)')};
    border: 1px solid {'var(--ac-border-strong)' if is_light else 'var(--ac-border)'};
    opacity: 0;
  }}
  .chapter-dot {{ width: 7px; height: 7px; border-radius: 50%; background: {'var(--ac-danger)' if is_light else 'var(--ac-accent)'}; }}
  .chapter-text {{ font-size: 12.5px; font-weight: 700; letter-spacing: 0.10em; text-transform: uppercase; color: var(--ac-ink-primary); }}

  .broll-badge {{
    position: absolute; top: 30px; left: 36px; padding: 12px 20px;
    border-radius: var(--ac-radius-row);
    background: {'var(--ac-surface)' if is_light else 'rgba(12,13,18,0.82)'};
    border: 1.5px solid {'var(--ac-border-strong)' if is_light else 'var(--ac-border-strong)'};
    box-shadow: {'5px 5px 0 rgba(24,25,26,0.85)' if is_light else '0 16px 38px rgba(0,0,0,0.45)'};
    opacity: 0;
  }}
  .broll-kicker {{ font-family: var(--ac-font-mono); font-size: 11px; font-weight: 800; letter-spacing: 0.14em; color: {'var(--ac-danger)' if is_light else 'var(--ac-accent)'}; margin-bottom: 2px; }}
  .broll-label {{ font-family: var(--ac-font-display); font-size: 19px; font-weight: 700; color: var(--ac-ink-primary); }}

  .hero-num {{ font-size: 74px; font-weight: 800; line-height: 1.0; letter-spacing: -0.03em; color: {'var(--ac-danger)' if is_light else 'var(--ac-accent)'}; font-variant-numeric: tabular-nums; margin-bottom: 12px; }}
  .meter-track {{ width: 100%; height: 10px; border-radius: 3px; background: var(--ac-surface-subtle); position: relative; margin-bottom: 14px; border: 1px solid var(--ac-border); }}
  .meter-fill {{ height: 100%; width: 0%; border-radius: 2px; background: {'var(--ac-ink-primary)' if is_light else 'var(--ac-accent)'}; }}
  .meter-mark {{ position: absolute; top: -5px; width: 2.5px; height: 20px; background: var(--ac-danger); }}
  .card-note {{ font-size: 14px; line-height: 1.5; color: var(--ac-ink-secondary); }}

  .ladder-row {{
    display: flex; align-items: center; gap: 12px; padding: 12px 14px;
    border-radius: var(--ac-radius-row); background: var(--ac-surface-subtle);
    border: 1px solid var(--ac-border); margin-bottom: 10px; opacity: 0; transform: translateX(-12px);
  }}
  .ladder-row.active {{ background: var(--ac-accent-soft); border-color: var(--ac-border-strong); }}
  .ladder-idx {{ font-family: var(--ac-font-mono); font-size: 12px; font-weight: 800; color: {'var(--ac-danger)' if is_light else 'var(--ac-accent)'}; width: 24px; }}
  .ladder-name {{ font-size: 16.5px; font-weight: 700; color: var(--ac-ink-primary); flex: 1; }}
  .ladder-tag {{ font-size: 12px; font-weight: 600; color: var(--ac-ink-secondary); }}

  .chart-svg, .brain-svg, .loop-svg {{ width: 100%; display: block; overflow: visible; }}
  .chart-svg {{ height: 246px; }}
  .brain-svg {{ height: 212px; }}
  .loop-svg {{ height: 176px; }}
  .bar-group, .arch-child, .loop-node {{ opacity: 0; }}
  .chart-foot {{ margin-top: 8px; padding-top: 10px; border-top: 1px solid var(--ac-border); display: flex; justify-content: space-between; font-size: 12px; color: var(--ac-ink-secondary); }}

  .hud-panel[data-kind="kinetic_quote"] {{
    background: transparent !important;
    border: none !important;
    box-shadow: none !important;
    padding: 10px 14px;
  }}
  .kq-wrap {{ display: flex; align-items: stretch; gap: 14px; }}
  .kq-bar {{ width: 3px; border-radius: 999px; background: var(--ac-accent); flex: 0 0 auto; }}
  .kq-text {{
    font-family: var(--ac-font-display); font-size: 28px; font-weight: 700; line-height: 1.28;
    color: #FAF7F0; text-shadow: 0 2px 18px rgba(0,0,0,0.88), 0 1px 4px rgba(0,0,0,0.75);
  }}
  .kq-sub {{
    margin-top: 6px; font-size: 13px; font-weight: 500; letter-spacing: 0.04em;
    color: rgba(250,247,240,0.78); text-shadow: 0 1px 10px rgba(0,0,0,0.85);
  }}

  .subtitle-wrap {{ position: absolute; left: 0; right: 0; bottom: {sub_bottom_px}px; display: flex; justify-content: center; pointer-events: none; }}
  .subtitle-wrap--frosted-cover {{
    padding: 14px 20px 18px;
    background: linear-gradient(180deg, rgba(12, 13, 18, 0.0) 0%, rgba(12, 13, 18, 0.86) 28%, rgba(12, 13, 18, 0.94) 100%);
    backdrop-filter: blur(14px);
    -webkit-backdrop-filter: blur(14px);
  }}
  .ed-frameless .spoken {{ color: var(--ac-sub-hl); }}
  .ed-frameless.dark-ink .spoken {{ color: var(--ac-accent-dark-ink, #804622); }}
  .hl {{ color: var(--ac-sub-hl); font-weight: 800; }}
</style>
</head>
<body>
  <div class="edge-scrim" id="edgeScrim"></div>
  {f'<div class="chapter-pill" id="chapterPill"><span class="chapter-dot"></span><span class="chapter-text">{html_lib.escape(scene.chapter_label)}</span></div>' if scene.chapter_label.strip() else ''}
  <div class="micro-pill" id="microPill">
    <span class="micro-dot"></span>
    <span class="micro-text" id="microText"></span>
  </div>
  {''.join(beat_nodes)}
  <div class="{sub_wrap_cls}" data-collision-mode="{sub_guard['mode']}"><div class="subtitle-pill{' ed-frameless' if master_style is not None else ''}" id="subPill"></div></div>

<script>
const DEFAULT_SIDE = {json.dumps(scene.default_side)};
const IS_VERTICAL = {json.dumps(is_vertical)};
const SUB_BOTTOM_PX = {sub_bottom_px};
const SUB_COLLISION_MODE = {json.dumps(sub_guard["mode"])};
const PLACEMENTS = {_script_json(placements_js)};
const BROLL_WINDOWS = {json.dumps(broll_js)};
const NATIVE_GRAPHIC_WINDOWS = {json.dumps(native_graphic_js)};
const SPLIT_WINDOWS = {json.dumps(split_js)};
const SPLIT_SUB_TOP = {json.dumps(split_sub_top)};
const BRIGHT_CAPTIONS = {json.dumps([dict(s=s, e=e) for s, e in scene.bright_caption_windows])};
const BEATS = {_script_json(beats_meta)};
const CUES = {json.dumps(cues_js, ensure_ascii=False)};
const PLATES = {_script_json(plates_js)};
const NATIVE_CAPTIONS = {json.dumps(scene.native_captions)};

const tl = gsap.timeline({{ paused: true }});

// Persistent chapter pill (optional — omitted when chapter_label is empty)
const _chapterPillEl = document.getElementById("chapterPill");
if (_chapterPillEl) {{
  tl.to(_chapterPillEl, {{ opacity: 1, duration: 0.4, ease: "power3.out" }}, 0.2);
  for (const bw of BROLL_WINDOWS) {{
    tl.to(_chapterPillEl, {{ opacity: 0, duration: 0.2, ease: "power2.in" }}, Math.max(0.25, bw.s - 0.15));
    tl.to(_chapterPillEl, {{ opacity: 1, duration: 0.35, ease: "power3.out" }}, bw.e + 0.1);
  }}
}}

for (const b of BEATS) {{
  const el = document.getElementById(b.id);
  if (!el) continue;
  const maskLines = el.querySelectorAll(".ed-mask-line");
  if (maskLines.length) {{
    cueEditorial(tl, el, b.start, "{master_style.gsap_ease if master_style else 'power3.out'}");
    tl.to(el, {{ opacity: 0, y: -5, duration: .36, ease: "sine.inOut" }}, b.end - .36);
  }} else {{
    tl.fromTo(el, {{ opacity: 0, y: 18, scale: 0.98 }}, {{ opacity: 1, y: 0, scale: 1, duration: 0.45, ease: "power3.out" }}, b.start);
    tl.to(el, {{ opacity: 0, y: -12, scale: 0.98, duration: 0.28, ease: "power2.in" }}, Math.max(b.start + 0.5, b.end - 0.28));
  }}

  if (b.kind === "hero_stat_tabular") {{
    const numEl = el.querySelector(".ed-stat-num");
    if (numEl) {{
      const target = parseFloat(numEl.dataset.counterTarget || "0");
      const value = numEl.querySelector(".ed-value");
      const decimals = parseInt(numEl.dataset.counterDecimals || "0", 10) || 0;
      const obj = {{ v: 0 }};
      tl.to(obj, {{
        v: target,
        duration: .82,
        ease: "power3.out",
        onUpdate: () => {{
          const val = decimals > 0 ? obj.v.toFixed(decimals) : String(Math.round(obj.v));
          value.textContent = val;
        }},
      }}, b.start + 0.15);
    }}
  }} else if (b.kind === "kpi_counter") {{
    const numEl = el.querySelector(".hero-num");
    const fillEl = el.querySelector(".meter-fill");
    if (numEl) {{
      const target = parseFloat(numEl.dataset.counterTarget || "83");
      const suffix = numEl.dataset.counterSuffix ?? "";
      const obj = {{ v: 0 }};
      tl.to(obj, {{ v: target, duration: 1.3, ease: "power3.out", onUpdate: () => {{ numEl.textContent = `${{Math.round(obj.v)}}${{suffix}}`; }} }}, b.start + 0.2);
    }}
    if (fillEl) {{
      const pct = parseFloat(fillEl.dataset.fillPct || "83");
      tl.to(fillEl, {{ width: `${{pct}}%`, duration: 1.3, ease: "power3.out" }}, b.start + 0.2);
    }}
  }} else if (b.kind === "ladder_steps") {{
    const rows = el.querySelectorAll(".ladder-row");
    tl.to(rows, {{ opacity: 1, x: 0, duration: 0.35, stagger: 0.55, ease: "power3.out" }}, b.start + 0.35);
  }} else if (b.kind === "svg_bar_curve") {{
    const groups = Array.from(el.querySelectorAll(".bar-group"));
    const trend = el.querySelector(".trend-line");
    groups.forEach((g, idx) => {{
      const at = parseFloat(g.dataset.revealAt || String(b.start + 0.5 + idx * 1.2));
      tl.to(g, {{ opacity: 1, duration: 0.45, ease: "power3.out" }}, at);
      if (trend && groups.length > 1) {{
        const remain = Math.max(0, 520 * (1 - idx / (groups.length - 1)));
        tl.to(trend, {{ strokeDashoffset: remain, duration: 0.55, ease: "power2.out" }}, at + 0.08);
      }}
    }});
  }} else if (b.kind === "svg_architecture") {{
    const chk = el.querySelector(".arch-check");
    if (chk) tl.to(chk, {{ strokeDashoffset: 0, duration: 0.45, ease: "power2.out" }}, b.start + 0.7);
    const conns = el.querySelectorAll(".arch-conn");
    conns.forEach((c, idx) => {{
      const at = parseFloat(c.dataset.expandAt || String(b.start + 3.6));
      tl.to(c, {{ strokeDashoffset: 0, duration: 0.5, ease: "power2.out" }}, at + idx * 0.06);
    }});
    const kids = el.querySelectorAll(".arch-child");
    kids.forEach((k) => {{
      const at = parseFloat(k.dataset.expandAt || String(b.start + 4.0));
      tl.to(k, {{ opacity: 1, duration: 0.38, ease: "power3.out" }}, at);
    }});
  }} else if (b.kind === "svg_cycle_loop") {{
    const nodes = el.querySelectorAll(".loop-node");
    let lastAt = b.start + 2.5;
    nodes.forEach((n) => {{
      const at = parseFloat(n.dataset.revealAt || String(b.start + 0.5));
      lastAt = Math.max(lastAt, at);
      tl.to(n, {{ opacity: 1, duration: 0.35, ease: "power3.out" }}, at);
    }});
    const arc = el.querySelector(".loop-arc");
    const cap = el.querySelector(".loop-caption");
    if (arc) tl.to(arc, {{ strokeDashoffset: 0, duration: 0.65, ease: "power2.out" }}, lastAt + 0.3);
    if (cap) tl.to(cap, {{ opacity: 1, duration: 0.35, ease: "power2.out" }}, lastAt + 0.5);
  }} else if (["sankey_flow", "compounding_scale", "timeline_route", "dual_line_crossover"].includes(b.kind)) {{
    const flows = el.querySelectorAll(".mech-flow");
    if (flows.length) {{
      tl.to(flows, {{ strokeDashoffset: 0, duration: 1.0, stagger: 0.25, ease: "power2.out" }}, b.start + 0.35);
    }}
  }}
}}

function inAnyWindow(t, windows) {{
  for (const w of windows) {{
    if (t >= w.s && t <= w.e) return true;
  }}
  return false;
}}

function resolvePlacement(t) {{
  for (let i = 0; i < PLACEMENTS.length; i++) {{
    const w = PLACEMENTS[i];
    const isLast = i === PLACEMENTS.length - 1;
    if (t >= w.start && (isLast ? t <= w.end : t < w.end)) return w.placement;
  }}
  return DEFAULT_SIDE;
}}

const subWrap = document.querySelector(".subtitle-wrap");
const subPill = document.getElementById("subPill");
const microPill = document.getElementById("microPill");
const microText = document.getElementById("microText");
const edgeScrim = document.getElementById("edgeScrim");

window.seekTo = function(t) {{
  tl.time(t);
  const placement = resolvePlacement(t);
  const retreatNative = inAnyWindow(t, NATIVE_GRAPHIC_WINDOWS);
  const inSplit = inAnyWindow(t, SPLIT_WINDOWS);

  // Per-shot face-side auto-flip + native-graphic auto-retreat + 9:16 vertical safe-zone
  const EDITORIAL_SAFE_BAND = new Set(["borderless_editorial_qa", "behind_head_masthead", "editorial_lower_third", "evidence_spotlight"]);
  const EDITORIAL_SIDE_GATED = new Set(["negative_space_title", "hero_stat_tabular"]);
  let activeBeat = null;
  let activeClassicCard = false;
  for (const b of BEATS) {{
    if (b.kind === "broll_badge") continue;
    const el = document.getElementById(b.id);
    if (!el) continue;
    const inBeat = (t >= b.start && t <= b.end);
    const isEdSafe = EDITORIAL_SAFE_BAND.has(b.kind);
    const isEdSide = EDITORIAL_SIDE_GATED.has(b.kind);
    if (inBeat) {{
      activeBeat = b;
      if (!isEdSafe && !isEdSide) activeClassicCard = true;
    }}
    if (retreatNative) {{
      el.style.visibility = "hidden";
    }} else if (isEdSafe) {{
      el.style.visibility = "visible";
    }} else if (isEdSide) {{
      if (!IS_VERTICAL && placement === "corner_micro") {{
        // Silence > Slop: speaker centered -> hide side-anchored editorial element (clean_breathe)
        el.style.visibility = "hidden";
      }} else {{
        el.style.visibility = "visible";
        if (!IS_VERTICAL && !el.classList.contains("ed-fixed")) {{
          el.classList.toggle("pos-left", placement === "left");
          el.classList.toggle("pos-right", placement === "right");
        }}
      }}
    }} else if (placement === "corner_micro") {{
      el.style.visibility = "hidden";
    }} else if (IS_VERTICAL) {{
      el.style.visibility = "visible";
      el.classList.toggle("pos-vertical-split", inSplit);
      el.classList.toggle("pos-vertical", !inSplit);
      el.classList.remove("pos-left", "pos-right");
    }} else {{
      el.style.visibility = "visible";
      el.classList.remove("pos-vertical", "pos-vertical-split");
      el.classList.toggle("pos-left", placement === "left");
      el.classList.toggle("pos-right", placement === "right");
    }}
  }}

  if (retreatNative) {{
    microPill.style.opacity = "0";
    if (_chapterPillEl) _chapterPillEl.style.visibility = "hidden";
    edgeScrim.style.opacity = "0";
  }} else if (placement === "corner_micro" && activeClassicCard && activeBeat) {{
    microText.textContent = activeBeat.kicker ? `${{activeBeat.kicker}} · ${{activeBeat.title}}` : activeBeat.title;
    microPill.style.opacity = "1";
    if (_chapterPillEl) _chapterPillEl.style.visibility = "hidden";
    edgeScrim.style.opacity = "0";
  }} else {{
    microPill.style.opacity = "0";
    if (_chapterPillEl) _chapterPillEl.style.visibility = "visible";
    edgeScrim.classList.toggle("side-left", placement === "left");
    edgeScrim.classList.toggle("side-right", placement === "right");
    edgeScrim.style.opacity = activeClassicCard ? "1" : "0";
  }}

  const plate = PLATES.find(p => t >= p.s + .125 && t < p.e - .125);
  if (!plate && inSplit && SPLIT_SUB_TOP !== null) {{
    subWrap.style.bottom = "auto";
    subWrap.style.top = `${{SPLIT_SUB_TOP}}px`;
  }} else {{
    subWrap.style.top = "auto";
    subWrap.style.bottom = !plate && SUB_COLLISION_MODE === "elevate"
      ? `${{SUB_BOTTOM_PX}}px`
      : (IS_VERTICAL ? "112px" : "24px");
  }}

  let activeCue = null;
  for (const c of CUES) {{
    if (t >= c.s && t <= c.e) {{ activeCue = c; break; }}
  }}
  if (activeCue && (!NATIVE_CAPTIONS || plate)) {{
    subPill.classList.toggle("dark-ink", plate ? plate.light : BRIGHT_CAPTIONS.some(w => t >= w.s && t < w.e));
    const caption = activeCue.words.length ? activeCue.words.map(w =>
      w.before + (t >= w.s && t < w.e ? '<span class="spoken">' + w.text + '</span>' : w.text)
      + (w.after || "")).join("") : activeCue.html;
    subPill.innerHTML = activeCue.sub2
      ? `<div>${{caption}}</div><span class="sub-secondary">${{activeCue.sub2}}</span>`
      : caption;
    const fadeIn = Math.min(1, (t - activeCue.s) / 0.14);
    const fadeOut = Math.min(1, (activeCue.e - t) / 0.12);
    const phase = Math.max(0, Math.min(fadeIn, fadeOut));
    subPill.style.opacity = (phase * phase * (3 - 2 * phase)).toFixed(3);
  }} else {{
    subPill.style.opacity = "0";
  }}
}};
window.seekTo(0);
</script>
</body>
</html>
"""


def render_taste_canvas_html(kit: StyleKit) -> str:
    """Render a standalone browser-inspectable `extract-taste` design canvas for a StyleKit."""
    root_css = kit.to_css_root_block()
    swatches = []
    for k, v in kit.css_tokens.items():
        if v.startswith("#") or v.startswith("rgba") or v.startswith("linear-gradient"):
            swatches.append(
                f'<div class="swatch"><div class="swatch-chip" style="background:{v};"></div>'
                f'<div class="swatch-meta"><code>--{k}</code><span>{html_lib.escape(v[:40])}</span></div></div>'
            )
    rules_li = "".join(f"<li>{html_lib.escape(r)}</li>" for r in kit.rules)
    avoid_li = "".join(f"<li>{html_lib.escape(a)}</li>" for a in kit.avoid)
    page_bg = "#12141A" if not kit.is_light() else "#EAE5D8"
    page_fg = "#F5F3EE" if not kit.is_light() else "#18191A"
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8" />
<title>AutoMotion Taste Canvas — {html_lib.escape(kit.display_name)}</title>
<style>
{root_css}
  * {{ box-sizing: border-box; margin: 0; padding: 0; }}
  body {{ background: {page_bg}; color: {page_fg}; font-family: var(--ac-font-body); padding: 48px 56px; line-height: 1.5; }}
  header {{ border-bottom: 1px solid var(--ac-border); padding-bottom: 24px; margin-bottom: 36px; }}
  .tag {{ font-family: var(--ac-font-mono); font-size: 12px; letter-spacing: 0.14em; text-transform: uppercase; color: var(--ac-accent); }}
  h1 {{ font-family: var(--ac-font-display); font-size: 42px; margin: 8px 0; }}
  .ref {{ opacity: 0.72; font-size: 14px; }}
  .grid {{ display: grid; grid-template-columns: 1.15fr 1fr; gap: 32px; }}
  .section {{ padding: 24px; border-radius: var(--ac-radius-card); background: var(--ac-surface); border: 1px solid var(--ac-border); box-shadow: var(--ac-shadow); }}
  h2 {{ font-size: 14px; font-family: var(--ac-font-mono); letter-spacing: 0.12em; text-transform: uppercase; color: var(--ac-accent); margin-bottom: 16px; }}
  .swatches {{ display: grid; grid-template-columns: 1fr 1fr; gap: 12px; }}
  .swatch {{ display: flex; align-items: center; gap: 12px; padding: 10px; border-radius: var(--ac-radius-row); background: var(--ac-surface-subtle); border: 1px solid var(--ac-border); }}
  .swatch-chip {{ width: 34px; height: 34px; border-radius: 6px; border: 1px solid var(--ac-border); flex-shrink: 0; }}
  .swatch-meta code {{ display: block; font-size: 11px; font-family: var(--ac-font-mono); }}
  .swatch-meta span {{ font-size: 11px; opacity: 0.7; }}
  ul {{ padding-left: 18px; }}
  li {{ margin-bottom: 8px; font-size: 14px; }}
  pre {{ margin-top: 24px; padding: 18px; border-radius: 8px; background: rgba(0,0,0,0.28); font-family: var(--ac-font-mono); font-size: 12px; overflow-x: auto; color: {page_fg}; }}
</style>
</head>
<body>
  <header>
    <div class="tag">EXTRACT-TASTE CANVAS · {html_lib.escape(kit.kit_id)} · {html_lib.escape(kit.theme_polarity)}</div>
    <h1>{html_lib.escape(kit.display_name)}</h1>
    <div class="ref">Measured Reference: {html_lib.escape(kit.reference_source)} · Recommended Genres: {', '.join(kit.recommended_genres)}</div>
  </header>
  <div class="grid">
    <div class="section">
      <h2>Measured Color & Surface Tokens</h2>
      <div class="swatches">{''.join(swatches)}</div>
      <pre>{html_lib.escape(root_css)}</pre>
    </div>
    <div class="section">
      <h2>Numeric Rules</h2>
      <ul>{rules_li}</ul>
      <h2 style="margin-top:24px;color:var(--ac-danger);">Avoid (Anti-Patterns)</h2>
      <ul>{avoid_li}</ul>
    </div>
  </div>
</body>
</html>
"""


def _find_chromium_executable() -> str | None:
    import os

    candidates: list[str | None] = [
        "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
        str(Path.home() / "Applications/Google Chrome.app/Contents/MacOS/Google Chrome"),
        "/Applications/Chromium.app/Contents/MacOS/Chromium",
        shutil.which("google-chrome"),
        shutil.which("chromium"),
        shutil.which("chromium-browser"),
        shutil.which("chrome"),
        shutil.which("msedge"),
    ]
    for env_key in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA"):
        base = os.environ.get(env_key)
        if base:
            candidates.append(str(Path(base) / "Google" / "Chrome" / "Application" / "chrome.exe"))
            candidates.append(str(Path(base) / "Microsoft" / "Edge" / "Application" / "msedge.exe"))
    for cand in candidates:
        if cand and Path(cand).is_file():
            return str(cand)
    return None


def _chromium_launch_kwargs() -> dict[str, Any]:
    """Build Playwright chromium launch kwargs, preferring packaging_runtime's cross-platform discovery."""
    try:
        from backend.services import packaging_runtime

        kwargs = dict(packaging_runtime.launch_kwargs())
        args = list(kwargs.get("args") or [])
        if "--force-device-scale-factor=1" not in args:
            args.append("--force-device-scale-factor=1")
        kwargs["args"] = args
        return kwargs
    except Exception:  # noqa: BLE001
        exe = _find_chromium_executable()
        kwargs = {
            "headless": True,
            "args": ["--disable-gpu-sandbox", "--no-sandbox", "--force-device-scale-factor=1"],
        }
        if exe:
            kwargs["executable_path"] = exe
        return kwargs


def render_html_to_alpha_mov(
    html_path: Path | str,
    out_mov: Path | str,
    duration_sec: float,
    *,
    width: int = 1280,
    height: int = 720,
    fps: float = 30,
) -> Path | None:
    """Render deterministic HTML/GSAP overlay to RGBA MOV via headless Chromium.

    Gracefully returns `None` when Playwright or Chrome/Chromium is unavailable
    so portable Python builds never crash.
    """
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        logger.warning("Playwright not installed; skipping HTML/GSAP alpha overlay render.")
        return None

    html_file = Path(html_path).resolve()
    out_file = Path(out_mov)
    out_file.parent.mkdir(parents=True, exist_ok=True)
    n_frames = max(1, int(math.ceil(duration_sec * fps)))

    ffmpeg_cmd = [
        get_ffmpeg_path(), "-v", "error", "-y",
        "-f", "image2pipe", "-vcodec", "png", "-r", str(fps), "-i", "-",
        "-c:v", "qtrle", "-pix_fmt", "argb",
        str(out_file),
    ]
    proc = subprocess.Popen(ffmpeg_cmd, stdin=subprocess.PIPE)
    assert proc.stdin is not None

    launch_kwargs = _chromium_launch_kwargs()

    def _close_stdin_safely() -> None:
        try:
            proc.stdin.close()
        except OSError:
            pass

    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(**launch_kwargs)
            page = browser.new_page(viewport={"width": width, "height": height})
            page.goto(html_file.as_uri(), wait_until="load")
            page.evaluate("async () => { await document.fonts.ready; window.fitEditorial?.(); }")
            previous = None
            for i in range(n_frames):
                t = i / fps
                unchanged = page.evaluate("""t => {
                    window.seekTo(t);
                    if (!window.fitEditorial || document.querySelector(".hud-panel,.broll-badge")) return false;
                    const state = Array.from(document.body.children)
                        .filter(el => el.tagName !== "SCRIPT").map(el => el.outerHTML).join("");
                    if (state === window.lastPose) return true;
                    window.lastPose = state;
                    return false;
                }""", t)
                if not unchanged or previous is None:
                    previous = page.screenshot(type="png", omit_background=True)
                proc.stdin.write(previous)
            browser.close()
    except Exception as exc:  # noqa: BLE001
        logger.warning("HTML/GSAP Chromium render failed gracefully: %s", exc)
        _close_stdin_safely()
        proc.wait()
        return None

    _close_stdin_safely()
    if proc.wait() != 0 or not out_file.is_file():
        return None
    return out_file
