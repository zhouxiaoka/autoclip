"""Inner-Loop Surgical Patch Compiler & Clean Drop Policy (`max_rounds = 2`) for AutoMotion v8."""
from __future__ import annotations

import re
from typing import TYPE_CHECKING

from backend.services.studio.automotion.contracts import (
    DiagnosticPatchSpec,
    ViolationItem,
)

if TYPE_CHECKING:
    from backend.services.studio.automotion.contracts import (
        ArtDirectionSpec,
        CognitiveCue,
    )

MAX_REPAIR_ROUNDS = 2
MIN_TOTAL_SCORE_PASS = 8.5
MIN_DIMENSION_SCORE_PASS = 7.5

RUBRIC_WEIGHTS: dict[str, float] = {
    "delta_i_clarity": 0.25,
    "footage_art_harmony": 0.20,
    "typographic_hierarchy": 0.20,
    "anti_slop_craft": 0.20,
    "viewer_stage_comfort": 0.15,
}


def compute_weighted_rubric_score(dimension_scores: dict[str, float]) -> float:
    """Compute weighted Tier-3 VLM Art Critic total score across the 5 canonical dimensions."""
    if not dimension_scores:
        return 0.0
    total_w = 0.0
    acc = 0.0
    for dim, weight in RUBRIC_WEIGHTS.items():
        if dim in dimension_scores:
            acc += float(dimension_scores[dim]) * weight
            total_w += weight
    if total_w <= 0.0:
        vals = [float(v) for v in dimension_scores.values()]
        return round(sum(vals) / len(vals), 2)
    return round(acc / total_w, 2)


def is_gate_approved(
    hard_violations: list[ViolationItem],
    dimension_scores: dict[str, float],
    total_score: float,
) -> bool:
    """Pass requires zero hard violations, weighted average >= 8.5, and every rubric dimension >= 7.5."""
    if hard_violations:
        return False
    if total_score < MIN_TOTAL_SCORE_PASS:
        return False
    if not dimension_scores:
        return False
    for dim in RUBRIC_WEIGHTS:
        if float(dimension_scores.get(dim, 0.0)) < MIN_DIMENSION_SCORE_PASS:
            return False
    return all(float(val) >= MIN_DIMENSION_SCORE_PASS for val in dimension_scores.values())


def should_clean_drop(patch: DiagnosticPatchSpec, *, max_rounds: int = MAX_REPAIR_ROUNDS) -> bool:
    """Enforce Clean Drop Policy when a cue remains unapproved after `max_rounds` surgical repair attempts."""
    if patch.approved:
        return False
    return int(patch.round_index) >= int(max_rounds)


def _format_violation_directive(
    v: ViolationItem,
    *,
    art_direction: ArtDirectionSpec | None = None,
) -> str:
    """Format a single Tier 1/2/3 ViolationItem into a pixel- and selector-exact surgical directive."""
    sel_txt = f"selector `{v.selector}`" if v.selector else "root stage"
    metrics = v.metrics or {}
    dx = metrics.get("overflow_dx") or metrics.get("dx")
    dy = metrics.get("overflow_dy") or metrics.get("dy")
    offset_parts: list[str] = []
    if dx is not None and abs(float(dx)) > 0.01:
        shift_x = -round(float(dx), 1)
        offset_parts.append(f"overflow_dx={float(dx):+.1f}px -> shift x by {shift_x:+.1f}px")
    if dy is not None and abs(float(dy)) > 0.01:
        shift_y = -round(float(dy), 1)
        offset_parts.append(f"overflow_dy={float(dy):+.1f}px -> shift y by {shift_y:+.1f}px")
    if "font_size_px" in metrics and "required_font_px" in metrics:
        offset_parts.append(
            f"fontSize={metrics['font_size_px']:.1f}px < floor {metrics['required_font_px']:.1f}px"
        )
    if "contrast_ratio" in metrics:
        offset_parts.append(f"contrast={metrics['contrast_ratio']:.2f}:1 (< 4.5:1)")
    if "iou" in metrics and float(metrics["iou"]) > 0.0:
        offset_parts.append(f"face_IoU={metrics['iou']:.3f} (must be 0.000)")

    palette_note = ""
    if art_direction is not None and (
        "PALETTE" in v.code
        or "HARMONY" in v.code
        or "CONTRAST" in v.code
        or "SLOP" in v.code
    ):
        palette_note = (
            f" Enforce bespoke palette: surface_bg={art_direction.surface_bg_hex}, "
            f"ink_primary={art_direction.ink_primary_hex}, accent={art_direction.accent_hex}."
        )

    metrics_clause = f" [{'; '.join(offset_parts)}]" if offset_parts else ""
    hint_clause = f" Fix: {v.deterministic_hint}" if v.deterministic_hint else ""
    return f"- [{v.tier}:{v.code}] on {sel_txt}:{metrics_clause} {v.message}.{hint_clause}{palette_note}".strip()


def compile_diagnostic_patch(
    *,
    cue_id: str,
    round_index: int,
    hard_violations: list[ViolationItem],
    dimension_scores: dict[str, float] | None = None,
    total_score: float | None = None,
    art_direction: ArtDirectionSpec | None = None,
    cue: CognitiveCue | None = None,
    max_rounds: int = MAX_REPAIR_ROUNDS,
) -> DiagnosticPatchSpec:
    """Compile Tier 1/2/3 findings into a structured `DiagnosticPatchSpec` enforcing `max_rounds = 2` -> Clean Drop."""
    scores = dict(dimension_scores or {})
    computed_total = (
        round(float(total_score), 2)
        if total_score is not None
        else compute_weighted_rubric_score(scores)
    )
    all_violations = list(hard_violations)

    # Synthesize Tier-3 rubric violations if no Tier-1/2 hard blocker masked them
    if scores:
        for dim, val in scores.items():
            fval = float(val)
            if fval < MIN_DIMENSION_SCORE_PASS and not any(
                v.tier == "tier3_vlm" and dim.upper() in v.code for v in all_violations
            ):
                hint = _tier3_dimension_hint(dim, fval, art_direction=art_direction, cue=cue)
                all_violations.append(
                    ViolationItem(
                        tier="tier3_vlm",
                        code=f"TIER3_{dim.upper()}_SHORTFALL",
                        selector="#stage",
                        message=f"Rubric dimension '{dim}' scored {fval:.2f}/10 (< {MIN_DIMENSION_SCORE_PASS})",
                        deterministic_hint=hint,
                        metrics={"dimension_score": round(fval, 2), "min_required": MIN_DIMENSION_SCORE_PASS},
                    )
                )
        if computed_total < MIN_TOTAL_SCORE_PASS and not any(v.tier == "tier3_vlm" for v in all_violations):
            weakest_dim = min(scores, key=lambda k: float(scores[k]))
            hint = _tier3_dimension_hint(
                weakest_dim, float(scores[weakest_dim]), art_direction=art_direction, cue=cue
            )
            all_violations.append(
                ViolationItem(
                    tier="tier3_vlm",
                    code="TIER3_WEIGHTED_TOTAL_SHORTFALL",
                    selector="#stage",
                    message=f"Weighted VLM rubric average {computed_total:.2f}/10 < {MIN_TOTAL_SCORE_PASS}",
                    deterministic_hint=hint,
                    metrics={"total_score": computed_total, "min_required": MIN_TOTAL_SCORE_PASS},
                )
            )

    approved = is_gate_approved(all_violations, scores, computed_total)
    if approved:
        return DiagnosticPatchSpec(
            cue_id=cue_id,
            round_index=int(round_index),
            approved=True,
            total_score=computed_total,
            dimension_scores=scores,
            hard_violations=[],
            surgical_directive="",
        )

    if int(round_index) >= int(max_rounds):
        lines = [
            f"CLEAN_DROP: Cue `{cue_id}` exhausted max_rounds={max_rounds} (round_index={round_index}, score={computed_total:.2f}/10).",
            "Policy: Drop defective overlay cleanly and preserve unadorned viewer portrait footage.",
        ]
        for v in all_violations[:8]:
            lines.append(_format_violation_directive(v, art_direction=art_direction))
        return DiagnosticPatchSpec(
            cue_id=cue_id,
            round_index=int(round_index),
            approved=False,
            total_score=computed_total,
            dimension_scores=scores,
            hard_violations=all_violations,
            surgical_directive="\n".join(lines),
        )

    header = (
        f"SURGICAL_PATCH (Repair Round {int(round_index) + 1}/{max_rounds} for `{cue_id}`, "
        f"current_score={computed_total:.2f}/10): Preserve working structure; apply ONLY targeted fixes below:"
    )
    directives = [header] + [
        _format_violation_directive(v, art_direction=art_direction) for v in all_violations[:10]
    ]
    return DiagnosticPatchSpec(
        cue_id=cue_id,
        round_index=int(round_index),
        approved=False,
        total_score=computed_total,
        dimension_scores=scores,
        hard_violations=all_violations,
        surgical_directive="\n".join(directives),
    )


def _tier3_dimension_hint(
    dimension: str,
    score: float,
    *,
    art_direction: ArtDirectionSpec | None = None,
    cue: CognitiveCue | None = None,
) -> str:
    bg = art_direction.surface_bg_hex if art_direction else "#171513"
    ink = art_direction.ink_primary_hex if art_direction else "#F4EFE6"
    acc = art_direction.accent_hex if art_direction else "#C84B31"
    if dimension == "footage_art_harmony":
        return (
            f"Align surface palette with speaker lighting: set background-color to {bg}, "
            f"primary ink to {ink}, and single editorial accent to {acc}."
        )
    if dimension == "typographic_hierarchy":
        min_h = 42 if (cue is None or cue.stage_mode == "split_stage") else 34
        return (
            f"Strengthen dual-voice register contrast: primary editorial headline >= {min_h}px, "
            "data numerals in tabular condensed font, body/tick labels >= 18px."
        )
    if dimension == "anti_slop_craft":
        return (
            "Remove nested rounded SaaS boxes, pills, and decorative badges; use 1px hairline rules "
            "and generous editorial whitespace."
        )
    if dimension == "viewer_stage_comfort":
        return (
            "Clear speaker face box (IoU == 0) and keep overlay bottom <= 1372px (>= 20px above lifted 68px Golden-Band captions)."
        )
    return (
        "Foreground the concrete structural Delta-I diagram/comparison instead of repeating spoken subtitle text."
    )


def apply_deterministic_html_patch(
    html_code: str,
    patch: DiagnosticPatchSpec,
    *,
    art_direction: ArtDirectionSpec | None = None,
    stage_mode: str = "split_stage",
) -> str:
    """Apply deterministic surgical CSS/SVG/HTML micro-repairs guided by `DiagnosticPatchSpec`."""
    if patch.approved or not html_code:
        return html_code

    repaired = html_code
    bg_hex = art_direction.surface_bg_hex if art_direction else "#171513"
    ink_hex = art_direction.ink_primary_hex if art_direction else "#F4EFE6"
    acc_hex = art_direction.accent_hex if art_direction else "#C84B31"
    codes = {v.code for v in patch.hard_violations}

    # 1. Tier-1 surgical sanitizations
    if "TIER1_FETURBULENCE" in codes:
        repaired = re.sub(r"<feTurbulence\b[^>]*/?>", "", repaired, flags=re.IGNORECASE)
        repaired = re.sub(
            r"<feTurbulence\b[^>]*>.*?</feTurbulence>",
            "",
            repaired,
            flags=re.IGNORECASE | re.DOTALL,
        )

    if "TIER1_UNICODE_EMOJI" in codes:
        repaired = re.sub(
            r"[\U0001F300-\U0001FAFF\U0001F600-\U0001F64F\U0001F1E6-\U0001F1FF\u2600-\u27BF\uFE0F]",
            "",
            repaired,
        )

    if "TIER1_BANNED_SAAS_PALETTE" in codes or "TIER3_FOOTAGE_ART_HARMONY_SHORTFALL" in codes:
        repaired = re.sub(r"#(?:11161f|08101d|0f172a)\b", bg_hex, repaired, flags=re.IGNORECASE)
        repaired = re.sub(r"#38bdf8\b", acc_hex, repaired, flags=re.IGNORECASE)
        repaired = re.sub(r"rgb\(\s*17\s*,\s*22\s*,\s*31\s*\)", bg_hex, repaired, flags=re.IGNORECASE)
        repaired = re.sub(r"rgb\(\s*56\s*,\s*189\s*,\s*248\s*\)", acc_hex, repaired, flags=re.IGNORECASE)

    if "TIER1_FAKE_DECORATIVE_LABEL" in codes:
        repaired = re.sub(
            r">\s*(?:FIG\.?\s*0?\d+|CLIPPING|SEQ\.?\s*0?\d*|QUOTE)\s*<",
            "><",
            repaired,
            flags=re.IGNORECASE,
        )

    if "TIER1_POETIC_PPT_CLUTTER" in codes or "TIER2_POETIC_PPT_CLUTTER" in codes:
        repaired = re.sub(
            r"(?:(?<![\d.%])0[1-9](?![\d.%])|\b(?:STAGE|STEP|KEY\s+FINDING|KEY\s+TAKEAWAY|MECHANISM|BENCHMARK)\b"
            r"|核心机制|深层机制|机制拆解|对照基准|传导节点|核心跃迁|核心结论|认知转向|内在主体边界)",
            "",
            repaired,
            flags=re.IGNORECASE,
        )

    if "TIER1_PIP_PLACEHOLDER" in codes:
        repaired = re.sub(
            r'<[a-z0-9]+\b[^>]*class="[^"]*\bpip-zone\b[^"]*"[^>]*>.*?</[a-z0-9]+>',
            "",
            repaired,
            flags=re.IGNORECASE | re.DOTALL,
        )
        repaired = re.sub(r"\bpip-zone\b", "editorial-clean", repaired, flags=re.IGNORECASE)

    if "TIER1_EXTERNAL_URL" in codes:
        repaired = re.sub(r"@import\s+[^;]+;", "", repaired, flags=re.IGNORECASE)
        repaired = re.sub(r"https?://[^\s\"')>]+", "about:blank", repaired, flags=re.IGNORECASE)

    if "TIER1_NONDETERMINISTIC_JS" in codes:
        repaired = re.sub(r"\bMath\.random\s*\(\s*\)", "0.5", repaired)
        repaired = re.sub(r"\b(?:Date|performance)\.now\s*\(\s*\)", "0", repaired)

    # 2. Tier-2 surgical CSS/SVG injections
    injected_css: list[str] = []
    for v in patch.hard_violations:
        m = v.metrics or {}
        if v.code == "TIER2_SVG_VIEWBOX_MISMATCH" and "css_width" in m and "css_height" in m:
            cw, ch = int(round(m["css_width"])), int(round(m["css_height"]))
            repaired = re.sub(
                r'viewBox="[^"]+"',
                f'viewBox="0 0 {cw} {ch}"',
                repaired,
                count=1,
            )
        elif v.code == "TIER2_UNHALOED_LINE_CROSSING":
            sel = v.selector or "svg text"
            injected_css.append(
                f"{sel}, svg text {{ paint-order: stroke fill !important; stroke: {bg_hex} !important; "
                "stroke-width: 7px !important; stroke-linejoin: round !important; }"
            )
        elif v.code == "TIER2_FONT_SIZE_FLOOR":
            req_px = int(round(m.get("required_font_px", 42 if stage_mode == "split_stage" else 34)))
            sel = v.selector or ("h1, .headline, .mast-h1" if req_px >= 34 else "body, svg text, span, div")
            injected_css.append(f"{sel} {{ font-size: {req_px}px !important; }}")
        elif v.code == "TIER2_PIXEL_CONTRAST_LOW":
            sel = v.selector or "svg text, h1, h2, p, span"
            injected_css.append(
                f"{sel} {{ color: {ink_hex} !important; fill: {ink_hex} !important; "
                f"paint-order: stroke fill !important; stroke: {bg_hex} !important; stroke-width: 6px !important; }}"
            )
        elif v.code == "TIER2_CANVAS_CLIPPING":
            dx = float(m.get("overflow_dx", 0.0))
            dy = float(m.get("overflow_dy", 0.0))
            sel = v.selector
            if sel and sel.startswith("#"):
                el_id = re.escape(sel[1:])
                # If SVG <text id="..."> overflows right, switch text-anchor to end and shift x inward
                if dx > 0:
                    def _shift_svg_x(match: re.Match[str]) -> str:
                        tag = match.group(0)
                        xm = re.search(r'\bx="([-\d.]+)"', tag)
                        if xm:
                            new_x = float(xm.group(1)) - (dx + 10.0)
                            tag = tag[: xm.start()] + f'x="{new_x:.1f}"' + tag[xm.end() :]
                        if "text-anchor" in tag:
                            tag = re.sub(r'text-anchor="[^"]+"', 'text-anchor="end"', tag)
                        elif tag.lower().startswith("<text"):
                            tag = tag[:-1] + ' text-anchor="end">'
                        return tag

                    repaired = re.sub(rf'<text\b[^>]*\bid="{el_id}"[^>]*>', _shift_svg_x, repaired, count=1)
                injected_css.append(
                    f"{sel} {{ transform: translate({-dx - (8.0 if dx > 0 else -8.0 if dx < 0 else 0.0):.1f}px, "
                    f"{-dy - (8.0 if dy > 0 else -8.0 if dy < 0 else 0.0):.1f}px) !important; max-width: 96% !important; }}"
                )
        elif v.code in {"TIER2_FACE_COLLISION", "TIER2_SUBTITLE_COLLISION"}:
            sel = v.selector or "#callout, .callout, .ed-strap, #strap"
            prefer_top = float(m.get("prefer_top_y", 84.0))
            injected_css.append(
                f"{sel} {{ top: {prefer_top:.0f}px !important; bottom: auto !important; max-height: 360px !important; }}"
            )

    if injected_css:
        patch_block = "<style id=\"ac-surgical-patch\">\n" + "\n".join(injected_css) + "\n</style>"
        if "</head>" in repaired:
            repaired = repaired.replace("</head>", f"{patch_block}</head>", 1)
        else:
            repaired = patch_block + repaired

    return repaired
