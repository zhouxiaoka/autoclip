"""Deterministic regression tests for V3 Backend PR A:
- Layer 1 Symmetric Bilingual Semantic Pager (Badcases #19, #20, #22, #24, #26, #27)
- Layer 2 Standardized `scene_geometry` contract (faces, name_strap, pip_speaker, burned_caption, ui_focus, letterbox)
- CaptionLayoutSpec V3 fields & unified `build_overlay_fill()` entrypoint.
"""
from __future__ import annotations

from backend.services.studio import overlay_fill
from backend.services.studio.models import PackagingCue, Scene
from backend.services.studio.overlay_fill_parts.bilingual_pager import (
    estimate_bilingual_lines,
    paginate_bilingual_cue,
    should_takeover_bilingual_cue,
)
from backend.services.studio.overlay_fill_parts.scene_geometry import build_scene_geometry
from backend.services.studio.overlay_fill_parts.timing import _en_for_groups
from backend.services.studio.templates.spec import CaptionLayoutSpec


def test_badcase_27_en_primary_zh_secondary_never_drops_chinese():
    """Round 13c #27 (YC podcast): English primary + no-space Chinese secondary must NEVER drop Chinese on page 1."""
    # Direct _en_for_groups regression (even for legacy synced templates)
    zh_single_token = [{'w': '当你打开Cursor写代码时，感觉非常神奇。', 't0': 0.4, 't1': 3.5, 'key': False}]
    groups = [
        [('When you open Cursor', 0.4, 1.9, 12, 57)],
        [('and write code, it feels magical.', 1.9, 3.5, 57, 105)],
    ]
    distributed = _en_for_groups(zh_single_token, groups, timed=True)
    assert len(distributed) == 2
    assert all(len(page) >= 1 and ''.join(w['w'] for w in page).strip() for page in distributed)

    # Full build_overlay_fill runtime takeover on legacy template
    packaging = {
        'audience_language': 'en',
        'source_language': 'zh',
        'title_lines': ['YC Podcast'],
        'cues': [
            {
                'start': 0.4,
                'end': 3.5,
                'text': 'When you open Cursor and write code, it feels magical.',
                'original': '当你打开Cursor写代码时，感觉非常神奇。',
            }
        ],
    }
    fill = overlay_fill.build_overlay_fill(packaging, 4.0, template='editorial')
    assert len(fill['screens']) >= 1
    assert len(fill['moments']) == len(fill['screens'])
    for scr in fill['screens']:
        assert scr['primary']['text'].strip()
        assert scr['primary']['lang'] == 'en'
        assert scr['secondary'] is not None
        assert scr['secondary']['text'].strip()
        assert scr['secondary']['lang'] == 'zh'
    for mom in fill['moments']:
        assert mom['zh'] and mom['zh'][0]['s'].strip()
        assert mom['en'] and mom['en'][0]['w'].strip()


def test_badcase_26_long_bilingual_30zh_90en_splits_paired_under_3_lines():
    """Badcase #26: 30 CJK + 90 Latin long bilingual sentence must split paired into <=3 lines/screen, never 4-5 lines."""
    zh = '我们把字幕分页引擎彻底拆分成独立层，修改一处就能让所有模板受益。'
    en = (
        'We decoupled the subtitle pager into its own layer, '
        'so fixing one place upgrades every template.'
    )
    assert should_takeover_bilingual_cue(zh, en, canvas_w=1080, box_width_ratio=0.86, font_px=52, max_total_lines=3)
    pages = paginate_bilingual_cue(
        zh,
        en,
        0.0,
        6.0,
        canvas_w=1080,
        box_width_ratio=0.86,
        font_px=52,
        max_total_lines=3,
    )
    assert len(pages) == 2
    for p in pages:
        assert p.primary_text.strip()
        assert p.secondary_text and p.secondary_text.strip()
        _, _, total = estimate_bilingual_lines(
            p.primary_text,
            p.secondary_text,
            canvas_w=1080,
            box_width_ratio=0.86,
            font_px=52,
        )
        assert total <= 3


def test_badcase_22_26_cursor_unpunctuated_sentence_never_cuts_unreadable_fragment():
    """Badcase #22/#26/#27: Unpunctuated Cursor sentence must NEVER be blindly split into `Cursor 是` fragments."""
    zh = 'Cursor 是目前开发体验最丝滑的编辑器'
    en = 'Cursor is the smoothest AI code editor right now'
    pages = paginate_bilingual_cue(zh, en, 0.0, 3.0, canvas_w=1080, box_width_ratio=0.86, font_px=52, max_total_lines=3)
    assert len(pages) == 1
    assert pages[0].primary_text == zh
    assert pages[0].secondary_text == en


def test_badcase_19_short_english_interview_stays_intact_without_half_fragments():
    """Badcase #19: Short English interview sentence <=3 lines must NOT split into awkward half fragments."""
    en = 'What really matters is shipping something people actually love.'
    pages = paginate_bilingual_cue(en, '', 0.0, 3.0, canvas_w=1080, box_width_ratio=0.86, font_px=52, max_total_lines=3)
    assert len(pages) == 1
    assert pages[0].primary_text == en


def test_tier0_llm_paired_screens_honored_directly():
    """Tier 0: LLM pre-paired `paired_screens` are consumed directly with proportional timing."""
    pages = paginate_bilingual_cue(
        '第一句很清晰，第二句也完整。',
        'First clause is clear, second clause is complete.',
        1.0,
        5.0,
        paired_screens=[
            {'primary': '第一句很清晰', 'secondary': 'First clause is clear'},
            {'primary': '第二句也完整', 'secondary': 'second clause is complete'},
        ],
    )
    assert len(pages) == 2
    assert pages[0].primary_text == '第一句很清晰'
    assert pages[0].secondary_text == 'First clause is clear'
    assert pages[1].primary_text == '第二句也完整'
    assert pages[1].secondary_text == 'second clause is complete'
    assert pages[0].t0 == 1.0 and pages[1].t1 == 5.0


def test_scene_geometry_normalizes_faces_pip_name_strap_burned_caption_and_letterbox():
    """Layer 2 V3 `scene_geometry` emits exact locked contract for ac-layout-solver.js."""
    scenes = [
        {
            'start': 10.0,
            'end': 16.0,
            'crop_track': [{'start': 0.0, 'crop_x': 0.5, 'mode': 'fit', 'face_band': [0.2, 0.5]}],
            'shot_states': [
                {
                    'shot_start': 0.0,
                    'shot_end': 6.0,
                    'faces': [{'x': 0.76, 'y': 0.70, 'w': 0.18, 'h': 0.22}],
                    'protected_regions': [
                        {'kind': 'nameplate_lower_third', 'x': 0.05, 'y': 0.78, 'w': 0.42, 'h': 0.09},
                        {'kind': 'burned_caption', 'x': 0.15, 'y': 0.86, 'w': 0.70, 'h': 0.08},
                        {'kind': 'slide_or_demo', 'x': 0.05, 'y': 0.10, 'w': 0.85, 'h': 0.55},
                    ],
                }
            ],
        }
    ]
    geo = build_scene_geometry(scenes, canvas_w=1080, canvas_h=1920, duration=6.0)
    assert geo['canvas'] == [1080, 1920]
    assert len(geo['timeline']) == 1
    span = geo['timeline'][0]
    assert span['t0'] == 0.0 and span['t1'] == 6.0
    assert len(span['faces']) == 1
    kinds = {r['kind'] for r in span['protected_regions']}
    assert {'name_strap', 'burned_caption', 'ui_focus', 'pip_speaker'} <= kinds
    assert span['letterbox_bars']['top'] > 0.0 and span['letterbox_bars']['bottom'] > 0.0


def test_caption_layout_spec_v3_fields_backward_compatible():
    """CaptionLayoutSpec accepts V3 fields while preserving existing defaults."""
    legacy = CaptionLayoutSpec()
    assert legacy.max_total_lines == 3
    assert legacy.sdk_version == 1
    assert legacy.box_width_ratio is None

    v3 = CaptionLayoutSpec(box_width_ratio=0.86, min_font_px=34, max_total_lines=3, sdk_version=3)
    assert v3.box_width_ratio == 0.86
    assert v3.min_font_px == 34
    assert v3.sdk_version == 3


def test_packaging_cue_accepts_paired_screens():
    """PackagingCue (extra='forbid') must explicitly accept optional paired_screens."""
    cue = PackagingCue(
        start=0.5,
        end=3.2,
        text='We shipped the feature, and users loved it.',
        original='我们上线了功能，用户非常喜欢。',
        paired_screens=[
            {'primary': 'We shipped the feature,', 'secondary': '我们上线了功能，'},
            {'primary': 'and users loved it.', 'secondary': '用户非常喜欢。'},
        ],
    )
    dumped = cue.model_dump()
    assert len(dumped['paired_screens']) == 2
    plain = PackagingCue(start=0.0, end=1.0, text='Hello')
    assert 'paired_screens' not in plain.model_dump()


def test_paired_clause_alignment_equal_and_unequal_counts():
    """Symmetric pager splits paired clauses together rather than splitting primary/secondary independently."""
    # Equal clause count (2 clauses each)
    screens_eq = paginate_bilingual_cue(
        primary='First clause is fairly long enough to wrap, and the second clause explains the real reason behind it.',
        secondary='第一段子句其实足够长需要分页，第二段子句解释背后的真正原因。',
        t0=0.0,
        t1=6.0,
        max_total_lines=3,
    )
    assert len(screens_eq) >= 2
    assert all(s.primary_text.strip() and (s.secondary_text or '').strip() for s in screens_eq)

    # Unequal clause count (3 clauses in primary, 2 clauses in secondary)
    screens_uneq = paginate_bilingual_cue(
        primary='When we started, we had zero users, and then growth suddenly accelerated rapidly.',
        secondary='刚起步时我们没有任何用户，但随后增长突然大幅加速。',
        t0=0.0,
        t1=5.0,
        max_total_lines=3,
    )
    assert len(screens_uneq) >= 2
    assert all(s.primary_text.strip() and (s.secondary_text or '').strip() for s in screens_uneq)


def test_single_subtitle_mode_strips_paired_screens_secondary():
    """When subtitle_mode='single', paired_screens must not leak secondary translations."""
    packaging = {
        'audience_language': 'en',
        'source_language': 'zh',
        'title_lines': ['Demo'],
        'cues': [
            {
                'start': 0.2,
                'end': 3.0,
                'text': 'We shipped fast, and it worked.',
                'original': '我们上线很快，效果很好。',
                'paired_screens': [
                    {'primary': 'We shipped fast,', 'secondary': '我们上线很快，'},
                    {'primary': 'and it worked.', 'secondary': '效果很好。'},
                ],
            }
        ],
    }
    fill = overlay_fill.build_overlay_fill(
        packaging,
        4.0,
        template='editorial',
        subtitle_mode='single',
    )
    assert fill['screens']
    assert all(not s.get('secondary') for s in fill['screens'])


def test_build_overlay_fill_landscape_canvas_size_updates_scene_geometry():
    """Passing landscape canvas_size=(1920, 1080) sets scene_geometry canvas and disables portrait letterbox bars."""
    packaging = {
        'audience_language': 'en',
        'source_language': 'en',
        'title_lines': ['Landscape'],
        'cues': [{'start': 0.5, 'end': 3.0, 'text': 'Clean landscape framing.'}],
    }
    scenes = [Scene(id='s1', start=0.0, end=4.0)]
    fill = overlay_fill.build_overlay_fill(
        packaging,
        4.0,
        template='editorial',
        scenes=scenes,
        canvas_size=(1920, 1080),
    )
    geo = fill['scene_geometry']
    assert geo['canvas'] == [1920, 1080]
    assert geo['timeline'][0]['letterbox_bars']['top'] == 0.0
    assert geo['timeline'][0]['letterbox_bars']['bottom'] == 0.0


def test_paired_screens_rejects_non_finite_timestamps():
    """PackagingCue must reject NaN/Inf timestamps in paired_screens and pager must sanitize raw dicts."""
    import pytest
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        PackagingCue(
            start=0.0,
            end=3.0,
            text='Hello world.',
            paired_screens=[{'primary': 'Hello world.', 'secondary': '你好世界。', 't0': float('nan'), 't1': float('inf')}],
        )

    # Raw dict bypassing Pydantic must still produce finite timestamps in paginate_bilingual_cue
    pages = paginate_bilingual_cue(
        primary='Hello world.',
        secondary='你好世界。',
        t0=0.0,
        t1=3.0,
        paired_screens=[{'primary': 'Hello world.', 'secondary': '你好世界。', 't0': float('nan'), 't1': float('inf')}],
    )
    assert len(pages) == 1
    assert 0.0 <= pages[0].t0 < pages[0].t1 <= 3.05


def test_coalesce_short_latin_cues_preserves_paired_screens():
    """coalesce_short_latin_cues must not merge across cues carrying explicit paired_screens."""
    from backend.services.studio.speech_unit import coalesce_short_latin_cues

    cues = [
        {'start': 0.0, 'end': 0.4, 'text': 'Yeah.', 'original': '是的。'},
        {
            'start': 0.5,
            'end': 3.0,
            'text': 'We shipped the feature.',
            'original': '我们上线了功能。',
            'paired_screens': [{'primary': 'We shipped the feature.', 'secondary': '我们上线了功能。'}],
        },
    ]
    out = coalesce_short_latin_cues(cues)
    assert len(out) == 2
    assert out[0]['text'] == 'Yeah.'
    assert out[1]['paired_screens'] == [{'primary': 'We shipped the feature.', 'secondary': '我们上线了功能。'}]


def test_scene_trimming_invalidates_stale_paired_screens():
    """When scene trimming removes earlier speech, stale paired_screens must be discarded instead of resurrecting cut text."""
    packaging = {
        'audience_language': 'en',
        'source_language': 'zh',
        'title_lines': ['Trim'],
        'cues': [
            {
                'start': 0.0,
                'end': 6.0,
                'text': 'We started the project early. We shipped the feature.',
                'original': '我们很早启动项目。我们上线了功能。',
                'paired_screens': [
                    {'primary': 'We started the project early.', 'secondary': '我们很早启动项目。'},
                    {'primary': 'We shipped the feature.', 'secondary': '我们上线了功能。'},
                ],
            }
        ],
    }
    scenes = [Scene(id='s1', start=3.0, end=6.0)]
    fill = overlay_fill.build_overlay_fill(packaging, 3.0, template='editorial', scenes=scenes)
    combined_primary = ' '.join((s.get('primary') or {}).get('text', '') for s in fill['screens'])
    assert 'We started' not in combined_primary
    assert 'shipped' in combined_primary


def test_paired_page_identity_preserved_for_short_and_repeated_primary_text():
    """Scene-aware placement must preserve both short consecutive paired pages and duplicate primary text with distinct translations."""
    packaging = {
        'audience_language': 'en',
        'source_language': 'zh',
        'title_lines': ['Identity'],
        'cues': [
            {
                'start': 0.0,
                'end': 4.0,
                'text': 'Right. Right.',
                'original': '向右。对的。',
                'paired_screens': [
                    {'primary': 'Right.', 'secondary': '向右。', 't0': 0.0, 't1': 2.0},
                    {'primary': 'Right.', 'secondary': '对的。', 't0': 2.0, 't1': 4.0},
                ],
            }
        ],
    }
    scenes = [Scene(id='s1', start=0.0, end=4.0)]
    fill = overlay_fill.build_overlay_fill(packaging, 4.0, template='editorial', scenes=scenes)
    assert len(fill['screens']) == 2
    secs = [(s.get('secondary') or {}).get('text', '') for s in fill['screens']]
    assert secs == ['向右。', '对的。']


