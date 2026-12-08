"""v1.7.1 Track 2 regression tests: Windows Playwright/UserVars, Multilingual Packaging,
Subtitle Sync (#946), Camera Path Security Guard, and Traditional Chinese (#937).
"""
from __future__ import annotations

import asyncio
import json
import os
import subprocess
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest
from PIL import Image
from pydantic import ValidationError

from backend.services.platform_strategy import platform_strategy
from backend.services.studio import packaging, packaging_html, packaging_render, render, store
from backend.services.studio.models import Draft, OutputVariant, Packaging, Scene
from backend.services.studio.templates import user_vars
from backend.services.studio.templates.spec import TemplateSpec, TemplateVariableSpec
from backend.utils.bilibili_downloader import BilibiliDownloader
from backend.utils.speech_recognizer import LanguageCode, SpeechRecognitionConfig, SpeechRecognizer


# ---------------------------------------------------------------------------
# 1. PYTHON-FASTAPI-AQ: Windows Playwright under SelectorEventLoop policy
# ---------------------------------------------------------------------------


def test_aq_windows_playwright_uses_proactor_event_loop_under_selector_policy(tmp_path, monkeypatch):
    """On Windows, prepare_overlay must run capture on ProactorEventLoop even when the global policy is SelectorEventLoop."""
    if subprocess.run(['ffmpeg', '-version'], capture_output=True).returncode != 0:
        pytest.skip('ffmpeg unavailable')
    monkeypatch.setenv('AUTOCLIP_DATA_DIR', str(tmp_path))

    png = tmp_path / 'frame.png'
    subprocess.run(
        [
            'ffmpeg', '-hide_banner', '-y', '-f', 'lavfi',
            '-i', 'color=c=red@0.5:s=16x16:d=0.04,format=rgba',
            '-frames:v', '1', '-update', '1', str(png),
        ],
        check=True, capture_output=True,
    )
    png_bytes = png.read_bytes()

    base_loop_cls = type(asyncio.new_event_loop())

    class FakeSelectorLoop(base_loop_cls):
        """Simulates Windows SelectorEventLoop where subprocess creation raises NotImplementedError."""
        is_fake_proactor = False

    class FakeProactorLoop(base_loop_cls):
        """Simulates Windows ProactorEventLoop capable of spawning Playwright."""
        is_fake_proactor = True

    class FakeSelectorPolicy(asyncio.DefaultEventLoopPolicy):
        def new_event_loop(self):
            return FakeSelectorLoop()

    monkeypatch.setattr(packaging_html, '_is_windows', lambda: True)
    monkeypatch.setattr(asyncio, 'ProactorEventLoop', FakeProactorLoop, raising=False)
    old_policy = asyncio.get_event_loop_policy()
    asyncio.set_event_loop_policy(FakeSelectorPolicy())
    try:
        async def capture(count, _fps):
            running = asyncio.get_running_loop()
            if not getattr(running, 'is_fake_proactor', False):
                raise NotImplementedError('SelectorEventLoop cannot spawn subprocesses on Windows')
            return [{'index': 0, 'count': count, 'png': png_bytes}]

        job = packaging_html.prepare_overlay(
            'p-win-aq', 'editorial', None, 0.2,
            features={'pkg_templates_v1': True},
            capture=capture,
        )
    finally:
        asyncio.set_event_loop_policy(old_policy)

    assert job.downgraded is False
    assert job.failure_reason == 'none'
    assert job.path is not None and job.path.is_file()


# ---------------------------------------------------------------------------
# 2. PYTHON-FASTAPI-AK: user_vars.py Windows PermissionError retry + read lock
# ---------------------------------------------------------------------------


def _sample_spec() -> TemplateSpec:
    from backend.services.studio.templates import registry
    return registry.get('editorial').model_copy(update={
        'id': 't_vars',
        'variables': [
            TemplateVariableSpec(
                key='accent',
                label={'zh': '强调色', 'en': 'Accent'},
                kind='color',
                default='#5A8BFF',
            ),
        ],
    })


def test_ak_user_vars_retries_windows_permission_error_on_replace(tmp_path, monkeypatch):
    spec = _sample_spec()
    root = tmp_path / 'templates'
    attempts = {'n': 0}
    orig_replace = Path.replace

    def flaky_replace(self, target):
        attempts['n'] += 1
        if attempts['n'] <= 2:
            err = PermissionError('Access is denied')
            err.winerror = 5 if attempts['n'] == 1 else 32
            raise err
        return orig_replace(self, target)

    sleeps: list[float] = []
    monkeypatch.setattr(Path, 'replace', flaky_replace)
    monkeypatch.setattr('time.sleep', lambda sec: sleeps.append(sec))

    merged = user_vars.write_user_vars(spec, {'accent': '#FF6F59'}, user_root=root)
    assert merged['accent'] == '#FF6F59'
    assert attempts['n'] == 3
    assert len(sleeps) == 2
    assert user_vars.read_user_vars(spec.id, user_root=root) == {'accent': '#FF6F59'}


def test_ak_user_vars_read_all_waits_for_write_lock(tmp_path):
    root = tmp_path / 'templates'
    spec = _sample_spec()
    user_vars.write_user_vars(spec, {'accent': '#112233'}, user_root=root)

    entered = threading.Event()
    finished = threading.Event()
    result: dict = {}

    def reader():
        entered.set()
        result['data'] = user_vars.read_user_vars(spec.id, user_root=root)
        finished.set()

    with user_vars._write_lock:
        t = threading.Thread(target=reader)
        t.start()
        assert entered.wait(timeout=2.0)
        # While _write_lock is held, _read_all must block rather than reading concurrently on Windows.
        assert finished.wait(timeout=0.15) is False
    t.join(timeout=2.0)
    assert finished.is_set()
    assert result['data'] == {'accent': '#112233'}


def test_ak_user_vars_write_aborts_without_clobbering_on_locked_read(tmp_path, monkeypatch):
    root = tmp_path / 'templates'
    spec_a = _sample_spec().model_copy(update={'id': 't_other'})
    spec_b = _sample_spec().model_copy(update={'id': 't_current'})
    user_vars.write_user_vars(spec_a, {'accent': '#112233'}, user_root=root)

    vars_file = root / '.user-vars.json'
    before_text = vars_file.read_text(encoding='utf-8')

    attempts = {'n': 0}
    sleeps: list[float] = []
    orig_read_text = Path.read_text

    def locked_read_text(self, *args, **kwargs):
        if self == vars_file:
            attempts['n'] += 1
            err = PermissionError('Sharing violation')
            err.winerror = 32
            raise err
        return orig_read_text(self, *args, **kwargs)

    monkeypatch.setattr(Path, 'read_text', locked_read_text)
    monkeypatch.setattr('time.sleep', lambda sec: sleeps.append(sec))

    with pytest.raises(PermissionError):
        user_vars.write_user_vars(spec_b, {'accent': '#FF6F59'}, user_root=root)

    assert attempts['n'] == len(user_vars._REPLACE_DELAYS) + 1
    assert len(sleeps) == len(user_vars._REPLACE_DELAYS)

    # Read-only callers must still degrade safely to empty overrides / defaults.
    assert user_vars.read_user_vars(spec_a.id, user_root=root) == {}
    assert user_vars.resolved_vars(spec_a, user_root=root) == {'accent': '#5A8BFF'}

    # Non-lock OSError must abort write immediately without sleeping.
    sleeps.clear()

    def io_err_read_text(self, *args, **kwargs):
        if self == vars_file:
            raise OSError('transient I/O failure')
        return orig_read_text(self, *args, **kwargs)

    monkeypatch.setattr(Path, 'read_text', io_err_read_text)
    with pytest.raises(OSError):
        user_vars.write_user_vars(spec_b, {'accent': '#FF6F59'}, user_root=root)
    assert sleeps == []

    # Restore real read_text and verify existing overrides were never clobbered.
    monkeypatch.setattr(Path, 'read_text', orig_read_text)
    assert vars_file.read_text(encoding='utf-8') == before_text
    assert user_vars.read_user_vars(spec_a.id, user_root=root) == {'accent': '#112233'}
    assert user_vars.read_user_vars(spec_b.id, user_root=root) == {}


def test_ak_user_vars_write_recovers_after_transient_locked_read(tmp_path, monkeypatch):
    root = tmp_path / 'templates'
    spec_a = _sample_spec().model_copy(update={'id': 't_other'})
    spec_b = _sample_spec().model_copy(update={'id': 't_current'})
    user_vars.write_user_vars(spec_a, {'accent': '#112233'}, user_root=root)

    vars_file = root / '.user-vars.json'
    attempts = {'n': 0}
    sleeps: list[float] = []
    orig_read_text = Path.read_text

    def flaky_read_text(self, *args, **kwargs):
        if self == vars_file and attempts['n'] < 2:
            attempts['n'] += 1
            err = PermissionError('Sharing violation')
            err.winerror = 32
            raise err
        return orig_read_text(self, *args, **kwargs)

    monkeypatch.setattr(Path, 'read_text', flaky_read_text)
    monkeypatch.setattr('time.sleep', lambda sec: sleeps.append(sec))

    merged = user_vars.write_user_vars(spec_b, {'accent': '#FF6F59'}, user_root=root)
    assert merged == {'accent': '#FF6F59'}
    assert attempts['n'] == 2
    assert len(sleeps) == 2

    monkeypatch.setattr(Path, 'read_text', orig_read_text)
    assert user_vars.read_user_vars(spec_a.id, user_root=root) == {'accent': '#112233'}
    assert user_vars.read_user_vars(spec_b.id, user_root=root) == {'accent': '#FF6F59'}


# ---------------------------------------------------------------------------
# 3. #948 / #943 / #904: Multilingual packaging & OutputVariant schema sync
# ---------------------------------------------------------------------------


RU_LINES = [
    {'start': 0.0, 'end': 3.5, 'text': 'Привет друзья сегодня мы поговорим о будущем искусственного интеллекта'},
    {'start': 3.5, 'end': 7.0, 'text': 'Это важный разговор о том как технологии меняют нашу работу'},
]
RU_DRAFT = {'title': 'Будущее искусственного интеллекта', 'hook': ''}

PT_LINES = [
    {'start': 0.0, 'end': 3.5, 'text': 'Fala galera hoje a gente vai conversar sobre inteligência artificial para vocês'},
    {'start': 3.5, 'end': 7.0, 'text': 'O programa é ótimo e não precisa traduzir tudo para inglês automaticamente'},
]
PT_DRAFT = {'title': 'Inteligência artificial na prática', 'hook': ''}


@pytest.mark.parametrize('sample,expected', [
    (['Привет друзья, сегодня мы обсудим будущее технологий и искусственного интеллекта'], 'ru'),
    (['Привіт друзі, сьогодні ми поговоримо про майбутнє штучного інтелекту і технологій'], 'uk'),
    (['안녕하세요 여러분 오늘은 인공지능의 미래에 대해 이야기해보겠습니다'], 'ko'),
    (['مرحبا بكم في هذه المقابلة الجديدة حول الذكاء الاصطناعي'], 'ar'),
    (['नमस्ते दोस्तों आज हम आर्टिफिशियल इंटेलिजेंस के बारे में बात करेंगे'], 'hi'),
    (['สวัสดีครับ วันนี้เราจะมาพูดถึงอนาคตของปัญญาประดิษฐ์กันครับ'], 'th'),
    ([line['text'] for line in PT_LINES], 'pt'),
    (['Los subtítulos no coinciden con la explicación completa del vídeo en español para todos'], 'es'),
    (['Bonjour tout le monde, aujourd’hui nous allons parler de notre projet avec vous'], 'fr'),
    (['Hallo zusammen, heute sprechen wir über künstliche Intelligenz und die Zukunft für uns'], 'de'),
    (['This is a regular English podcast clip about startups and investors'], 'en'),
    (['今天聊聊为什么很多团队把剪辑流程做复杂了'], 'zh'),
    (['クラウドの専門資格にはいくつかレベルがあります'], 'ja'),
    (['سلام دوستان امروز درباره آینده هوش مصنوعی صحبت می‌کنیم'], 'fa'),
])
def test_multilingual_source_language_detection(sample, expected):
    assert packaging.source_language(sample) == expected


def test_948_russian_on_global_platforms_stays_russian_without_forced_translation():
    sent = []

    def fake_model(_prompt, payload):
        sent.append(payload)
        return {
            'title_lines': ['Будущее ИИ', 'меняет работу'],
            'accent_line': 1,
            'segments': [],
            'speakers': [],
            'tags': [],
            'highlights': [],
        }

    for platform in ('tiktok', 'youtube_shorts', 'instagram_reels'):
        sent.clear()
        result = packaging.build_packaging(RU_DRAFT, RU_LINES, platform_strategy(platform), call=fake_model)
        assert result['source_language'] == 'ru'
        assert result['audience_language'] == 'ru'
        assert result['fallback'] is False
        assert sent[0]['audience_language'] == 'ru'
        assert sent[0]['translate'] is False
        assert [c['text'] for c in result['cues']] == [l['text'] for l in RU_LINES]

    # Explicit override to 'en' still translates Russian -> English.
    sent.clear()
    en_res = packaging.build_packaging(
        {**RU_DRAFT, 'language': 'en'},
        RU_LINES,
        platform_strategy('tiktok'),
        call=lambda _p, payload: sent.append(payload) or {
            'title_lines': ['The future of AI'],
            'accent_line': 0,
            'segments': [
                {'from': 0, 'to': 0, 'text': 'Hello friends today we talk about the future of AI'},
                {'from': 1, 'to': 1, 'text': 'This is an important talk about how tech changes work'},
            ],
            'speakers': [], 'tags': [], 'highlights': [],
        },
    )
    assert en_res['audience_language'] == 'en'
    assert sent[0]['translate'] is True

    # Chinese platform (Douyin) still translates Russian -> Chinese.
    sent.clear()
    zh_res = packaging.build_packaging(
        RU_DRAFT,
        RU_LINES,
        platform_strategy('douyin'),
        call=lambda _p, payload: sent.append(payload) or {
            'title_lines': ['人工智能的未来'],
            'accent_line': 0,
            'segments': [
                {'from': 0, 'to': 0, 'text': '大家好今天我们来聊聊人工智能的未来'},
                {'from': 1, 'to': 1, 'text': '这是一场关于技术如何改变工作的重要对话'},
            ],
            'speakers': [], 'tags': [], 'highlights': [],
        },
    )
    assert zh_res['audience_language'] == 'zh'
    assert sent[0]['translate'] is True


def test_904_portuguese_on_youtube_shorts_keeps_portuguese_without_forced_english():
    sent = []

    def fake_model(_prompt, payload):
        sent.append(payload)
        return {
            'title_lines': ['IA na prática', 'sem tradução forçada'],
            'accent_line': 0,
            'segments': [],
            'speakers': [],
            'tags': [],
            'highlights': [],
        }

    result = packaging.build_packaging(PT_DRAFT, PT_LINES, platform_strategy('youtube_shorts'), call=fake_model)
    assert result['source_language'] == 'pt'
    assert result['audience_language'] == 'pt'
    assert sent[0]['translate'] is False
    assert [c['text'] for c in result['cues']] == [l['text'] for l in PT_LINES]


def test_948_render_needs_translation_and_unedited_cues_for_russian(monkeypatch):
    assert render._needs_translation('ru', RU_DRAFT['title'], RU_LINES) is False
    assert render._needs_translation('ru', 'English hook text', RU_LINES) is True

    def fake_text_json(_prompt, payload):
        assert payload['language'] == 'ru'
        return {'title': '', 'cues': [{'n': 1, 'text': 'Вторая строка переведена на русский'}]}

    monkeypatch.setattr(render, 'text_json', fake_text_json)
    draft = Draft(
        id='d_ru',
        title='English clip',
        language='ru',
        scenes=[Scene(id='s1', start=0.0, end=8.0)],
        packaging=Packaging(
            template='podcast_en',
            audience_language='ru',
            source_language='en',
            cues=[
                {'start': 0.0, 'end': 4.0, 'text': 'Ручная правка пользователя', 'original': 'First English line spoken here'},
                {'start': 4.0, 'end': 8.0, 'text': 'Second English line waiting for translation', 'original': 'Second English line waiting for translation'},
            ],
        ),
    )
    updated = render._translate_unedited_packaging_cues(draft, [])
    assert updated.packaging.cues[0].text == 'Ручная правка пользователя'
    assert updated.packaging.cues[1].text == 'Вторая строка переведена на русский'


def test_output_variant_accepts_cancelled_and_live_runtime_keys():
    variant = OutputVariant.model_validate({
        'id': 'v1',
        'draft_id': 'd1',
        'draft_revision': 1,
        'strategy_id': 'tiktok',
        'status': 'cancelled',
        'error_code': 'cancelled',
        'produced_by_attempt': 'att_1',
        'produced_by_plan': 'plan_1',
        'redone_by_attempt': 'att_2',
        'preparation_run_id': 'prep_1',
        'render_attempt_id': 'ra_1',
        'render_dispatch_claimed': True,
        'render_dispatch_instance': 'inst_1',
        'html_fallback': 'aspect_mismatch',
    })
    assert variant.status == 'cancelled'
    assert variant.error_code == 'cancelled'
    assert variant.produced_by_attempt == 'att_1'
    assert variant.render_dispatch_claimed is True
    assert variant.html_fallback == 'aspect_mismatch'
    # extra='forbid' still rejects genuinely unknown keys.
    with pytest.raises(ValidationError):
        OutputVariant.model_validate({
            'id': 'v1', 'draft_id': 'd1', 'draft_revision': 1, 'strategy_id': 'tiktok',
            'unknown_bogus_key': 123,
        })


# ---------------------------------------------------------------------------
# 4. #946: PTS normalization, sparse VFR FFV1 multi-scene seek, word_timing in ASS
# ---------------------------------------------------------------------------


def test_946_composite_tail_and_picture_only_reset_pts():
    graph, _label = packaging_html.composite_tail('base', 1, 1080, 1920, '')
    chains = graph.split(';')
    base_chain = next(c for c in chains if c.startswith('[base]'))
    ov_chain = next(c for c in chains if c.startswith('[1:v]'))
    assert 'setpts=PTS-STARTPTS' in base_chain
    assert 'setpts=PTS-STARTPTS' in ov_chain

    scene = Scene(id='s1', start=10.0, end=15.0)
    for layout in ('fit', 'blur', 'crop'):
        draft = Draft(id=f'd_{layout}', title='T', scenes=[scene], layout=layout)
        pic, label = packaging_render.picture_only(draft, scene, 1080, 1920)
        assert label == 'base'
        assert 'setpts=PTS-STARTPTS' in pic


def test_946_multi_scene_sparse_vfr_ffv1_overlay_keeps_exact_hold_frame(tmp_path, monkeypatch):
    """Scene 1 starting inside a sparse VFR FFV1 hold must show the active hold frame, not drop it or jump ahead."""
    if subprocess.run(['ffmpeg', '-version'], capture_output=True).returncode != 0:
        pytest.skip('ffmpeg unavailable')
    monkeypatch.setenv('AUTOCLIP_DATA_DIR', str(tmp_path))

    root = store.directory('p-sync-946')
    (root / 'raw').mkdir(parents=True)
    source = root / 'raw' / 'input.mp4'
    subprocess.run(
        [
            'ffmpeg', '-v', 'error',
            '-f', 'lavfi', '-i', 'color=c=black:s=90x160:r=30:d=8',
            '-f', 'lavfi', '-i', 'sine=f=440:d=8',
            '-shortest', '-pix_fmt', 'yuv420p', '-y', str(source),
        ],
        check=True, capture_output=True,
    )

    # Sparse VFR FFV1 overlay across 5s total clip (scene 0: 0..3s, scene 1: 3..5s):
    # red 0.0..2.0s (60 frames), green 2.0..3.667s (50 frames), blue 3.667..5.0s (40 frames)
    pngs = {}
    for color in ('red', 'green', 'blue'):
        p = tmp_path / f'{color}.png'
        subprocess.run(
            [
                'ffmpeg', '-v', 'error', '-f', 'lavfi',
                '-i', f'color=c={color}:s=90x160:d=0.04,format=rgba',
                '-frames:v', '1', '-update', '1', str(p),
            ],
            check=True, capture_output=True,
        )
        pngs[color] = p
    overlay = tmp_path / 'sparse_vfr_overlay.mkv'
    packaging_html.encode_ffv1([(pngs['red'], 60), (pngs['green'], 50), (pngs['blue'], 40)], overlay, fps=30, timeout=30)

    monkeypatch.setattr(
        packaging_html,
        'prepare_overlay',
        lambda *_a, **_kw: packaging_html.OverlayJob(
            overlay, 'editorial', False, 'none', 'none', 'completed',
            requested_template='editorial', duration_ms=5,
        ),
    )

    draft = Draft(
        id='d-sync',
        title='Sync',
        scenes=[
            Scene(id='s0', start=0.0, end=3.0),
            Scene(id='s1', start=4.0, end=6.0),
        ],
        subtitles=False,
        original_audio=True,
        aspect='original',
        layout='fit',
    )
    render.render_draft(
        'p-sync-946', source, draft, 'job-sync', lambda _p: None,
        html_template='editorial', features={'pkg_templates_v1': True},
    )
    out_mp4 = root / 'output' / 'studio' / 'job-sync.mp4'
    assert out_mp4.is_file()

    def sample_rgb(t_sec: float) -> tuple[int, int, int]:
        shot = tmp_path / f'sample_{t_sec:.2f}.png'
        subprocess.run(
            ['ffmpeg', '-v', 'error', '-ss', f'{t_sec:.2f}', '-i', str(out_mp4), '-frames:v', '1', '-y', str(shot)],
            check=True, capture_output=True,
        )
        return Image.open(shot).convert('RGB').getpixel((45, 30))

    # At output t=3.15s (0.15s into scene 1), overlay MUST still be GREEN (2.0..3.667s), NOT black and NOT blue!
    r1, g1, b1 = sample_rgb(3.15)
    assert g1 > 80 and r1 < 50 and b1 < 50, f'Expected GREEN at t=3.15s, got RGB={(r1, g1, b1)}'
    # At output t=3.90s (0.90s into scene 1), overlay MUST be BLUE (3.667..5.0s)!
    r2, g2, b2 = sample_rgb(3.90)
    assert b2 > 140 and r2 < 60 and g2 < 60, f'Expected BLUE at t=3.90s, got RGB={(r2, g2, b2)}'


def test_946_scene_ass_uses_word_timing_and_render_passes_it(tmp_path, monkeypatch):
    pack = Packaging(
        template='podcast_en',
        audience_language='en',
        source_language='en',
        style='pop',
        cues=[{'start': 10.0, 'end': 12.0, 'text': 'Hello world'}],
    )
    scenes = [Scene(id='s0', start=10.0, end=12.0)]
    word_timing = [
        {
            'start': 10.0,
            'end': 12.0,
            'text': 'Hello world',
            'words': [
                {'text': 'Hello', 'start': 10.0, 'end': 10.25},
                {'text': 'world', 'start': 11.40, 'end': 11.90},
            ],
        }
    ]
    ass = packaging_render.scene_ass(pack, scenes, 0, word_timing=word_timing)
    dialogues = [line for line in ass.splitlines() if line.startswith('Dialogue:')]
    # Second word 'world' must start at 1.40s into the scene (ASR word start 11.40 - 10.0), not ~1.00s!
    assert any(',0:00:01.40,' in line for line in dialogues), dialogues

    # Verify render.render_draft loads project word_timing and passes it to packaging_render.scene_ass.
    if subprocess.run(['ffmpeg', '-version'], capture_output=True).returncode != 0:
        pytest.skip('ffmpeg unavailable')
    monkeypatch.setenv('AUTOCLIP_DATA_DIR', str(tmp_path))
    root = store.directory('p-wt-946')
    (root / 'raw').mkdir(parents=True)
    source = root / 'raw' / 'input.mp4'
    subprocess.run(
        ['ffmpeg', '-v', 'error', '-f', 'lavfi', '-i', 'color=c=black:s=90x160:r=30:d=13', '-pix_fmt', 'yuv420p', '-y', str(source)],
        check=True, capture_output=True,
    )
    monkeypatch.setattr(packaging_html, 'load_project_word_timing', lambda _pid: word_timing)
    seen_wt = []
    real_scene_ass = packaging_render.scene_ass

    def spy_scene_ass(*args, **kwargs):
        wt = kwargs.get('word_timing') if 'word_timing' in kwargs else (args[3] if len(args) > 3 else None)
        seen_wt.append(wt)
        return real_scene_ass(*args, **kwargs)

    monkeypatch.setattr(packaging_render, 'scene_ass', spy_scene_ass)
    draft = Draft(
        id='d-wt', title='WT', scenes=scenes, subtitles=True, original_audio=False,
        aspect='original', layout='fit', packaging=pack,
    )
    render.render_draft('p-wt-946', source, draft, 'job-wt', lambda _p: None)
    assert seen_wt and seen_wt[0] == word_timing


# ---------------------------------------------------------------------------
# 5. Security fix: Draft.creator_pack["camera_path"] project containment
# ---------------------------------------------------------------------------


def test_security_camera_path_rejects_traversal_symlinks_and_outside_files(tmp_path, monkeypatch):
    monkeypatch.setenv('AUTOCLIP_DATA_DIR', str(tmp_path))
    project_id = 'p-sec-cam'
    proj_dir = store.directory(project_id)
    (proj_dir / 'raw').mkdir(parents=True)

    valid_cam = proj_dir / 'raw' / 'cam.mp4'
    valid_cam.write_bytes(b'valid-camera')

    outside_file = tmp_path / 'secret.mp4'
    outside_file.write_bytes(b'secret-outside')

    symlink_inside = proj_dir / 'raw' / 'evil_link.mp4'
    symlink_inside.symlink_to(outside_file)

    traversal = str(proj_dir / 'raw' / '..' / '..' / '..' / 'secret.mp4')

    assert render._resolve_project_camera_path(project_id, str(valid_cam)) == valid_cam.resolve()
    assert render._resolve_project_camera_path(project_id, 'raw/cam.mp4') == valid_cam.resolve()
    assert render._resolve_project_camera_path(project_id, str(outside_file)) is None
    assert render._resolve_project_camera_path(project_id, traversal) is None
    assert render._resolve_project_camera_path(project_id, '../secret.mp4') is None
    assert render._resolve_project_camera_path(project_id, str(symlink_inside)) is None
    assert render._resolve_project_camera_path(project_id, 'raw/evil_link.mp4') is None
    assert render._resolve_project_camera_path(project_id, '/etc/passwd') is None


def test_security_render_draft_never_passes_outside_camera_path_to_ffmpeg(tmp_path, monkeypatch):
    if subprocess.run(['ffmpeg', '-version'], capture_output=True).returncode != 0:
        pytest.skip('ffmpeg unavailable')
    import shutil
    monkeypatch.setenv('AUTOCLIP_DATA_DIR', str(tmp_path))
    catalog_tpl = Path(__file__).resolve().parents[2] / 'templates-catalog' / 'streamer_split'
    if not catalog_tpl.is_dir():
        pytest.skip('streamer_split template catalog missing')
    shutil.copytree(catalog_tpl, tmp_path / 'templates' / 'streamer_split')
    project_id = 'p-sec-render'
    root = store.directory(project_id)
    (root / 'raw').mkdir(parents=True)
    source = root / 'raw' / 'input.mp4'
    outside = tmp_path / 'outside_secret.mp4'
    subprocess.run(
        ['ffmpeg', '-v', 'error', '-f', 'lavfi', '-i', 'testsrc2=s=160x90:r=30:d=2', '-pix_fmt', 'yuv420p', '-y', str(source)],
        check=True, capture_output=True,
    )
    outside.write_bytes(source.read_bytes())

    overlay = tmp_path / 'ov.mp4'
    subprocess.run(
        ['ffmpeg', '-v', 'error', '-f', 'lavfi', '-i', 'color=c=white@0.2:s=90x160:r=30:d=2,format=rgba', '-y', str(overlay)],
        check=True, capture_output=True,
    )
    monkeypatch.setattr(
        packaging_html,
        'prepare_overlay',
        lambda *_a, **_kw: packaging_html.OverlayJob(
            overlay, 'streamer_split', False, 'none', 'none', 'completed',
            requested_template='streamer_split', duration_ms=5,
        ),
    )

    from backend.services import video_encoder
    commands = []
    real_run = video_encoder.run_with_fallback

    def spy_run(build, run):
        commands.append(build('libx264'))
        return real_run(build, run)

    monkeypatch.setattr(video_encoder, 'run_with_fallback', spy_run)
    draft = Draft(
        id='d-sec',
        title='Sec',
        scenes=[Scene(id='s1', start=0.0, end=0.5)],
        subtitles=False,
        original_audio=False,
        aspect='portrait',
        layout='fit',
        creator_pack={'camera_mode': 'separate', 'camera_path': str(outside)},
    )
    render.render_draft(
        project_id, source, draft, 'job-sec', lambda _p: None,
        html_template='streamer_split', features={'pkg_templates_v1': True},
    )
    assert commands
    flat_inputs = [cmd[i + 1] for cmd in commands for i, tok in enumerate(cmd) if tok == '-i']
    assert str(outside) not in flat_inputs
    assert str(outside.resolve()) not in flat_inputs


# ---------------------------------------------------------------------------
# 6. #937: Simplified Chinese Whisper initial_prompt & Bilibili subtitle priority
# ---------------------------------------------------------------------------


def test_937_faster_whisper_passes_simplified_initial_prompt_for_zh(tmp_path, monkeypatch):
    import sys
    import types
    from backend.services import whisper_runtime

    monkeypatch.setenv('AUTOCLIP_DATA_DIR', str(tmp_path))
    monkeypatch.setenv('AUTOCLIP_WHISPER_IN_PROCESS', '1')
    monkeypatch.setattr(whisper_runtime, 'is_installed', lambda: True)
    monkeypatch.setattr(whisper_runtime, 'ensure_on_path', lambda: None)
    monkeypatch.setattr(whisper_runtime, 'get_models_dir', lambda: tmp_path / 'models')

    recorded_calls: list[dict] = []

    class FakeModel:
        def __init__(self, *args, **kwargs):
            pass

        def transcribe(self, audio, **kwargs):
            recorded_calls.append(kwargs)
            seg = SimpleNamespace(start=0.0, end=1.0, text='你好世界', words=[])
            return iter([seg]), SimpleNamespace(language=kwargs.get('language') or 'zh', duration=1.0)

    fake_mod = types.ModuleType('faster_whisper')
    fake_mod.WhisperModel = FakeModel
    monkeypatch.setitem(sys.modules, 'faster_whisper', fake_mod)

    from backend.services import whisper_model_manager
    mgr = SimpleNamespace(model_configs={}, get_local_model_path=lambda _m: None)
    monkeypatch.setattr(whisper_model_manager, 'get_model_manager', lambda: mgr)

    video = tmp_path / 'clip.mp4'
    video.write_bytes(b'fake-video')
    rec = SpeechRecognizer()

    # Simplified Chinese ('zh') -> must pass Simplified Chinese initial_prompt.
    rec._generate_subtitle_whisper_local(video, tmp_path / 'zh.srt', SpeechRecognitionConfig(language=LanguageCode.CHINESE_SIMPLIFIED))
    assert recorded_calls[-1]['language'] == 'zh'
    prompt = recorded_calls[-1].get('initial_prompt') or ''
    assert '简体' in prompt

    # Traditional Chinese ('zh-TW') -> must NOT force Simplified Chinese initial_prompt.
    rec._generate_subtitle_whisper_local(video, tmp_path / 'zhtw.srt', SpeechRecognitionConfig(language=LanguageCode.CHINESE_TRADITIONAL))
    assert recorded_calls[-1]['language'] == 'zh'
    assert not recorded_calls[-1].get('initial_prompt')

    # English ('en') and AUTO -> must NOT pass Simplified Chinese initial_prompt.
    rec._generate_subtitle_whisper_local(video, tmp_path / 'en.srt', SpeechRecognitionConfig(language=LanguageCode.ENGLISH))
    assert 'initial_prompt' not in recorded_calls[-1]
    rec._generate_subtitle_whisper_local(video, tmp_path / 'auto.srt', SpeechRecognitionConfig(language=LanguageCode.AUTO))
    assert 'initial_prompt' not in recorded_calls[-1]


def test_937_bilibili_downloader_prefers_simplified_chinese_over_traditional(tmp_path):
    dl = BilibiliDownloader(download_dir=tmp_path)
    # zh-HK sorts alphabetically BEFORE zh-Hans! Without explicit priority, glob/sorted picks zh-HK.
    (tmp_path / 'demo.zh-HK.srt').write_text('1\n00:00:00,000 --> 00:00:01,000\n繁體字幕\n', encoding='utf-8')
    (tmp_path / 'demo.zh-Hant.srt').write_text('1\n00:00:00,000 --> 00:00:01,000\n繁體字幕\n', encoding='utf-8')
    (tmp_path / 'demo.zh-Hans.srt').write_text('1\n00:00:00,000 --> 00:00:01,000\n简体字幕\n', encoding='utf-8')

    chosen = dl._find_downloaded_subtitle('demo')
    assert chosen is not None and chosen.name == 'demo.zh-Hans.srt'

    # Also verify zh-CN beats zh-Hant and zh-TW.
    d2 = tmp_path / 'case2'
    d2.mkdir()
    dl2 = BilibiliDownloader(download_dir=d2)
    (d2 / 'ep2.zh-Hant.srt').write_text('1\n00:00:00,000 --> 00:00:01,000\n繁體\n', encoding='utf-8')
    (d2 / 'ep2.zh-TW.srt').write_text('1\n00:00:00,000 --> 00:00:01,000\n繁體\n', encoding='utf-8')
    (d2 / 'ep2.zh-CN.srt').write_text('1\n00:00:00,000 --> 00:00:01,000\n简体\n', encoding='utf-8')
    chosen2 = dl2._find_downloaded_subtitle('ep2')
    assert chosen2 is not None and chosen2.name == 'ep2.zh-CN.srt'
