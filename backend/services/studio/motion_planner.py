"""MotionPlanner — LLM-driven director for Editing & Motion Spec v3 with 100% silent fallback.

Constraints enforced by design:
  - Gated behind ``studio_motion_spec_v3`` (default False, forced False in safe mode).
  - LLM NEVER writes HTML/CSS/JS or pixel coordinates; it outputs only compact JSON validated
    by ``EditingMotionSpecV3`` (Pydantic v2) and healed by ``validate_and_heal_motion_spec``.
  - Visual Restraint Hard Rules baked into both the prompt and the post-validation gate:
    max 3-5 cards per 60s, single skin locked per clip, >= 1.2s gap between cards.
  - Any LLM/network/parse/validation exception degrades silently (returns ``None``) so callers
    seamlessly fall back to the existing v1.6.x pipeline with zero user-facing disruption.
"""
from __future__ import annotations

import json
import logging
import re
from typing import Any, Callable

from backend.services.studio.motion_spec_v3 import (
    EditingMotionSpecV3,
    MotionSkin,
    WordToken,
    custom_scene_v1_enabled,
    motion_spec_v3_enabled,
)
from backend.services.studio.motion_validator import (
    max_cards_for_duration,
    validate_and_heal_motion_spec,
)

logger = logging.getLogger(__name__)

LlmCallable = Callable[[str, str], str]

_SYSTEM_PROMPT = """You are AutoClip's Motion Director. Given a word-timed transcript, output ONE strict JSON object matching EditingMotionSpecV3.
RULES (NON-NEGOTIABLE):
1. Return ONLY raw JSON (no markdown fences, no commentary). NEVER add extra keys outside the exact schema below (strict extra='forbid').
2. Exact top-level keys allowed: "style_recipe", "storytelling", "camera".
   - style_recipe keys allowed: "skin" (MUST be "{skin}"), "template_id".
   - storytelling keys allowed: "cards" (array of at most {max_cards} cards for this {duration:.1f}s clip, >= 1.2s gap between cards). Never turn a talking-head video into a PPT slideshow.
   - Each card object keys allowed: "id", "kind", "anchor_word_id", "end_word_id", "zone", "depth_layer", "motion_in", "props".
     * kind: ONE OF "stat_kpi", "bullet_list", "keyword_pop", "trend_spark", "compare_ab", "timeline_steps", "quote_callout", "chapter_stamp"
     * zone: ONE OF "top_banner", "upper_third", "lower_mid", "center_stage" (use "lower_mid" for front cards, "upper_third" for depth_layer="back" keyword_pop)
     * depth_layer: "front" or "back" (use "back" for AT MOST 1 keyword_pop punchline card, duration <= 4.5s)
     * motion_in: ONE OF "rule_draw", "clip_wipe", "svg_stroke_draw", "slam_spring", "counter_roll", "stagger_cascade"
   - camera keys allowed: "beats" (array of 0-3 beats). Each beat keys allowed: "id", "anchor_word_id", "action", "target_scale".
     * action: ONE OF "punch_in", "slow_creep", "hold", "reset" (target_scale between 1.0 and 1.18).
3. Every anchor_word_id and end_word_id MUST be an exact word id from the transcript (e.g. "w_005").
4. Keep copy punchy and in the SAME language as the transcript:
   - stat_kpi props: {{"value": "50", "unit": "YRS", "label": "SHORT LABEL", "count_from": 0}} (keep label <= 18 English chars or <= 8 Chinese chars to prevent truncation)
   - bullet_list props: {{"title": "SHORT TITLE", "items": [{{"text": "...", "reveal_word_id": "w_010"}}]}} (max 3 items)
   - keyword_pop props: {{"text": "1-2 SHORT WORDS", "sub": "SHORT KICKER"}} (for depth_layer="back" keep text <= 12 Latin chars or <= 5 CJK chars so it stays single-line above the hair; for front CJK keep text <= 6 chars, sub <= 8 chars)
   - trend_spark props: {{"title": "SHORT TITLE", "metric": "+10x", "points": [10, 22, 48, 100], "start_label": "2020", "end_label": "2025"}}
   - compare_ab props: {{"kicker": "VS", "left": {{"label": "OLD", "value": "..."}}, "right": {{"label": "NEW", "value": "..."}}, "winner": "right"}} (for CJK keep values <= 8 chars)
   - timeline_steps props: {{"title": "TIMELINE", "steps": [{{"tag": "2009", "label": "NEURIPS"}}, {{"tag": "2025", "label": "SCALE"}}]}} (2-4 nodes; for CJK keep labels <= 8 chars)
   - quote_callout props: {{"quote": "SHORT QUOTE", "highlight": "KEY PHRASE", "author": "NAME", "source": "EVENT"}}
   - chapter_stamp props: {{"number": "01", "kicker": "PART ONE", "title": "THE REAL SHIFT"}}
5. EXACT JSON SHAPE EXAMPLE:
{{"style_recipe":{{"skin":"{skin}"}},"storytelling":{{"cards":[{{"id":"c1","kind":"stat_kpi","anchor_word_id":"w_002","end_word_id":"w_012","zone":"lower_mid","depth_layer":"front","motion_in":"counter_roll","props":{{"value":"50","unit":"YRS","label":"NEURAL NETS WIN","count_from":0}}}},{{"id":"c2","kind":"keyword_pop","anchor_word_id":"w_040","end_word_id":"w_048","zone":"upper_third","depth_layer":"back","motion_in":"slam_spring","props":{{"text":"PLOT TWIST","sub":"PUNCHLINE"}}}}]}},"camera":{{"beats":[{{"id":"b1","anchor_word_id":"w_040","action":"punch_in","target_scale":1.1}}]}}}}
"""

_CUSTOM_SCENE_PROMPT_ADDENDUM = """
6. OPTIONAL GENERATIVE MICRO-SCENE (at most 1 per clip, counted within max_cards):
   If ONE key moment benefits from a bespoke diagram/metaphor (e.g. neural network nodes, feedback loop, funnel), you may emit ONE card with kind="custom_scene", zone="lower_mid", depth_layer="front":
   - props MUST have:
     * "markup": ONE pure declarative <svg viewBox="0 0 944 260">...</svg> (NO <script>, NO on* attrs, NO <foreignObject>, NO external URLs, total <= 16 KB).
       Layout hygiene: keep >= 14px clear gap between any <text> label and adjacent circles/nodes/lines (never let text touch dots or strokes). For CJK labels use font-family="Noto Sans SC, PingFang SC, sans-serif" and <= 8 CJK chars per label.
     * "css_scoped": scoped CSS using ONLY var(--ac-accent), var(--ac-ink), var(--ac-surface) and paused @keyframes scrubbed via:
       animation: myAnim 2.0s cubic-bezier(0.16,1,0.3,1) both; animation-play-state: paused; animation-delay: calc(var(--ac-t, 0) * -1s);
     * "fallback_kind": one of the 8 built-in kinds (e.g. "stat_kpi" or "keyword_pop")
     * "fallback_props": valid props for fallback_kind in case pixel QC degrades the custom_scene.
"""

_ALLOWED_CARD_KEYS = {
    'id', 'kind', 'anchor_word_id', 'anchor_phrase', 'end_word_id',
    'start_sec', 'end_sec', 'min_hold_ms', 'zone', 'depth_layer',
    'priority', 'motion_in', 'motion_out', 'sfx_in', 'props',
}
_ALLOWED_BEAT_KEYS = {
    'id', 'anchor_word_id', 'anchor_phrase', 'hold_until_word_id',
    'start_sec', 'end_sec', 'action', 'target_scale', 'duration_ms', 'ease',
}
_ALLOWED_RECIPE_KEYS = {'template_id', 'skin', 'variables', 'rhythm_profile'}
_CAMERA_ACTION_ALIASES = {
    'push_in': 'punch_in',
    'snap_punch': 'punch_in',
    'zoom_in': 'punch_in',
    'slow_push': 'slow_creep',
    'creep': 'slow_creep',
    'drift': 'slow_creep',
    'pull_back': 'reset',
    'zoom_out': 'reset',
}


def _normalize_llm_spec(
    raw: dict[str, Any],
    *,
    preferred_skin: MotionSkin,
    template_id: str,
    brand_kit: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Normalize minor LLM schema key drift (Qwen/DeepSeek/Gemini) before strict Pydantic validation."""
    out: dict[str, Any] = {}
    if 'schema_version' in raw and raw['schema_version'] == '3.0':
        out['schema_version'] = '3.0'

    recipe_in = raw.get('style_recipe') if isinstance(raw.get('style_recipe'), dict) else {}
    recipe: dict[str, Any] = {k: v for k, v in recipe_in.items() if k in _ALLOWED_RECIPE_KEYS}
    recipe['skin'] = preferred_skin
    recipe.setdefault('template_id', template_id)
    if brand_kit:
        merged_vars = dict(recipe.get('variables') or {})
        for k in ('accent_color', 'ink_color', 'surface_color', 'font_scale', 'depth_enabled'):
            if k in brand_kit and brand_kit[k] is not None:
                merged_vars[k] = brand_kit[k]
        recipe['variables'] = merged_vars
    out['style_recipe'] = recipe

    if isinstance(raw.get('pacing'), dict):
        out['pacing'] = raw['pacing']

    # Storytelling: accept storytelling.cards OR top-level cards / visual_cards
    story_in = raw.get('storytelling') if isinstance(raw.get('storytelling'), dict) else {}
    raw_cards = story_in.get('cards')
    if not isinstance(raw_cards, list):
        raw_cards = raw.get('cards') if isinstance(raw.get('cards'), list) else raw.get('visual_cards')
    clean_cards: list[dict[str, Any]] = []
    if isinstance(raw_cards, list):
        for c in raw_cards:
            if not isinstance(c, dict):
                continue
            card = {k: v for k, v in c.items() if k in _ALLOWED_CARD_KEYS}
            if 'id' in card and 'kind' in card:
                clean_cards.append(card)
    out['storytelling'] = {'cards': clean_cards}

    # Camera: accept camera.beats OR top-level camera_beats
    cam_in = raw.get('camera') if isinstance(raw.get('camera'), dict) else {}
    raw_beats = cam_in.get('beats')
    if not isinstance(raw_beats, list):
        raw_beats = raw.get('camera_beats')
    clean_beats: list[dict[str, Any]] = []
    if isinstance(raw_beats, list):
        for b in raw_beats:
            if not isinstance(b, dict):
                continue
            beat = {k: v for k, v in b.items() if k in _ALLOWED_BEAT_KEYS}
            raw_action = str(beat.get('action') or b.get('move') or 'punch_in').strip().lower()
            if raw_action in ('punch_in', 'slow_creep', 'hold', 'reset'):
                beat['action'] = raw_action
            elif raw_action in _CAMERA_ACTION_ALIASES:
                beat['action'] = _CAMERA_ACTION_ALIASES[raw_action]
            elif 'drift' in raw_action or 'creep' in raw_action:
                beat['action'] = 'slow_creep'
            else:
                beat['action'] = 'punch_in'
            if 'target_scale' in beat:
                try:
                    beat['target_scale'] = max(1.0, min(1.25, float(beat['target_scale'])))
                except (TypeError, ValueError):
                    beat['target_scale'] = 1.08
            if 'id' in beat:
                clean_beats.append(beat)
    out['camera'] = {'beats': clean_beats}
    return out


def _strip_json_fences(raw: str) -> str:
    text = str(raw or '').strip()
    m = re.search(r'```(?:json)?\s*([\s\S]*?)```', text)
    if m:
        return m.group(1).strip()
    start = text.find('{')
    end = text.rfind('}')
    if start != -1 and end > start:
        return text[start : end + 1]
    return text


def _format_transcript_for_prompt(words: list[WordToken], max_tokens: int = 240) -> str:
    clipped = words[:max_tokens]
    return ' '.join(f'[{w.id}@{w.start:.1f}s]{w.text}' for w in clipped)


def _default_llm_call(system_prompt: str, user_prompt: str) -> str:
    """Invoke AutoClip's configured LLM router lazily when no test stub is injected."""
    from backend.utils.llm_client import LLMClient

    client = LLMClient()
    return client.call_with_retry(f'{system_prompt}\n\n{user_prompt}')


def plan_motion_spec_v3(
    words: list[WordToken],
    *,
    duration: float,
    features: dict[str, Any] | None = None,
    template_id: str = 'kinetic_slam_pro',
    preferred_skin: MotionSkin = 'kinetic_frameless',
    brand_kit: dict[str, Any] | None = None,
    framing_samples: list[dict[str, Any]] | None = None,
    llm_call: LlmCallable | None = None,
) -> dict[str, Any] | None:
    """Plan, validate, and heal an Editing & Motion Spec v3 payload.

    Returns ``None`` (100% silent degradation) if:
      - ``studio_motion_spec_v3`` flag is disabled or ``autoclip_safe_mode`` is on;
      - ``words`` is empty or duration is too short (< 4s);
      - the LLM call fails, times out, or returns unparseable / schema-invalid JSON.
    """
    if not motion_spec_v3_enabled(features):
        return None
    if not words or duration < 4.0:
        return None

    max_cards = max_cards_for_duration(duration)
    allow_custom = custom_scene_v1_enabled(features)
    sys_prompt = _SYSTEM_PROMPT.format(max_cards=max_cards, duration=duration, skin=preferred_skin)
    if allow_custom:
        sys_prompt = sys_prompt + _CUSTOM_SCENE_PROMPT_ADDENDUM
    user_prompt = (
        f'Clip duration: {duration:.1f}s | Template: {template_id} | Locked skin: {preferred_skin}\n'
        f'Word-timed transcript:\n{_format_transcript_for_prompt(words)}\n\n'
        'Output the EditingMotionSpecV3 JSON now.'
    )

    caller = llm_call or _default_llm_call
    try:
        raw_out = caller(sys_prompt, user_prompt)
        parsed = json.loads(_strip_json_fences(raw_out))
        if not isinstance(parsed, dict):
            raise ValueError('LLM output is not a JSON object')

        normalized = _normalize_llm_spec(
            parsed,
            preferred_skin=preferred_skin,
            template_id=template_id,
            brand_kit=brand_kit,
        )
        spec = EditingMotionSpecV3.model_validate(normalized)
        val = validate_and_heal_motion_spec(
            spec,
            words=words,
            duration=duration,
            framing_samples=framing_samples,
            allow_custom_scene=allow_custom,
        )
        return val.to_payload(spec, duration)
    except Exception as exc:  # noqa: BLE001 — silent degradation contract
        logger.warning('MotionPlanner v3 degraded silently to classic pipeline: %s', exc)
        return None
