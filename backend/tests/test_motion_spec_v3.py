"""Unit tests for PR-1: Editing & Motion Spec v3, Visual Restraint validator, and MotionPlanner."""
from __future__ import annotations

import json
import unittest

from backend.services.studio.motion_planner import plan_motion_spec_v3
from backend.services.studio.motion_spec_v3 import (
    BUILTIN_CARD_KINDS,
    MOTION_SPEC_V3_FLAG,
    CameraBeatSpec,
    CameraPlanSpec,
    ColdOpenSpec,
    CustomScenePayload,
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

    def test_builtin_card_ceiling_is_eight_and_custom_scene_sandbox_slot(self) -> None:
        self.assertEqual(len(BUILTIN_CARD_KINDS), 8)
        words = _sample_words(8)
        safe_svg = '<svg viewBox="0 0 320 120"><path d="M10 100 L310 20" stroke="var(--ac-accent)" stroke-width="6"/></svg>'
        spec = EditingMotionSpecV3(
            storytelling=StorytellingPlanSpec(
                cards=[
                    VisualCardSpec(
                        id='gen_1',
                        kind='custom_scene',
                        anchor_word_id='w_002',
                        props={'sandbox_version': '1.0', 'markup': safe_svg, 'uses_brand_vars': True},
                    )
                ]
            ),
            style_recipe=StyleRecipeV3(skin='kinetic_frameless'),
        )
        # Default PR-1 drops custom_scene until v1.7.x enables allow_custom_scene=True
        res_off = validate_and_heal_motion_spec(spec, words=words, duration=18.0)
        self.assertEqual(res_off.cards, [])
        self.assertTrue(any(f.code == 'unsupported_card_kind' for f in res_off.findings))

        # With allow_custom_scene=True, passes through the exact same skin + chin-clearance gate
        res_on = validate_and_heal_motion_spec(spec, words=words, duration=18.0, allow_custom_scene=True)
        self.assertEqual(len(res_on.cards), 1)
        self.assertEqual(res_on.cards[0].kind, 'custom_scene')
        self.assertEqual(res_on.cards[0].skin, 'kinetic_frameless')

    def test_custom_scene_rejects_unsafe_markup_and_external_urls(self) -> None:
        words = _sample_words(8)
        for bad_markup in (
            '<svg><script>alert(1)</script></svg>',
            '<div onload="evil()">hi</div>',
            '<img src="https://evil.example/x.png"/>',
            '<svg data-x="Math.random()"></svg>',
        ):
            with self.assertRaises(ValueError):
                CustomScenePayload(markup=bad_markup)
            spec = EditingMotionSpecV3(
                storytelling=StorytellingPlanSpec(
                    cards=[
                        VisualCardSpec(
                            id='bad_gen',
                            kind='custom_scene',
                            anchor_word_id='w_002',
                            props={'markup': bad_markup},
                        )
                    ]
                )
            )
            res = validate_and_heal_motion_spec(spec, words=words, duration=18.0, allow_custom_scene=True)
            self.assertEqual(res.cards, [])
            self.assertTrue(any(f.code == 'custom_scene_unsafe_dropped' for f in res.findings))

    def test_pr2_components_timeline_quote_chapter_sanitization(self) -> None:
        words = _sample_words(20)
        spec = EditingMotionSpecV3(
            storytelling=StorytellingPlanSpec(
                cards=[
                    VisualCardSpec(
                        id='tl1',
                        kind='timeline_steps',
                        anchor_word_id='w_002',
                        props={
                            'title': 'AI MILESTONES',
                            'steps': [
                                {'tag': '1974', 'label': 'NEURAL NETS', 'reveal_word_id': 'w_002'},
                                {'tag': '2009', 'label': 'BUY NVIDIA', 'reveal_word_id': 'w_003'},
                                {'tag': '2025', 'label': 'SCALE'},
                                {'tag': '2026', 'label': 'AGENTS'},
                                {'tag': '2030', 'label': 'EXTRA TRUNCATED'},
                            ],
                        },
                    ),
                    VisualCardSpec(
                        id='q1',
                        kind='quote_callout',
                        anchor_word_id='w_007',
                        props={'quote': 'They would all have to buy NVIDIA chips.', 'highlight': 'buy NVIDIA chips', 'author': 'Geoffrey Hinton'},
                    ),
                    VisualCardSpec(
                        id='ch1',
                        kind='chapter_stamp',
                        anchor_word_id='w_012',
                        props={'number': '02', 'kicker': 'PART TWO', 'title': 'WHY PREDICTIONS MATTER'},
                    ),
                ]
            ),
            style_recipe=StyleRecipeV3(skin='warm_paper_collage'),
        )
        res = validate_and_heal_motion_spec(spec, words=words, duration=45.0)
        by_id = {c.id: c for c in res.cards}
        self.assertEqual(set(by_id.keys()), {'tl1', 'q1', 'ch1'})
        self.assertEqual(len(by_id['tl1'].props['steps']), 4)
        self.assertEqual(by_id['q1'].props['highlight'], 'buy NVIDIA chips')
        self.assertEqual(by_id['ch1'].props['number'], '02')
        self.assertTrue(any(f.code == 'steps_truncated' for f in res.findings))

    def test_motion_pipeline_word_extraction_sfx_and_silent_fallback(self) -> None:
        import tempfile
        from pathlib import Path

        from backend.services.studio import motion_pipeline
        from backend.services.studio.models import Draft, Scene

        draft = Draft(
            id='d_test',
            title='Test Clip',
            aspect='portrait',
            scenes=[Scene(id='s1', start=10.0, end=20.0), Scene(id='s2', start=25.0, end=35.0)],
        )
        entries = [
            {'start': 10.5, 'end': 14.0, 'text': 'Fifty years ago I predicted neural nets'},
            {'start': 26.0, 'end': 30.0, 'text': 'Everyone had to buy NVIDIA chips'},
        ]
        words, dur = motion_pipeline.extract_word_tokens_from_entries(entries, draft.scenes)
        self.assertEqual(dur, 20.0)
        self.assertGreaterEqual(len(words), 10)
        self.assertLess(words[0].start, 1.0)
        self.assertGreaterEqual(words[-1].start, 10.0)

        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            sfx = motion_pipeline.synth_local_sfx(tmp_dir / 'sfx')
            self.assertEqual(set(sfx.keys()), {'pop_crisp', 'tick_soft', 'whoosh_in'})
            self.assertTrue(all(p.is_file() and p.stat().st_size > 1000 for p in sfx.values()))

            fake_mp4 = tmp_dir / 'clip.mp4'
            fake_mp4.write_bytes(b'original-bytes')

            # Flag off -> untouched, returns False
            self.assertFalse(
                motion_pipeline.enhance_rendered_clip(
                    draft=draft,
                    entries=entries,
                    rendered_path=fake_mp4,
                    features={MOTION_SPEC_V3_FLAG: False},
                )
            )
            self.assertEqual(fake_mp4.read_bytes(), b'original-bytes')

            # LLM crash -> 100% silent fallback, file untouched, returns False
            def _boom(_s: str, _u: str) -> str:
                raise RuntimeError('llm down')

            self.assertFalse(
                motion_pipeline.enhance_rendered_clip(
                    draft=draft,
                    entries=entries,
                    rendered_path=fake_mp4,
                    features={MOTION_SPEC_V3_FLAG: True},
                    llm_call=_boom,
                )
            )
            self.assertEqual(fake_mp4.read_bytes(), b'original-bytes')

    def test_bundled_motion_kit_assets_match_catalog_bytes_and_resolve_first(self) -> None:
        from pathlib import Path
        from backend.services.studio import motion_pipeline

        repo_root = Path(__file__).resolve().parents[2]
        bundled_dir = repo_root / 'backend' / 'assets' / 'templates' / '_shared'
        catalog_dir = repo_root / 'templates-catalog' / '_shared'
        for name in ('ac-motion-kit.css', 'ac-motion-kit.js'):
            bundled = bundled_dir / name
            catalog = catalog_dir / name
            self.assertTrue(bundled.is_file(), f'missing bundled {name}')
            self.assertEqual(bundled.read_bytes(), catalog.read_bytes(), f'{name} drifted between backend/assets and templates-catalog')
        self.assertEqual(motion_pipeline._shared_kit_dir(), bundled_dir)

    def test_extract_word_tokens_supports_srt_string_and_float_timestamps(self) -> None:
        from types import SimpleNamespace
        from backend.services.studio import motion_pipeline

        scenes = [SimpleNamespace(start=0.0, end=12.0)]
        srt_entries = [
            {'start_time': '00:00:01,500', 'end_time': '00:00:04,500', 'text': 'Fifty years of neural networks'},
            {'start_time': '00:00:05.000', 'end_time': '00:00:08.000', 'text': 'Three clear receipts'},
        ]
        float_entries = [
            {'start': 1.5, 'end': 4.5, 'text': 'Fifty years of neural networks'},
            {'start': 5.0, 'end': 8.0, 'text': 'Three clear receipts'},
        ]
        w_srt, d_srt = motion_pipeline.extract_word_tokens_from_entries(srt_entries, scenes)
        w_flt, d_flt = motion_pipeline.extract_word_tokens_from_entries(float_entries, scenes)
        self.assertEqual(d_srt, 12.0)
        self.assertEqual(d_flt, 12.0)
        self.assertEqual([(w.text, w.start, w.end) for w in w_srt], [(w.text, w.start, w.end) for w in w_flt])

    def test_validator_caps_back_depth_layer_to_single_card(self) -> None:
        words = _sample_words(45)
        spec = EditingMotionSpecV3(
            style_recipe=StyleRecipeV3(skin='kinetic_frameless'),
            storytelling=StorytellingPlanSpec(
                cards=[
                    VisualCardSpec(
                        id='back_1',
                        kind='keyword_pop',
                        anchor_word_id='w_002',
                        end_word_id='w_004',
                        zone='upper_third',
                        depth_layer='back',
                        props={'text': 'FIRST'},
                    ),
                    VisualCardSpec(
                        id='back_2',
                        kind='keyword_pop',
                        anchor_word_id='w_008',
                        end_word_id='w_010',
                        zone='upper_third',
                        depth_layer='back',
                        props={'text': 'SECOND'},
                    ),
                ]
            ),
        )
        res = validate_and_heal_motion_spec(spec, words=words, duration=30.0)
        back_cards = [c for c in res.cards if c.depth_layer == 'back']
        self.assertEqual(len(back_cards), 1)
        self.assertEqual(back_cards[0].id, 'back_1')
        self.assertTrue(any(f.code == 'back_depth_capped' and f.target_id == 'back_2' for f in res.findings))

    def test_validator_caps_back_depth_duration_to_4_5s(self) -> None:
        words = _sample_words(24)
        spec = EditingMotionSpecV3(
            style_recipe=StyleRecipeV3(skin='kinetic_frameless'),
            storytelling=StorytellingPlanSpec(
                cards=[
                    VisualCardSpec(
                        id='back_long',
                        kind='keyword_pop',
                        anchor_word_id='w_002',
                        end_word_id='w_006',
                        zone='upper_third',
                        depth_layer='back',
                        props={'text': 'CALLED IT', 'sub': 'BEFORE JENSEN'},
                    ),
                ]
            ),
        )
        res = validate_and_heal_motion_spec(spec, words=words, duration=30.0)
        self.assertEqual(len(res.cards), 1)
        self.assertLessEqual(res.cards[0].end - res.cards[0].start, 4.51)
        self.assertTrue(any(f.code == 'back_depth_duration_capped' and f.target_id == 'back_long' for f in res.findings))

    def test_motion_planner_normalizes_qwen_deepseek_drift(self) -> None:
        words = _sample_words(20)
        drifted_llm_output = json.dumps({
            'spec': 'EditingMotionSpecV3',
            'duration_s': 36.0,
            'style_recipe': {'skin': 'swiss_editorial', 'single_skin_lock': True, 'palette_intent': 'clean'},
            'cards': [
                {
                    'id': 'c1',
                    'kind': 'stat_kpi',
                    'anchor_word_id': 'w_002',
                    'end_word_id': 'w_004',
                    'zone': 'lower_mid',
                    'depth_layer': 'front',
                    'motion_in': 'counter_roll',
                    'intent': 'extra key should be stripped',
                    'props': {'value': '50', 'unit': 'YRS', 'label': 'NEURAL NETS WIN', 'count_from': 0},
                }
            ],
            'camera_beats': [
                {'id': 'cam_01', 'anchor_word_id': 'w_002', 'move': 'push_in', 'at_s': 4.2},
                {'id': 'cam_02', 'anchor_word_id': 'w_008', 'move': 'slow_push', 'target_scale': 1.5},
            ],
            'restraint_audit': {'visual_card_count': 1},
        })
        payload = plan_motion_spec_v3(
            words,
            duration=36.0,
            features={MOTION_SPEC_V3_FLAG: True},
            preferred_skin='warm_paper_collage',
            llm_call=lambda _s, _u: drifted_llm_output,
        )
        self.assertIsNotNone(payload)
        assert payload is not None
        self.assertEqual(payload['skin'], 'warm_paper_collage')
        self.assertEqual(len(payload['cards']), 1)
        self.assertEqual(payload['camera_beats'][0]['action'], 'punch_in')
        self.assertEqual(payload['camera_beats'][1]['action'], 'slow_creep')
        self.assertLessEqual(payload['camera_beats'][1]['target_scale'], 1.25)

    def test_render_project_motion_prefs_reads_all_three_skins_from_store(self) -> None:
        from unittest.mock import patch
        from backend.services.studio import render

        for skin in ('kinetic_frameless', 'warm_paper_collage', 'swiss_editorial'):
            fake_state = {'generation': {'workflow_mode': 'auto_edit', 'motion_skin': skin}}
            with patch('backend.services.studio.store.read', return_value=fake_state):
                mode, resolved_skin = render._project_motion_prefs('proj-skin-test')
                self.assertEqual(mode, 'auto_edit')
                self.assertEqual(resolved_skin, skin)

    def test_auto_edit_silence_trim_and_flag_guard(self) -> None:
        from backend.services.studio import auto_edit
        from backend.services.studio.features import auto_edit_v1_enabled

        self.assertFalse(auto_edit_v1_enabled(None))
        self.assertFalse(auto_edit_v1_enabled({}))
        self.assertTrue(auto_edit_v1_enabled({'studio_auto_edit_v1': True}))
        self.assertFalse(auto_edit_v1_enabled({'studio_auto_edit_v1': True, 'autoclip_safe_mode': True}))

        ffmpeg_log = (
            '[silencedetect @ 0x1] silence_start: 5.200\n'
            '[silencedetect @ 0x1] silence_end: 6.400 | silence_duration: 1.200\n'
            '[silencedetect @ 0x1] silence_start: 14.000\n'
            '[silencedetect @ 0x1] silence_end: 15.500 | silence_duration: 1.500\n'
        )
        kept = auto_edit.parse_silencedetect_log(ffmpeg_log, duration=20.0)
        self.assertEqual(len(kept), 3)
        self.assertEqual(kept[0][0], 0.0)
        self.assertGreater(kept[1][0], kept[0][1])
        self.assertEqual(kept[-1][1], 20.0)

        # Window clamping + Draft 30-scene ceiling
        windowed = auto_edit.parse_silencedetect_log(ffmpeg_log, duration=20.0, win_start=4.0, win_end=15.0)
        self.assertGreaterEqual(windowed[0][0], 4.0)
        self.assertLessEqual(windowed[-1][1], 15.0)

        many_silences = '\n'.join(
            f'silence_start: {i * 3.0 + 1.5:.2f}\nsilence_end: {i * 3.0 + 2.2:.2f}'
            for i in range(45)
        )
        capped = auto_edit.parse_silencedetect_log(many_silences, duration=140.0)
        self.assertLessEqual(len(capped), auto_edit.MAX_AUTO_EDIT_SCENES)

    def test_custom_scene_flag_requires_motion_v3_and_respects_safe_mode(self) -> None:
        from backend.services.studio.motion_spec_v3 import MOTION_CUSTOM_SCENE_FLAG, custom_scene_v1_enabled

        self.assertFalse(custom_scene_v1_enabled(None))
        self.assertFalse(custom_scene_v1_enabled({MOTION_CUSTOM_SCENE_FLAG: True}))
        self.assertTrue(custom_scene_v1_enabled({MOTION_SPEC_V3_FLAG: True, MOTION_CUSTOM_SCENE_FLAG: True}))
        self.assertFalse(
            custom_scene_v1_enabled({MOTION_SPEC_V3_FLAG: True, MOTION_CUSTOM_SCENE_FLAG: True, 'autoclip_safe_mode': True})
        )

    def test_custom_scene_security_attack_defense_matrix(self) -> None:
        from pydantic import ValidationError

        # Clean declarative SVG with internal fragment url(#g1) + CSS vars + paused keyframes MUST pass
        clean = CustomScenePayload(
            markup=(
                '<svg viewBox="0 0 944 260" xmlns="http://www.w3.org/2000/svg">'
                '<defs><linearGradient id="g1"><stop offset="0%" stop-color="var(--ac-accent)"/></linearGradient></defs>'
                '<rect class="bar" x="40" y="90" width="400" height="40" fill="url(#g1)"/>'
                '</svg>'
            ),
            css_scoped=(
                '@keyframes grow{from{transform:scaleX(0)}to{transform:scaleX(1)}}'
                '.bar{animation:grow 1.2s ease both;animation-play-state:paused;animation-delay:calc(var(--ac-t,0)*-1s);}'
            ),
            fallback_kind='stat_kpi',
            fallback_props={'value': '10x', 'unit': 'SCALE', 'label': 'NEURAL GROWTH'},
        )
        self.assertEqual(clean.fallback_kind, 'stat_kpi')

        attacks = [
            ('<svg><script>alert(1)</script></svg>', ''),
            ('<svg onload="alert(1)"><rect width="10" height="10"/></svg>', ''),
            ('<svg><a href="javascript:alert(1)"><rect width="10" height="10"/></a></svg>', ''),
            ('<svg><foreignObject><div>xss</div></foreignObject></svg>', ''),
            ('<svg><iframe src="https://evil.test"></iframe></svg>', ''),
            ('<svg><rect width="10" height="10"/></svg>', '@import url(https://evil.test/x.css);'),
            ('<svg><rect width="10" height="10"/></svg>', '.a{background:url(http://169.254.169.254/latest);}'),
            ('<svg><rect width="10" height="10"/></svg>', '.a{background:url(file:///etc/passwd);}'),
            ('<svg><rect width="10" height="10"/></svg>', '.a{background:\\75rl(https://evil.test/a.png);}'),
            ('<svg><use href="https://evil.test/s.svg#x"/></svg>', ''),
            ('<div>not an svg root</div>', ''),
            ('<svg>' + ('<rect width="1" height="1"/>' * 800) + '</svg>', ''),
        ]
        for markup, css in attacks:
            with self.assertRaises(ValidationError, msg=f'Attack should be rejected: {markup[:40]} / {css[:40]}'):
                CustomScenePayload(markup=markup, css_scoped=css)

    def test_custom_scene_validator_cap_to_one_and_silent_fallback(self) -> None:
        words = _sample_words(24)
        valid_svg = '<svg viewBox="0 0 944 260"><circle cx="100" cy="130" r="40" fill="var(--ac-accent)"/></svg>'
        spec = EditingMotionSpecV3(
            style_recipe=StyleRecipeV3(skin='kinetic_frameless'),
            storytelling=StorytellingPlanSpec(
                cards=[
                    VisualCardSpec(
                        id='cs_unsafe',
                        kind='custom_scene',
                        anchor_word_id='w_001',
                        end_word_id='w_003',
                        zone='lower_mid',
                        props={
                            'markup': '<svg><script>evil()</script></svg>',
                            'css_scoped': '',
                            'fallback_kind': 'stat_kpi',
                            'fallback_props': {'value': '50', 'unit': 'YRS', 'label': 'SAFE FALLBACK'},
                        },
                    ),
                    VisualCardSpec(
                        id='cs_good_1',
                        kind='custom_scene',
                        anchor_word_id='w_005',
                        end_word_id='w_007',
                        zone='lower_mid',
                        props={
                            'markup': valid_svg,
                            'css_scoped': '',
                            'fallback_kind': 'keyword_pop',
                            'fallback_props': {'text': 'FALLBACK 1'},
                        },
                    ),
                    VisualCardSpec(
                        id='cs_extra_2',
                        kind='custom_scene',
                        anchor_word_id='w_009',
                        end_word_id='w_011',
                        zone='lower_mid',
                        props={
                            'markup': valid_svg,
                            'css_scoped': '',
                            'fallback_kind': 'keyword_pop',
                            'fallback_props': {'text': 'SECOND DEGRADED'},
                        },
                    ),
                ]
            ),
        )
        res = validate_and_heal_motion_spec(spec, words=words, duration=30.0, allow_custom_scene=True)
        by_id = {c.id: c for c in res.cards}
        self.assertEqual(by_id['cs_unsafe'].kind, 'stat_kpi')
        self.assertEqual(by_id['cs_good_1'].kind, 'custom_scene')
        self.assertEqual(by_id['cs_extra_2'].kind, 'keyword_pop')
        self.assertEqual(sum(1 for c in res.cards if c.kind == 'custom_scene'), 1)

    def test_custom_scene_pixel_qc_blank_blob_and_degradation(self) -> None:
        import tempfile
        from pathlib import Path
        from PIL import Image, ImageDraw
        from backend.services.studio import motion_pipeline

        with tempfile.TemporaryDirectory() as tmp:
            tdir = Path(tmp)
            blank = tdir / 'blank.png'
            Image.new('RGBA', (200, 100), (0, 0, 0, 0)).save(blank)
            ok_b, cov_b = motion_pipeline.check_custom_scene_pixel_coverage(blank)
            self.assertFalse(ok_b)
            self.assertLess(cov_b, 0.005)

            blob = tdir / 'blob.png'
            Image.new('RGBA', (200, 100), (255, 0, 0, 255)).save(blob)
            ok_bl, cov_bl = motion_pipeline.check_custom_scene_pixel_coverage(blob)
            self.assertFalse(ok_bl)
            self.assertGreater(cov_bl, 0.65)

            good = tdir / 'good.png'
            im = Image.new('RGBA', (200, 100), (0, 0, 0, 0))
            ImageDraw.Draw(im).rectangle([20, 20, 100, 60], fill=(245, 158, 11, 255))
            im.save(good)
            ok_g, cov_g = motion_pipeline.check_custom_scene_pixel_coverage(good)
            self.assertTrue(ok_g)
            self.assertGreaterEqual(cov_g, 0.005)
            self.assertLessEqual(cov_g, 0.65)

            payload = {
                'cards': [
                    {
                        'id': 'cs1',
                        'kind': 'custom_scene',
                        'props': {
                            'markup': '<svg/>',
                            'fallback_kind': 'keyword_pop',
                            'fallback_props': {'text': 'DEGRADED'},
                        },
                    }
                ]
            }
            degraded = motion_pipeline.degrade_custom_scene_card(payload, 'cs1')
            self.assertEqual(degraded['cards'][0]['kind'], 'keyword_pop')
            self.assertEqual(degraded['cards'][0]['props']['text'], 'DEGRADED')

    def test_cjk_tokenization_and_auto_edit_scene_subslicing(self) -> None:
        from types import SimpleNamespace

        from backend.services.studio import motion_pipeline

        # Single 22s Chinese ASR paragraph split across 3 Auto Edit speech scenes
        entries = [
            {
                'start_time': '00:00:00,400',
                'end_time': '00:00:22,720',
                'text': (
                    '这一代的热管理把内存从SOC上面移走了，之前POP封装就是夹汉堡，'
                    '现在移到旁边跟M系一样在同一基板上，VC均热板可以直接对着芯片散热。'
                ),
            }
        ]
        scenes = [
            SimpleNamespace(start=0.4, end=8.0),
            SimpleNamespace(start=8.6, end=15.5),
            SimpleNamespace(start=16.2, end=22.7),
        ]
        words, dur = motion_pipeline.extract_word_tokens_from_entries(entries, scenes)
        self.assertGreaterEqual(len(words), 10)
        self.assertAlmostEqual(dur, 21.0, places=1)
        # Ensure embedded Latin acronyms are preserved intact and paragraph is NOT duplicated 3x
        joined = ''.join(w.text for w in words)
        self.assertEqual(joined.count('SOC'), 1)
        self.assertEqual(joined.count('VC'), 1)
        self.assertLessEqual(joined.count('POP'), 1)
        # Every token duration stays fine-grained (< 3.5s) for accurate card anchoring
        for w in words:
            self.assertLess(w.end - w.start, 3.5)

    def test_depth_back_card_anchors_near_head_top(self) -> None:
        words = _sample_words(12)
        spec = EditingMotionSpecV3(
            style_recipe=StyleRecipeV3(skin='swiss_editorial'),
            storytelling=StorytellingPlanSpec(
                cards=[
                    VisualCardSpec(
                        id='c_back',
                        kind='keyword_pop',
                        anchor_word_id='w_002',
                        end_word_id='w_006',
                        zone='upper_third',
                        depth_layer='back',
                        props={'text': 'NEW REVOLUTION', 'sub': 'JUST BEGINNING'},
                    ),
                ]
            ),
        )
        # High portrait face (y=320, h=360) -> crown ~ 240 -> back card top_px lifted cleanly above 290
        framing_samples = [{'t': 5.0, 'face_box': [340, 320, 400, 360]}]
        resolved = validate_and_heal_motion_spec(spec, words=words, duration=15.0, framing_samples=framing_samples)
        self.assertEqual(len(resolved.cards), 1)
        self.assertEqual(resolved.cards[0].depth_layer, 'back')
        self.assertLess(resolved.cards[0].top_px, 200)
        self.assertGreaterEqual(resolved.cards[0].top_px, 72)


if __name__ == '__main__':
    unittest.main()
