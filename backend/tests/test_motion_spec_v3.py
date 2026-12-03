"""Unit tests for PR-1: Editing & Motion Spec v3, Visual Restraint validator, and MotionPlanner."""
from __future__ import annotations

import json
import unittest

from backend.services.studio.motion_planner import plan_motion_spec_v3
from backend.services.studio.motion_spec_v3 import (
    MOTION_SPEC_V3_FLAG,
    CameraBeatSpec,
    CameraPlanSpec,
    ColdOpenSpec,
    EditingMotionSpecV3,
    PacingPlanSpec,
    StorytellingPlanSpec,
    StyleRecipeV3,
    VisualCardSpec,
    WordToken,
    motion_spec_v3_enabled,
)
from backend.services.studio.motion_validator import (
    CHIN_CLEARANCE_PX,
    max_cards_for_duration,
    validate_and_heal_motion_spec,
    wcag_contrast_ratio,
)


def _sample_words(count: int = 24) -> list[WordToken]:
    return [
        WordToken(id=f'w_{i:03d}', text=f'word{i}', start=i * 2.0 + 0.2, end=i * 2.0 + 0.8)
        for i in range(1, count + 1)
    ]


class TestMotionSpecV3PR1(unittest.TestCase):
    def test_feature_flag_defaults_false_and_respects_safe_mode(self) -> None:
        self.assertFalse(motion_spec_v3_enabled(None))
        self.assertFalse(motion_spec_v3_enabled({}))
        self.assertTrue(motion_spec_v3_enabled({MOTION_SPEC_V3_FLAG: True}))
        self.assertFalse(motion_spec_v3_enabled({MOTION_SPEC_V3_FLAG: True, 'autoclip_safe_mode': True}))

    def test_visual_restraint_card_cap_and_single_skin_lock(self) -> None:
        self.assertEqual(max_cards_for_duration(18.0), 2)
        self.assertEqual(max_cards_for_duration(35.0), 3)
        self.assertEqual(max_cards_for_duration(45.0), 4)
        self.assertEqual(max_cards_for_duration(60.0), 5)

        words = _sample_words(24)
        # Propose 7 cards on a 45s clip -> Visual Restraint MUST cap at 4 cards and lock single skin
        cards = [
            VisualCardSpec(
                id=f'c{i}',
                kind='stat_kpi',
                anchor_word_id=f'w_{i * 3:03d}',
                min_hold_ms=1400,
                priority=1 if i <= 4 else 5,
                props={'value': str(i * 10), 'unit': '%', 'label': f'Metric {i}'},
            )
            for i in range(1, 8)
        ]
        spec = EditingMotionSpecV3(
            storytelling=StorytellingPlanSpec(min_gap_ms=800, cards=cards),
            style_recipe=StyleRecipeV3(skin='swiss_editorial'),
        )
        res = validate_and_heal_motion_spec(spec, words=words, duration=45.0)
        self.assertLessEqual(len(res.cards), 4)
        self.assertEqual(res.locked_skin, 'swiss_editorial')
        self.assertTrue(all(c.skin == 'swiss_editorial' for c in res.cards))
        self.assertTrue(any(f.code == 'restraint_card_cap' for f in res.findings))
        # Adjacent cards must respect >= 1.2s breathing gap
        for a, b in zip(res.cards, res.cards[1:]):
            self.assertGreaterEqual(b.start - a.end, 1.19)

    def test_chin_clearance_and_dynamic_faceless_center_release(self) -> None:
        words = _sample_words(12)
        spec = EditingMotionSpecV3(
            storytelling=StorytellingPlanSpec(
                cards=[
                    VisualCardSpec(
                        id='broll_trend',
                        kind='trend_spark',
                        anchor_word_id='w_002',
                        zone='lower_mid',
                        props={'title': 'DEMAND', 'metric': '+100X', 'points': [5, 20, 100]},
                    ),
                    VisualCardSpec(
                        id='talking_cmp',
                        kind='compare_ab',
                        anchor_word_id='w_006',
                        zone='lower_mid',
                        props={
                            'kicker': 'SHIFT',
                            'left': {'label': 'OLD', 'value': 'RULES'},
                            'right': {'label': 'NEW', 'value': 'SCALE'},
                            'winner': 'right',
                        },
                    ),
                ]
            )
        )
        # Shot 1 (w_002 @ 4.2s): faceless -> center_stage released
        # Shot 2 (w_006 @ 12.2s): face bottom at y=1135 -> card_top pushed >= 1135 + 70 = 1205px!
        framing_samples = [
            {'t': 4.5, 'face_box': None},
            {'t': 12.5, 'face_box': (260, 475, 560, 660)},
        ]
        res = validate_and_heal_motion_spec(spec, words=words, duration=28.0, framing_samples=framing_samples)
        by_id = {c.id: c for c in res.cards}
        self.assertEqual(by_id['broll_trend'].zone, 'center_stage')
        self.assertEqual(by_id['talking_cmp'].zone, 'lower_mid')
        self.assertGreaterEqual(by_id['talking_cmp'].top_px, 475 + 660 + CHIN_CLEARANCE_PX)
        self.assertTrue(any(f.code == 'faceless_center_released' for f in res.findings))
        self.assertTrue(any(f.code == 'chin_clearance_enforced' for f in res.findings))

    def test_trend_spark_and_compare_ab_sanitization(self) -> None:
        words = _sample_words(10)
        spec = EditingMotionSpecV3(
            storytelling=StorytellingPlanSpec(
                cards=[
                    VisualCardSpec(
                        id='t1',
                        kind='trend_spark',
                        anchor_word_id='w_002',
                        props={'title': 'A very long trend title that exceeds limit', 'metric': '+999999999999%', 'points': ['bad']},
                    ),
                    VisualCardSpec(
                        id='cmp1',
                        kind='compare_ab',
                        anchor_word_id='w_006',
                        props={'winner': 'invalid', 'left': {'label': 'A', 'value': 'OLD'}, 'right': {'label': 'B', 'value': 'NEW'}},
                    ),
                ]
            )
        )
        res = validate_and_heal_motion_spec(spec, words=words, duration=24.0)
        by_id = {c.id: c for c in res.cards}
        self.assertGreaterEqual(len(by_id['t1'].props['points']), 2)
        self.assertLessEqual(len(by_id['t1'].props['title']), 24)
        self.assertEqual(by_id['cmp1'].props['winner'], 'right')

    def test_motion_planner_valid_llm_output_and_silent_degradation(self) -> None:
        words = _sample_words(12)
        # 1. Flag off -> returns None without calling LLM
        called = {'n': 0}

        def _spy(_sys: str, _usr: str) -> str:
            called['n'] += 1
            return '{}'

        self.assertIsNone(plan_motion_spec_v3(words, duration=25.0, features={MOTION_SPEC_V3_FLAG: False}, llm_call=_spy))
        self.assertEqual(called['n'], 0)

        # 2. Valid LLM JSON -> validated payload with locked skin & Brand Kit
        valid_json = json.dumps({
            'schema_version': '3.0',
            'mode': 'auto_edit',
            'pacing': {'cold_open': {'enabled': True, 'source_start': 0.0, 'source_end': 2.5, 'hook_headline': 'HOOK'}},
            'camera': {'beats': [{'id': 'b1', 'anchor_word_id': 'w_002', 'action': 'punch_in', 'target_scale': 1.12}]},
            'storytelling': {
                'cards': [
                    {
                        'id': 'c1',
                        'kind': 'trend_spark',
                        'anchor_word_id': 'w_002',
                        'motion_in': 'svg_stroke_draw',
                        'props': {'title': 'GROWTH', 'metric': '+10X', 'points': [10, 40, 100]},
                    }
                ]
            },
            'style_recipe': {'skin': 'warm_paper_collage'},
        })
        payload = plan_motion_spec_v3(
            words,
            duration=25.0,
            features={MOTION_SPEC_V3_FLAG: True},
            preferred_skin='kinetic_frameless',
            brand_kit={'accent_color': '#10A37F'},
            llm_call=lambda _s, _u: f'```json\n{valid_json}\n```',
        )
        self.assertIsNotNone(payload)
        assert payload is not None
        self.assertEqual(payload['skin'], 'kinetic_frameless')
        self.assertEqual(payload['style_recipe']['variables']['accent_color'], '#10A37F')
        self.assertEqual(len(payload['cards']), 1)

        # 3. Malformed JSON / network exception -> 100% silent degradation (returns None, never raises)
        self.assertIsNone(
            plan_motion_spec_v3(words, duration=25.0, features={MOTION_SPEC_V3_FLAG: True}, llm_call=lambda _s, _u: 'NOT JSON')
        )

        def _boom(_s: str, _u: str) -> str:
            raise TimeoutError('provider timeout')

        self.assertIsNone(plan_motion_spec_v3(words, duration=25.0, features={MOTION_SPEC_V3_FLAG: True}, llm_call=_boom))

    def test_low_contrast_enables_auto_scrim_and_missing_anchor_drops(self) -> None:
        words = _sample_words(8)
        self.assertLess(wcag_contrast_ratio('#CCCCCC', '#AAAAAA'), 4.5)
        spec = EditingMotionSpecV3(
            pacing=PacingPlanSpec(cold_open=ColdOpenSpec(enabled=True, source_start=0.0, source_end=2.2, hook_headline='HI')),
            camera=CameraPlanSpec(beats=[CameraBeatSpec(id='b1', anchor_word_id='w_002')]),
            storytelling=StorytellingPlanSpec(
                cards=[
                    VisualCardSpec(id='ghost', kind='keyword_pop', anchor_word_id='w_999', props={'text': 'GHOST'}),
                    VisualCardSpec(id='ok', kind='stat_kpi', anchor_word_id='w_002', props={'value': '50', 'unit': 'YRS', 'label': 'OK'}),
                ]
            ),
            style_recipe=StyleRecipeV3(
                skin='swiss_editorial',
                variables={'accent_color': '#FF4522', 'ink_color': '#CCCCCC', 'surface_color': '#AAAAAA', 'font_scale': 1.0},
            ),
        )
        res = validate_and_heal_motion_spec(spec, words=words, duration=18.0)
        self.assertEqual([c.id for c in res.cards], ['ok'])
        self.assertTrue(res.cards[0].auto_scrim)
        self.assertTrue(any(f.code == 'unresolved_anchor' for f in res.findings))
        self.assertTrue(any(f.code == 'low_contrast_scrim' for f in res.findings))


if __name__ == '__main__':
    unittest.main()
