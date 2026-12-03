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
1. Return ONLY raw JSON (no markdown fences, no commentary). Never output HTML, CSS, or pixel coordinates.
2. Visual Restraint: output at most {max_cards} visual cards total for this {duration:.1f}s clip. Leave >= 1.2s gap between cards. Never turn a talking-head video into a PPT slideshow.
3. Single Skin Lock: set style_recipe.skin to "{skin}" (one skin for the whole clip).
4. Supported built-in card kinds ONLY (permanently capped at 8): "stat_kpi", "bullet_list", "keyword_pop", "trend_spark", "compare_ab", "timeline_steps", "quote_callout", "chapter_stamp".
5. Supported motion_in primitives ONLY: "rule_draw", "clip_wipe", "svg_stroke_draw", "slam_spring", "counter_roll", "stagger_cascade".
6. Every card and camera beat MUST anchor to an exact anchor_word_id from the transcript list.
7. Keep copy punchy and in the SAME language as the transcript:
   - stat_kpi props: {{"value": "50", "unit": "YRS", "label": "SHORT LABEL", "count_from": 0}}
   - bullet_list props: {{"title": "SHORT TITLE", "items": [{{"text": "...", "reveal_word_id": "w_010"}}]}} (max 3 items)
   - keyword_pop props: {{"text": "1-3 WORDS", "sub": "SHORT SUB"}} (use depth_layer="back" only for the single biggest punchline)
   - trend_spark props: {{"title": "SHORT TITLE", "metric": "+10x", "points": [10, 22, 48, 100], "start_label": "2020", "end_label": "2025"}}
   - compare_ab props: {{"kicker": "VS", "left": {{"label": "OLD", "value": "..."}}, "right": {{"label": "NEW", "value": "..."}}, "winner": "right"}}
   - timeline_steps props: {{"title": "TIMELINE", "steps": [{{"tag": "2009", "label": "NEURIPS"}}, {{"tag": "2025", "label": "SCALE"}}]}} (2-4 nodes)
   - quote_callout props: {{"quote": "SHORT QUOTE", "highlight": "KEY PHRASE", "author": "NAME", "source": "EVENT"}}
   - chapter_stamp props: {{"number": "01", "kicker": "PART ONE", "title": "THE REAL SHIFT"}}
"""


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
    sys_prompt = _SYSTEM_PROMPT.format(max_cards=max_cards, duration=duration, skin=preferred_skin)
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

        # Enforce single-skin lock and Brand Kit variables before Pydantic validation
        recipe = parsed.get('style_recipe')
        if not isinstance(recipe, dict):
            recipe = {}
            parsed['style_recipe'] = recipe
        recipe['skin'] = preferred_skin
        recipe.setdefault('template_id', template_id)
        if brand_kit:
            merged_vars = dict(recipe.get('variables') or {})
            for k in ('accent_color', 'ink_color', 'surface_color', 'font_scale', 'depth_enabled'):
                if k in brand_kit and brand_kit[k] is not None:
                    merged_vars[k] = brand_kit[k]
            recipe['variables'] = merged_vars

        spec = EditingMotionSpecV3.model_validate(parsed)
        val = validate_and_heal_motion_spec(
            spec,
            words=words,
            duration=duration,
            framing_samples=framing_samples,
        )
        return val.to_payload(spec, duration)
    except Exception as exc:  # noqa: BLE001 — silent degradation contract
        logger.warning('MotionPlanner v3 degraded silently to classic pipeline: %s', exc)
        return None
