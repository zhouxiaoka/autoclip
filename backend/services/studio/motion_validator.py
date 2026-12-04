"""Deterministic 3-level self-healing validator + Visual Restraint Hard Rules for Motion Spec v3.

Runs locally in <150ms with zero extra LLM calls:
  - Visual Restraint: caps cards to 3-5 per 60s clip (scaled by duration), locks one single skin
    per clip, enforces >=1.2s breathing gap between adjacent cards.
  - Level 1: word_id resolution, out-of-bounds clamping, overlap repair, minimum hold enforcement,
    stat_kpi count-up completion guarantee, trend_spark & compare_ab sanitization.
  - Level 2: Dynamic framing.py face avoidance enforcing ``card_top >= face_bottom + 70px``,
    with lower_mid sunk to y=1210 to clear collars cleanly, and faceless center_stage release.
  - Level 3: Frame-0 non-blank check and WCAG 2.1 contrast check (>= 4.5:1) with auto-scrim.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from backend.services.studio.motion_spec_v3 import (
    BUILTIN_CARD_KINDS,
    CardZone,
    CustomScenePayload,
    EditingMotionSpecV3,
    MotionSkin,
    VisualCardSpec,
    WordToken,
)

CANVAS_W = 1080
CANVAS_H = 1920
CHIN_CLEARANCE_PX = 70
COLLAR_BREATH_PX = 38
MAX_BACK_DEPTH_SEC = 4.5
MIN_RESTRAINT_GAP_SEC = 1.2

# Canonical 1080x1920 vertical safe zones: (x, y, width, height)
# lower_mid is sunk to y=1210 (~50px below earlier v0.3/v0.4) to clear shirt collars cleanly.
ZONE_BOXES: dict[CardZone, tuple[int, int, int, int]] = {
    'top_banner': (68, 110, 944, 170),
    'upper_third': (68, 210, 944, 240),
    'center_stage': (68, 660, 944, 340),
    'lower_mid': (68, 1210, 944, 270),
}

DEFAULT_SUBTITLE_BOX: tuple[int, int, int, int] = (56, 1550, 968, 190)
DEFAULT_HEAD_ZONE: tuple[int, int] = (410, 1080)  # fallback only when framing_samples is None


def max_cards_for_duration(duration: float) -> int:
    """Visual Restraint hard cap: never turn a talking-head clip into a PPT slideshow.

    - <= 20s: max 2 cards
    - 21-38s: max 3 cards
    - 39-54s: max 4 cards
    - >= 55s: max 5 cards
    """
    d = max(1.0, float(duration))
    if d <= 20.0:
        return 2
    if d <= 38.0:
        return 3
    if d <= 54.0:
        return 4
    return 5


def dynamic_head_box_for_window(
    framing_samples: list[dict[str, Any]] | None,
    start: float,
    end: float,
    *,
    fallback_head_zone: tuple[int, int] | None = DEFAULT_HEAD_ZONE,
    pad_px: int = 24,
) -> tuple[tuple[int, int, int, int] | None, bool]:
    """Compute union face bounding box on 1080x1920 from real framing.py samples for [start, end]."""
    if framing_samples is None:
        if fallback_head_zone is None:
            return None, False
        return (180, fallback_head_zone[0], 720, max(40, fallback_head_zone[1] - fallback_head_zone[0])), True

    window_samples = [
        s for s in framing_samples
        if float(s.get('t', -1.0)) >= start - 0.35 and float(s.get('t', -1.0)) <= end + 0.35
    ]
    if not window_samples:
        return None, False

    boxes: list[tuple[int, int, int, int]] = []
    for s in window_samples:
        fb = s.get('face_box')
        if fb is not None:
            x, y, w, h = (int(fb[0]), int(fb[1]), int(fb[2]), int(fb[3]))
            if w > 0 and h > 0:
                boxes.append((x, y, w, h))
            continue
        for bucket in ('frontal', 'turned', 'faces'):
            for f in s.get(bucket) or []:
                fx, fy, fw, fh = float(f.get('x', 0)), float(f.get('y', 0)), float(f.get('w', 0)), float(f.get('h', 0))
                if fw <= 0 or fh <= 0:
                    continue
                if fw <= 1.0 and fh <= 1.0:
                    boxes.append((int(fx * CANVAS_W), int(fy * CANVAS_H), int(fw * CANVAS_W), int(fh * CANVAS_H)))
                else:
                    boxes.append((int(fx), int(fy), int(fw), int(fh)))

    if not boxes:
        return None, False

    min_x = max(0, min(b[0] for b in boxes) - pad_px)
    min_y = max(0, min(b[1] for b in boxes) - pad_px)
    max_x = min(CANVAS_W, max(b[0] + b[2] for b in boxes) + pad_px)
    max_y = min(CANVAS_H, max(b[1] + b[3] for b in boxes) + pad_px)
    return (min_x, min_y, max(40, max_x - min_x), max(40, max_y - min_y)), True


@dataclass
class ValidationFinding:
    level: str  # L1 | L2 | L3
    code: str
    target_id: str
    action: str  # repaired | dropped | warning
    detail: str


@dataclass
class ResolvedCard:
    id: str
    kind: str
    skin: MotionSkin
    start: float
    end: float
    zone: CardZone
    top_px: int
    depth_layer: str
    motion_in: str
    motion_out: str
    sfx_in: str
    card_scale: float
    auto_scrim: bool
    count_finish_sec: float | None
    props: dict[str, Any]

    def to_dict(self) -> dict[str, Any]:
        return {
            'id': self.id,
            'kind': self.kind,
            'skin': self.skin,
            'start': round(self.start, 3),
            'end': round(self.end, 3),
            'zone': self.zone,
            'top_px': self.top_px,
            'depth_layer': self.depth_layer,
            'motion_in': self.motion_in,
            'motion_out': self.motion_out,
            'sfx_in': self.sfx_in,
            'card_scale': round(self.card_scale, 3),
            'auto_scrim': self.auto_scrim,
            'count_finish_sec': round(self.count_finish_sec, 3) if self.count_finish_sec is not None else None,
            'props': self.props,
        }


@dataclass
class ResolvedCameraBeat:
    id: str
    start: float
    end: float
    action: str
    target_scale: float
    duration_sec: float
    ease: str

    def to_dict(self) -> dict[str, Any]:
        return {
            'id': self.id,
            'start': round(self.start, 3),
            'end': round(self.end, 3),
            'action': self.action,
            'target_scale': round(self.target_scale, 3),
            'duration_sec': round(self.duration_sec, 3),
            'ease': self.ease,
        }


@dataclass
class ValidationResult:
    ok: bool
    locked_skin: MotionSkin = 'kinetic_frameless'
    cards: list[ResolvedCard] = field(default_factory=list)
    camera_beats: list[ResolvedCameraBeat] = field(default_factory=list)
    sfx_events: list[dict[str, Any]] = field(default_factory=list)
    findings: list[ValidationFinding] = field(default_factory=list)
    frame0_non_blank: bool = True

    def to_payload(self, spec: EditingMotionSpecV3, duration: float) -> dict[str, Any]:
        return {
            'schema_version': spec.schema_version,
            'duration': round(duration, 3),
            'skin': self.locked_skin,
            'style_recipe': spec.style_recipe.model_dump(),
            'cold_open': spec.pacing.cold_open.model_dump(),
            'camera_beats': [b.to_dict() for b in self.camera_beats],
            'cards': [c.to_dict() for c in self.cards],
            'sfx_events': self.sfx_events,
            'validation': {
                'ok': self.ok,
                'locked_skin': self.locked_skin,
                'frame0_non_blank': self.frame0_non_blank,
                'repaired_count': sum(1 for f in self.findings if f.action == 'repaired'),
                'dropped_count': sum(1 for f in self.findings if f.action == 'dropped'),
                'findings': [f.__dict__ for f in self.findings],
            },
        }


def _hex_to_rgb(color: str) -> tuple[float, float, float]:
    raw = str(color or '').strip().lstrip('#')
    if len(raw) == 3:
        raw = ''.join(ch * 2 for ch in raw)
    if len(raw) != 6:
        return (255.0, 255.0, 255.0)
    try:
        return (int(raw[0:2], 16), int(raw[2:4], 16), int(raw[4:6], 16))
    except ValueError:
        return (255.0, 255.0, 255.0)


def _relative_luminance(rgb: tuple[float, float, float]) -> float:
    def _chan(c: float) -> float:
        s = c / 255.0
        return s / 12.92 if s <= 0.03928 else ((s + 0.055) / 1.055) ** 2.4

    r, g, b = rgb
    return 0.2126 * _chan(r) + 0.7152 * _chan(g) + 0.0722 * _chan(b)


def wcag_contrast_ratio(fg_hex: str, bg_hex: str) -> float:
    l1 = _relative_luminance(_hex_to_rgb(fg_hex))
    l2 = _relative_luminance(_hex_to_rgb(bg_hex))
    hi, lo = max(l1, l2), min(l1, l2)
    return (hi + 0.05) / (lo + 0.05)


def _rects_overlap(a: tuple[int, int, int, int], b: tuple[int, int, int, int], pad: int = 12) -> bool:
    ax, ay, aw, ah = a
    bx, by, bw, bh = b
    return not (
        ax + aw + pad <= bx
        or bx + bw + pad <= ax
        or ay + ah + pad <= by
        or by + bh + pad <= ay
    )


def _scaled_box(zone: CardZone, scale: float, *, top_override: int | None = None) -> tuple[int, int, int, int]:
    x, y, w, h = ZONE_BOXES[zone]
    if top_override is not None:
        y = top_override
    nw = int(round(w * scale))
    nh = int(round(h * scale))
    nx = x + (w - nw) // 2
    return (nx, y, nw, nh)


def _clamp_text(text: Any, max_chars: int) -> tuple[str, bool]:
    s = str(text or '').strip()
    if len(s) <= max_chars:
        return s, False
    return s[: max_chars - 1].rstrip() + '…', True


def _resolve_word_time(
    word_id: str | None,
    phrase: str | None,
    fallback_sec: float | None,
    word_map: dict[str, WordToken],
    words: list[WordToken],
    *,
    use_end: bool = False,
) -> tuple[float | None, str]:
    if word_id and word_id in word_map:
        tok = word_map[word_id]
        return (tok.end if use_end else tok.start), 'word_id'

    if phrase:
        needle = phrase.strip().lower()
        for tok in words:
            if needle and needle in tok.text.lower():
                return (tok.end if use_end else tok.start), 'phrase_fallback'

    if fallback_sec is not None:
        return float(fallback_sec), 'explicit_sec'

    return None, 'unresolved'


def _sanitize_props(
    card: VisualCardSpec,
    word_map: dict[str, WordToken],
    start: float,
    end: float,
    findings: list[ValidationFinding],
) -> dict[str, Any]:
    props = dict(card.props or {})
    if card.kind == 'stat_kpi':
        val, cut1 = _clamp_text(props.get('value', ''), 12)
        unit, cut2 = _clamp_text(props.get('unit', ''), 8)
        label, cut3 = _clamp_text(props.get('label', ''), 24)
        if cut1 or cut2 or cut3:
            findings.append(ValidationFinding('L1', 'copy_clamped', card.id, 'repaired', 'Clamped stat_kpi copy'))
        props['value'] = val or '100'
        props['unit'] = unit
        props['label'] = label
        props.setdefault('count_from', 0)
    elif card.kind == 'bullet_list':
        title, cut_t = _clamp_text(props.get('title', ''), 22)
        if cut_t:
            findings.append(ValidationFinding('L1', 'copy_clamped', card.id, 'repaired', 'Clamped bullet_list title'))
        raw_items = list(props.get('items') or [])[:3]
        if len(list(props.get('items') or [])) > 3:
            findings.append(ValidationFinding('L1', 'items_truncated', card.id, 'repaired', 'Truncated bullet_list to max 3 items'))
        clean_items: list[dict[str, Any]] = []
        span = max(0.6, (end - start) * 0.65)
        for idx, item in enumerate(raw_items):
            if isinstance(item, str):
                item_text, item_wid = item, None
            else:
                item_text = str(item.get('text', ''))
                item_wid = item.get('reveal_word_id')
            text_c, cut_i = _clamp_text(item_text, 26)
            if cut_i:
                findings.append(ValidationFinding('L1', 'copy_clamped', card.id, 'repaired', f'Clamped bullet item #{idx + 1}'))
            if item_wid and item_wid in word_map:
                reveal_at = max(start, min(end - 0.5, word_map[item_wid].start))
            else:
                reveal_at = start + (idx * (span / max(1, len(raw_items))))
            clean_items.append({'text': text_c, 'reveal_at': round(reveal_at, 3)})
        props['title'] = title
        props['items'] = clean_items
    elif card.kind == 'keyword_pop':
        text_c, cut_k = _clamp_text(props.get('text', props.get('keyword', '')), 16)
        sub_c, cut_s = _clamp_text(props.get('sub', ''), 22)
        if cut_k or cut_s:
            findings.append(ValidationFinding('L1', 'copy_clamped', card.id, 'repaired', 'Clamped keyword_pop copy'))
        props['text'] = text_c
        if sub_c:
            props['sub'] = sub_c
    elif card.kind == 'trend_spark':
        title, cut_t = _clamp_text(props.get('title', 'GROWTH'), 24)
        metric, cut_m = _clamp_text(props.get('metric', '+10x'), 12)
        raw_pts = props.get('points') or [12, 18, 26, 44, 78, 100]
        pts: list[float] = []
        for v in list(raw_pts)[:8]:
            try:
                pts.append(float(v))
            except (TypeError, ValueError):
                continue
        if len(pts) < 2:
            pts = [10.0, 35.0, 95.0]
            findings.append(ValidationFinding('L1', 'trend_points_defaulted', card.id, 'repaired', 'Defaulted invalid trend_spark points'))
        if cut_t or cut_m:
            findings.append(ValidationFinding('L1', 'copy_clamped', card.id, 'repaired', 'Clamped trend_spark copy'))
        props['title'] = title
        props['metric'] = metric
        props['points'] = pts
        props['start_label'] = _clamp_text(props.get('start_label', ''), 10)[0]
        props['end_label'] = _clamp_text(props.get('end_label', ''), 10)[0]
        props['direction'] = 'down' if pts[-1] < pts[0] else 'up'
    elif card.kind == 'compare_ab':
        kicker, cut_k = _clamp_text(props.get('kicker', 'VS'), 22)
        left = dict(props.get('left') or {})
        right = dict(props.get('right') or {})
        l_lbl, c1 = _clamp_text(left.get('label', 'BEFORE'), 14)
        l_val, c2 = _clamp_text(left.get('value', 'OLD'), 18)
        r_lbl, c3 = _clamp_text(right.get('label', 'AFTER'), 14)
        r_val, c4 = _clamp_text(right.get('value', 'NEW'), 18)
        if cut_k or c1 or c2 or c3 or c4:
            findings.append(ValidationFinding('L1', 'copy_clamped', card.id, 'repaired', 'Clamped compare_ab copy'))
        winner = props.get('winner', 'right')
        if winner not in ('left', 'right'):
            winner = 'right'
        props['kicker'] = kicker
        props['left'] = {'label': l_lbl, 'value': l_val}
        props['right'] = {'label': r_lbl, 'value': r_val}
        props['winner'] = winner
    elif card.kind == 'timeline_steps':
        title, cut_t = _clamp_text(props.get('title', 'TIMELINE'), 22)
        raw_steps = list(props.get('steps') or [])[:4]
        if len(list(props.get('steps') or [])) > 4:
            findings.append(ValidationFinding('L1', 'steps_truncated', card.id, 'repaired', 'Truncated timeline_steps to max 4 nodes'))
        clean_steps: list[dict[str, Any]] = []
        span = max(0.6, (end - start) * 0.65)
        for idx, st in enumerate(raw_steps):
            if isinstance(st, str):
                tag, lbl, wid = f'0{idx + 1}', st, None
            else:
                tag = str(st.get('tag', f'0{idx + 1}'))
                lbl = str(st.get('label', ''))
                wid = st.get('reveal_word_id')
            tag_c, _ = _clamp_text(tag, 10)
            lbl_c, cut_l = _clamp_text(lbl, 16)
            if cut_l:
                findings.append(ValidationFinding('L1', 'copy_clamped', card.id, 'repaired', f'Clamped timeline step #{idx + 1}'))
            if wid and wid in word_map:
                rev = max(start, min(end - 0.5, word_map[wid].start))
            else:
                rev = start + (idx * (span / max(1, len(raw_steps))))
            clean_steps.append({'tag': tag_c, 'label': lbl_c, 'reveal_at': round(rev, 3)})
        if len(clean_steps) < 2:
            clean_steps = [
                {'tag': '01', 'label': 'START', 'reveal_at': round(start, 3)},
                {'tag': '02', 'label': 'NOW', 'reveal_at': round(start + 0.5, 3)},
            ]
        if cut_t:
            findings.append(ValidationFinding('L1', 'copy_clamped', card.id, 'repaired', 'Clamped timeline_steps title'))
        props['title'] = title
        props['steps'] = clean_steps
    elif card.kind == 'quote_callout':
        quote, cut_q = _clamp_text(props.get('quote', ''), 68)
        author, cut_a = _clamp_text(props.get('author', ''), 24)
        source, cut_s = _clamp_text(props.get('source', ''), 22)
        highlight, _ = _clamp_text(props.get('highlight', ''), 26)
        if cut_q or cut_a or cut_s:
            findings.append(ValidationFinding('L1', 'copy_clamped', card.id, 'repaired', 'Clamped quote_callout copy'))
        props['quote'] = quote or 'KEY INSIGHT'
        props['author'] = author
        props['source'] = source
        props['highlight'] = highlight
    elif card.kind == 'chapter_stamp':
        num, cut_n = _clamp_text(props.get('number', '01'), 6)
        title, cut_t = _clamp_text(props.get('title', 'CHAPTER'), 26)
        kicker, cut_k = _clamp_text(props.get('kicker', 'PART'), 18)
        if cut_n or cut_t or cut_k:
            findings.append(ValidationFinding('L1', 'copy_clamped', card.id, 'repaired', 'Clamped chapter_stamp copy'))
        props['number'] = num
        props['title'] = title
        props['kicker'] = kicker
    elif card.kind == 'custom_scene':
        validated_scene = CustomScenePayload.model_validate(props)
        props = validated_scene.model_dump()
    return props


def validate_and_heal_motion_spec(
    spec: EditingMotionSpecV3,
    *,
    words: list[WordToken],
    duration: float,
    head_zone: tuple[int, int] | None = DEFAULT_HEAD_ZONE,
    framing_samples: list[dict[str, Any]] | None = None,
    subtitle_box: tuple[int, int, int, int] = DEFAULT_SUBTITLE_BOX,
    measured_rects: dict[str, tuple[int, int, int, int]] | None = None,
    allowed_card_kinds: frozenset[str] = BUILTIN_CARD_KINDS,
    allow_custom_scene: bool = False,
) -> ValidationResult:
    """Run Visual Restraint + L1 (anchors/timing) -> L2 (dynamic chin +70px) -> L3 (Frame-0/WCAG)."""
    findings: list[ValidationFinding] = []
    word_map = {w.id: w for w in words}
    duration = max(0.5, float(duration))
    locked_skin: MotionSkin = spec.style_recipe.skin
    min_gap_sec = max(MIN_RESTRAINT_GAP_SEC, spec.storytelling.min_gap_ms / 1000.0)
    card_cap = max_cards_for_duration(duration)
    effective_allowed = allowed_card_kinds | ({'custom_scene'} if allow_custom_scene else frozenset())

    # --- L1: Resolve & repair visual cards ---
    prelim_cards: list[tuple[int, ResolvedCard]] = []
    custom_scene_seen = False
    for card in spec.storytelling.cards:
        if card.kind not in effective_allowed:
            findings.append(
                ValidationFinding('L1', 'unsupported_card_kind', card.id, 'dropped', f'Card kind {card.kind!r} not enabled in this build')
            )
            continue
        t0, src0 = _resolve_word_time(card.anchor_word_id, card.anchor_phrase, card.start_sec, word_map, words, use_end=False)
        if t0 is None:
            findings.append(ValidationFinding('L1', 'unresolved_anchor', card.id, 'dropped', f'word_id={card.anchor_word_id!r} not found'))
            continue
        if src0 != 'word_id' and card.anchor_word_id:
            findings.append(ValidationFinding('L1', 'anchor_fallback', card.id, 'repaired', f'Resolved via {src0}'))

        t1, _ = _resolve_word_time(card.end_word_id, None, card.end_sec, word_map, words, use_end=True)
        min_dur = max(1.3, card.min_hold_ms / 1000.0)
        if t1 is None or t1 < t0 + min_dur:
            t1 = t0 + max(min_dur, 2.6)
            findings.append(ValidationFinding('L1', 'min_hold_extended', card.id, 'repaired', f'Extended end to {t1:.2f}s'))

        if t0 >= duration - 0.9:
            findings.append(ValidationFinding('L1', 'out_of_bounds', card.id, 'dropped', f'start {t0:.2f}s exceeds duration {duration:.2f}s'))
            continue
        if t1 > duration - 0.15:
            t1 = duration - 0.15
            findings.append(ValidationFinding('L1', 'end_clamped', card.id, 'repaired', f'Clamped end to {t1:.2f}s'))
        if t1 - t0 < 1.1:
            findings.append(ValidationFinding('L1', 'window_too_short', card.id, 'dropped', f'Remaining window {t1 - t0:.2f}s < 1.1s'))
            continue

        resolved_kind = card.kind
        resolved_depth = card.depth_layer
        try:
            if card.kind == 'custom_scene' and custom_scene_seen:
                raise ValueError('At most 1 custom_scene card allowed per clip')
            props = _sanitize_props(card, word_map, t0, t1, findings)
            if card.kind == 'custom_scene':
                custom_scene_seen = True
                resolved_depth = 'front'
        except Exception as exc:  # noqa: BLE001 — degrade unsafe/extra custom_scene to fallback_card or drop
            fb_kind = (card.props or {}).get('fallback_kind') if isinstance(card.props, dict) else None
            fb_props = (card.props or {}).get('fallback_props') if isinstance(card.props, dict) else None
            if card.kind == 'custom_scene' and fb_kind in BUILTIN_CARD_KINDS and isinstance(fb_props, dict) and fb_props:
                fb_card = card.model_copy(update={'kind': fb_kind, 'props': dict(fb_props), 'depth_layer': 'front'})
                props = _sanitize_props(fb_card, word_map, t0, t1, findings)
                resolved_kind = fb_kind
                resolved_depth = 'front'
                findings.append(
                    ValidationFinding(
                        'L1',
                        'custom_scene_degraded_to_fallback',
                        card.id,
                        'repaired',
                        f'{exc}; degraded to built-in {fb_kind}',
                    )
                )
            else:
                findings.append(ValidationFinding('L1', 'custom_scene_unsafe_dropped', card.id, 'dropped', str(exc)))
                continue
        count_finish: float | None = None
        if resolved_kind in ('stat_kpi', 'trend_spark'):
            count_finish = t0 + min(0.65, (t1 - t0) * 0.35)

        prelim_cards.append((
            card.priority,
            ResolvedCard(
                id=card.id,
                kind=resolved_kind,
                skin=locked_skin,
                start=t0,
                end=t1,
                zone=card.zone,
                top_px=ZONE_BOXES[card.zone][1],
                depth_layer=resolved_depth,
                motion_in=card.motion_in,
                motion_out=card.motion_out,
                sfx_in=card.sfx_in,
                card_scale=card.card_scale,
                auto_scrim=card.auto_scrim,
                count_finish_sec=count_finish,
                props=props,
            ),
        ))

    # Enforce Visual Restraint card cap (keep highest-priority cards up to card_cap)
    if len(prelim_cards) > card_cap:
        prelim_cards.sort(key=lambda pair: (pair[0], pair[1].start))
        kept = prelim_cards[:card_cap]
        for _p, dropped_c in prelim_cards[card_cap:]:
            findings.append(
                ValidationFinding(
                    'L1',
                    'restraint_card_cap',
                    dropped_c.id,
                    'dropped',
                    f'Visual restraint cap: max {card_cap} cards for {duration:.1f}s clip',
                )
            )
        prelim_cards = kept

    # Enforce max_concurrent_cards=1 and strong min_gap >= 1.2s
    prelim_cards.sort(key=lambda pair: (pair[1].start, pair[0]))
    non_overlapping: list[ResolvedCard] = []
    for _prio, rc in prelim_cards:
        if non_overlapping:
            prev = non_overlapping[-1]
            if rc.start < prev.end + min_gap_sec:
                max_prev_end = rc.start - min_gap_sec
                if max_prev_end - prev.start >= 1.2:
                    prev.end = max_prev_end
                    if prev.count_finish_sec is not None:
                        prev.count_finish_sec = min(prev.count_finish_sec, prev.start + (prev.end - prev.start) * 0.35)
                    findings.append(ValidationFinding('L1', 'overlap_trimmed', prev.id, 'repaired', f'Trimmed end to {prev.end:.2f}s for {min_gap_sec:.1f}s gap'))
                else:
                    findings.append(ValidationFinding('L1', 'overlap_dropped', rc.id, 'dropped', f'Overlapped {prev.id} within min_gap {min_gap_sec:.2f}s'))
                    continue
        non_overlapping.append(rc)

    # Cap depth_layer='back' to at most 1 card per clip (and <= 4.5s window) BEFORE face-avoidance.
    back_seen = False
    for rc in non_overlapping:
        if rc.depth_layer == 'back':
            if not back_seen:
                back_seen = True
                if rc.end - rc.start > MAX_BACK_DEPTH_SEC:
                    rc.end = round(rc.start + MAX_BACK_DEPTH_SEC, 3)
                    findings.append(
                        ValidationFinding(
                            'L2',
                            'back_depth_duration_capped',
                            rc.id,
                            'repaired',
                            f'Capped back-layer 3D depth duration to <= {MAX_BACK_DEPTH_SEC:.1f}s (end={rc.end:.2f}s)',
                        )
                    )
            else:
                rc.depth_layer = 'front'
                findings.append(
                    ValidationFinding(
                        'L2',
                        'back_depth_capped',
                        rc.id,
                        'repaired',
                        'At most 1 depth_layer="back" card allowed per clip; demoted to front',
                    )
                )

    # --- L2: Dynamic framing face avoidance + chin clearance >= face_bottom + 70px ---
    geo_cards: list[ResolvedCard] = []
    for rc in non_overlapping:
        head_box, has_face = dynamic_head_box_for_window(
            framing_samples, rc.start, rc.end, fallback_head_zone=head_zone
        )
        if not has_face and rc.zone in ('upper_third', 'lower_mid') and rc.depth_layer != 'back':
            rc.zone = 'center_stage'
            rc.top_px = ZONE_BOXES['center_stage'][1]
            findings.append(
                ValidationFinding('L2', 'faceless_center_released', rc.id, 'repaired', 'No face detected in shot; promoted to center_stage')
            )

        # Anchor depth_layer="back" billboard near actual head_top so hair overlaps lower half cleanly
        if rc.depth_layer == 'back':
            if has_face and head_box is not None:
                crown_y = max(80, head_box[1] - int(head_box[3] * 0.22))
                rc.top_px = max(72, min(290, crown_y - 108))
            else:
                rc.top_px = 240

        # Enforce card_top >= face_bottom + 70px (plus ~38px collar breathing room when bottom space permits)
        if has_face and head_box is not None and rc.depth_layer != 'back' and rc.zone == 'lower_mid':
            face_bottom = head_box[1] + head_box[3]
            card_h = _scaled_box('lower_mid', rc.card_scale)[3]
            max_safe_top = subtitle_box[1] - card_h - 12
            min_top = face_bottom + CHIN_CLEARANCE_PX
            preferred_top = min_top + COLLAR_BREATH_PX if (min_top + COLLAR_BREATH_PX <= max_safe_top) else min_top
            if rc.top_px < preferred_top:
                rc.top_px = min(preferred_top, max(min_top, max_safe_top))
                findings.append(
                    ValidationFinding('L2', 'chin_clearance_enforced', rc.id, 'repaired', f'Adjusted top_px to {rc.top_px} (>= face_bottom {face_bottom} + {CHIN_CLEARANCE_PX}px)')
                )

        rect = (measured_rects or {}).get(rc.id) or _scaled_box(rc.zone, rc.card_scale, top_override=rc.top_px)
        hits_head = head_box is not None and rc.depth_layer != 'back' and _rects_overlap(rect, head_box)
        hits_sub = _rects_overlap(rect, subtitle_box)

        alt_zones: list[CardZone] = (
            ['center_stage', 'lower_mid', 'upper_third', 'top_banner']
            if not has_face
            else ['lower_mid', 'top_banner', 'upper_third']
        )
        if hits_head or hits_sub:
            healed = False
            for candidate_zone in alt_zones:
                if candidate_zone == rc.zone:
                    continue
                cand_top = ZONE_BOXES[candidate_zone][1]
                if has_face and head_box is not None and candidate_zone == 'lower_mid':
                    cand_top = max(cand_top, head_box[1] + head_box[3] + CHIN_CLEARANCE_PX)
                cand_rect = _scaled_box(candidate_zone, min(rc.card_scale, 0.90), top_override=cand_top)
                cand_hits_head = head_box is not None and rc.depth_layer != 'back' and _rects_overlap(cand_rect, head_box)
                if not (cand_hits_head or _rects_overlap(cand_rect, subtitle_box)):
                    old_zone = rc.zone
                    rc.zone = candidate_zone
                    rc.top_px = cand_top
                    rc.card_scale = min(rc.card_scale, 0.90)
                    findings.append(
                        ValidationFinding(
                            'L2',
                            'geometry_collision_relocated',
                            rc.id,
                            'repaired',
                            f'Moved {old_zone} -> {candidate_zone} (top={cand_top}, scale={rc.card_scale}) to clear face/subtitle',
                        )
                    )
                    healed = True
                    break
            if not healed:
                findings.append(
                    ValidationFinding('L2', 'geometry_collision_dropped', rc.id, 'dropped', 'No collision-free safe zone available')
                )
                continue
        geo_cards.append(rc)

    # --- L3: Sanitize CSS color variables (prevent CSS url()/injection), WCAG contrast & Frame-0 guard ---
    safe_color_defaults = {
        'accent_color': '#F59E0B',
        'ink_color': '#FAF8F5',
        'surface_color': '#141416',
        'muted_color': '#A1A1AA',
    }
    for key, fallback_hex in safe_color_defaults.items():
        if key in spec.style_recipe.variables:
            raw_val = str(spec.style_recipe.variables.get(key) or '').strip()
            if not re.fullmatch(r'#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6}|[0-9a-fA-F]{8})', raw_val):
                spec.style_recipe.variables[key] = fallback_hex
                findings.append(
                    ValidationFinding('L3', 'invalid_css_color_sanitized', key, 'repaired', f'Replaced unsafe {key} with {fallback_hex}')
                )
    ink = str(spec.style_recipe.variables.get('ink_color', '#FAF8F5'))
    surface = str(spec.style_recipe.variables.get('surface_color', '#141416'))
    ratio = wcag_contrast_ratio(ink, surface)
    for rc in geo_cards:
        if locked_skin != 'warm_paper_collage' and ratio < 4.5:
            rc.auto_scrim = True
            findings.append(
                ValidationFinding('L3', 'low_contrast_scrim', rc.id, 'repaired', f'WCAG contrast {ratio:.2f} < 4.5; enabled auto_scrim')
            )

    # --- Resolve Camera Beats ---
    resolved_beats: list[ResolvedCameraBeat] = []
    for beat in spec.camera.beats:
        bt0, _ = _resolve_word_time(beat.anchor_word_id, beat.anchor_phrase, beat.start_sec, word_map, words, use_end=False)
        if bt0 is None or bt0 >= duration - 0.3:
            findings.append(ValidationFinding('L1', 'camera_beat_dropped', beat.id, 'dropped', 'Camera beat anchor unresolved or out of bounds'))
            continue
        bt1, _ = _resolve_word_time(beat.hold_until_word_id, None, beat.end_sec, word_map, words, use_end=True)
        if bt1 is None or bt1 <= bt0 + 0.4:
            bt1 = min(duration, bt0 + 2.8)
        resolved_beats.append(
            ResolvedCameraBeat(
                id=beat.id,
                start=bt0,
                end=min(duration, bt1),
                action=beat.action,
                target_scale=beat.target_scale,
                duration_sec=beat.duration_ms / 1000.0,
                ease=beat.ease,
            )
        )
    resolved_beats.sort(key=lambda b: b.start)

    # --- Build SFX Event List ---
    sfx_events: list[dict[str, Any]] = []
    gain_db = spec.style_recipe.rhythm_profile.sfx_gain_db
    if spec.pacing.cold_open.enabled and spec.pacing.cold_open.sfx != 'none':
        sfx_events.append({'t': 0.05, 'sfx': spec.pacing.cold_open.sfx, 'gain_db': gain_db, 'source': 'cold_open'})
    for rc in geo_cards:
        if rc.sfx_in != 'none':
            sfx_events.append({'t': round(rc.start, 3), 'sfx': rc.sfx_in, 'gain_db': gain_db, 'source': rc.id})

    frame0_non_blank = bool(
        spec.pacing.cold_open.enabled
        or any(c.start <= 0.25 for c in geo_cards)
        or len(words) > 0
    )
    if not frame0_non_blank:
        findings.append(ValidationFinding('L3', 'frame0_blank_risk', 'frame0', 'warning', 'No hook/card/caption active at Frame 0'))

    return ValidationResult(
        ok=True,
        locked_skin=locked_skin,
        cards=geo_cards,
        camera_beats=resolved_beats,
        sfx_events=sfx_events,
        findings=findings,
        frame0_non_blank=frame0_non_blank,
    )
