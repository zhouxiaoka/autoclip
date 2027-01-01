"""ASS packaging layer and the interview window layout (synthetic media, no model calls)."""
import re
import subprocess

import pytest
from PIL import Image, ImageChops

from backend.services.studio import packaging_render as pr
from backend.services.studio.models import Draft, Packaging, Scene


def _packaging(**overrides):
    body = {
        'template': 'interview_zh', 'audience_language': 'zh', 'source_language': 'en',
        'title_lines': ['好的投资人', '应该像飞行教练'], 'title_accent_line': 1,
        'cues': [{'start': 10.0, 'end': 12.0, 'text': '第一句', 'original': 'first line'},
                 {'start': 30.0, 'end': 32.0, 'text': '第二句', 'original': 'second line'}],
        'speakers': [{'at': 10.0, 'name': 'Sam Altman', 'role': 'OpenAI CEO'}],
        'tags': [{'at': 30.2, 'text': '飞行教练'}],
    }
    return Packaging.model_validate({**body, **overrides})


SCENES = [Scene(id='a', label='a', start=10, end=13), Scene(id='b', label='b', start=30, end=33)]


def _dialogues(text):
    return [line for line in text.splitlines() if line.startswith('Dialogue:')]


def test_events_are_clipped_to_each_scene_on_its_own_clock():
    first, second = pr.scene_ass(_packaging(), SCENES, 0), pr.scene_ass(_packaging(), SCENES, 1)
    assert any('第一句' in line and ',0:00:00.00,0:00:02.00,' in line for line in _dialogues(first))
    assert not any('第二句' in line for line in _dialogues(first))
    assert any('第二句' in line and ',0:00:00.00,0:00:02.00,' in line for line in _dialogues(second))
    joined = ''.join(_dialogues(first) + _dialogues(second))
    assert '应该像飞行教练' not in joined and '好的投资人' not in joined


def test_nameplate_appears_once_where_the_speaker_first_talks():
    first, second = pr.scene_ass(_packaging(), SCENES, 0), pr.scene_ass(_packaging(), SCENES, 1)
    assert sum('Sam Altman' in line for line in _dialogues(first)) == 1
    assert not any('Sam Altman' in line for line in _dialogues(second))
    plate = next(line for line in _dialogues(first) if 'Sam Altman' in line)
    assert 'PlateName' in plate and '\\an7' in plate  # left-anchored lower third, not over the face


def test_tags_can_be_switched_off_and_burned_sources_have_no_caption_layer():
    doc = pr.scene_ass(_packaging(tags_enabled=False), SCENES, 1)
    assert not any('Tag' in line.split(',')[3] for line in _dialogues(doc))
    burned = pr.scene_ass(_packaging(cues=[], burned_captions=True), SCENES, 0)
    assert not any(line.split(',')[3] in ('Caption', 'Original') for line in _dialogues(burned))


@pytest.mark.parametrize('style', ['classic', 'boxed'])
@pytest.mark.parametrize('translated', [False, True])
def test_burned_picture_is_not_obscured_by_tags_or_nameplates(tmp_path, style, translated):
    """Decorative overlays must preserve every pixel of a hard-subtitled picture."""
    source = tmp_path / 'hard-subtitled.mp4'
    subprocess.run(['ffmpeg', '-v', 'error', '-f', 'lavfi', '-i',
                    'testsrc2=s=640x480:d=3:r=30', '-vf',
                    'drawbox=x=0:y=ih*0.75:w=iw:h=ih*0.25:color=white:t=fill',
                    '-pix_fmt', 'yuv420p', '-y', str(source)], check=True)
    scene = Scene(id='a', label='a', start=0, end=3)
    cues = [{'start': 0.2, 'end': 2.8, 'text': '翻译字幕放在画面之外，保留原视频的字幕和内容', 'original': ''}] if translated else []
    packaging = _packaging(style=style, burned_captions=True, cues=cues,
                           speakers=[{'at': 0.2, 'name': 'Sam Altman', 'role': 'OpenAI CEO'}],
                           tags=[{'at': 0.5, 'text': '原字幕需要完整保留'}])
    pictures = []
    for name, config in [('plain', packaging.model_copy(update={'speakers': [], 'tags': []})),
                         ('decorated', packaging)]:
        ass = tmp_path / f'{name}.ass'
        ass.write_text(pr.scene_ass(config, [scene], 0), encoding='utf-8')
        draft = Draft(id=name, title='T', scenes=[scene], aspect='portrait',
                      layout='window', packaging=config)
        graph, label = pr.scene_video_graph(draft, scene, 0, ass, 1080, 1920)
        frame = tmp_path / f'{name}.png'
        subprocess.run(['ffmpeg', '-v', 'error', '-threads', '1', '-i', str(source),
                        '-filter_complex_threads', '1', '-filter_complex', graph,
                        '-map', f'[{label}]', '-ss', '1', '-frames:v', '1', '-y', str(frame)], check=True)
        pictures.append(Image.open(frame).convert('RGB'))
    difference = ImageChops.difference(*pictures)
    assert difference.crop((0, pr.WIN_Y, pr.W, pr.WIN_Y + pr.WIN_H)).getbbox() is None
    assert difference.crop((0, pr.WIN_Y + pr.WIN_H, pr.W, pr.H)).getbbox() is not None


@pytest.mark.parametrize('style', ['classic', 'boxed'])
@pytest.mark.parametrize('original', ['', 'and Sora and we now have a very relentless focus on being this intelligent service'])
def test_interview_decorations_preserve_our_two_line_captions(tmp_path, style, original):
    """A normal subtitle-free source still needs room for generated caption lines."""
    source = tmp_path / 'interview.mp4'
    subprocess.run(['ffmpeg', '-v', 'error', '-threads', '1', '-f', 'lavfi', '-i',
                    'color=c=0x6E7F8F:s=640x480:d=3:r=10', '-threads', '1',
                    '-pix_fmt', 'yuv420p', '-y', str(source)], check=True)
    scene = Scene(id='a', label='a', start=0, end=3)
    packaging = _packaging(style=style, burned_captions=False,
                           cues=[{'start': 0.2, 'end': 2.8, 'text': '现在只专注于面向用户的高度智能服务。', 'original': original}],
                           speakers=[{'at': 0.2, 'name': 'Sam Altman', 'role': 'OpenAI CEO'}],
                           tags=[{'at': 0.5, 'text': '唯一专注的事'}])
    assert any('\\N' in line and ',Caption' in line for line in _dialogues(pr.scene_ass(packaging, [scene], 0)))
    pictures = []
    for name, config in [('plain', packaging.model_copy(update={'speakers': [], 'tags': []})),
                         ('decorated', packaging)]:
        ass = tmp_path / f'{name}.ass'
        ass.write_text(pr.scene_ass(config, [scene], 0), encoding='utf-8')
        draft = Draft(id=name, title='T', scenes=[scene], aspect='portrait', layout='window', packaging=config)
        graph, label = pr.scene_video_graph(draft, scene, 0, ass, 1080, 1920)
        frame = tmp_path / f'{name}.png'
        subprocess.run(['ffmpeg', '-v', 'error', '-threads', '1', '-i', str(source),
                        '-filter_complex_threads', '1', '-filter_complex', graph,
                        '-map', f'[{label}]', '-ss', '1', '-frames:v', '1', '-threads', '1', '-y', str(frame)], check=True)
        pictures.append(Image.open(frame).convert('RGB'))
    difference = ImageChops.difference(*pictures)
    # Include the picture, the two caption lines and the bilingual original below it.
    assert difference.crop((0, pr.WIN_Y, pr.W, pr.WIN_Y + pr.WIN_H + 200)).getbbox() is None
    assert difference.crop((0, pr.WIN_Y + pr.WIN_H + 200, pr.W, pr.H)).getbbox() is not None


def test_podcast_captions_show_at_most_three_words_with_the_active_word_highlighted():
    podcast = _packaging(template='podcast_en', audience_language='en', title_lines=['Great investors'],
                         cues=[{'start': 10.0, 'end': 12.0, 'text': 'a good investor is a flight instructor', 'original': ''}], tags=[])
    words = [line for line in _dialogues(pr.scene_ass(podcast, SCENES, 0)) if ',Words,' in line]
    assert words
    for line in words:
        visible = re.sub(r'\{[^}]*\}', ' ', line.split(',,0,0,0,,', 1)[1]).split()
        assert len(visible) <= 3
    assert all(pr.ACCENT in line for line in words)


LONG = '这些年把同样的能量，带给了无数创始人，而且这种手把手的方式一直延续到今天，影响了整整一代人'


@pytest.mark.parametrize('template, style', [('interview_zh', 'classic'), ('interview_zh', 'boxed'), ('interview_zh', 'spotlight'),
                                             ('podcast_en', 'pop'), ('podcast_en', 'boxed'), ('podcast_en', 'cinematic')])
def test_every_style_keeps_captions_within_two_lines_and_renders(tmp_path, template, style):
    interview = template == 'interview_zh'
    text = LONG if interview else 'and brought exactly the same energy to a great many YC founders over the years, and that shaped a generation'
    packaging = _packaging(template=template, audience_language='zh' if interview else 'en', style=style,
                           title_lines=['好的投资人', '应该像飞行教练'] if interview else ['Great investors'],
                           cues=[{'start': 0.2, 'end': 2.8, 'text': text, 'original': 'the original English line that is fairly long as well' if interview else ''}],
                           speakers=[{'at': 0.2, 'name': 'Sam Altman', 'role': 'OpenAI CEO'}],
                           tags=[{'at': 0.5, 'text': '手把手'}] if interview else [], highlights=[] if interview else [{'at': 0.2, 'text': 'energy'}])
    doc = pr.scene_ass(packaging, [Scene(id='a', label='a', start=0, end=3)], 0)
    for line in _dialogues(doc):
        name = line.split(',')[3]
        if name in ('Caption', 'CaptionBox', 'Original'):
            body = re.sub(r'\{[^}]*\}', '', line.split(',,0,0,0,,', 1)[1])
            assert body.count('\\N') <= 1, (style, body)
    source = tmp_path / 'source.mp4'
    subprocess.run(['ffmpeg', '-v', 'error', '-f', 'lavfi', '-i', 'testsrc2=s=640x360:d=4:r=30', '-pix_fmt', 'yuv420p', '-y', str(source)], check=True)
    scene = Scene(id='a', label='a', start=0, end=3)
    draft = Draft(id='d', title='T', scenes=[scene], aspect='portrait', layout='window' if interview else 'blur', packaging=packaging)
    ass = tmp_path / '0.ass'
    ass.write_text(doc, encoding='utf-8')
    graph, label = pr.scene_video_graph(draft, scene, 0, ass, 1080, 1920)
    frame = tmp_path / 'frame.png'
    subprocess.run(['ffmpeg', '-v', 'error', '-t', '3', '-i', str(source), '-filter_complex', graph,
                    '-map', f'[{label}]', '-ss', '1', '-frames:v', '1', '-y', str(frame)], check=True)
    assert Image.open(frame).size == (1080, 1920)


def test_long_title_lines_are_not_burned_into_the_clip():
    text = 'AI无法替代视频编辑的关键：'
    other = '边干边学理解观众偏好需数月积累'
    doc = pr.scene_ass(_packaging(title_lines=[text, other]), SCENES, 0)
    assert not any(line.split(',')[3] in ('Title', 'TitleAccent', 'Hook') for line in _dialogues(doc))
    assert text not in doc and other not in doc
    assert any('第一句' in line for line in _dialogues(doc))


def test_interview_window_renders_title_canvas_and_window(tmp_path):
    source = tmp_path / 'source.mp4'
    subprocess.run(['ffmpeg', '-v', 'error', '-f', 'lavfi', '-i', 'testsrc2=s=640x360:d=4:r=30', '-pix_fmt', 'yuv420p', '-y', str(source)], check=True)
    scene = Scene(id='a', label='a', start=0, end=3)
    draft = Draft(id='d', title='T', scenes=[scene], aspect='portrait', layout='window',
                  packaging=_packaging(cues=[{'start': 0.5, 'end': 2.5, 'text': '第一句', 'original': 'first line'}], speakers=[], tags=[]))
    ass = tmp_path / '0.ass'
    ass.write_text(pr.scene_ass(draft.packaging, draft.scenes, 0), encoding='utf-8')
    graph, label = pr.scene_video_graph(draft, scene, 0, ass, 1080, 1920)
    frame = tmp_path / 'frame.png'
    subprocess.run(['ffmpeg', '-v', 'error', '-ss', '0', '-t', '3', '-i', str(source), '-filter_complex', graph,
                    '-map', f'[{label}]', '-ss', '1.5', '-frames:v', '1', '-y', str(frame)], check=True)
    image = Image.open(frame).convert('RGB')
    assert image.size == (1080, 1920)
    assert image.getpixel((20, 1700)) == image.getpixel((1060, 1800))  # plain canvas below the window
    title_region = image.crop((200, 150, 880, 400))
    assert max(max(px) for px in title_region.getdata()) < 48  # canvas only; the title stays on the cover
    window_row = [image.getpixel((x, pr.WIN_Y + 200)) for x in range(0, 1080, 60)]
    assert len(set(window_row)) > 3  # the source picture fills the 4:3 window


def test_the_palette_colours_accents_and_keeps_pill_text_readable():
    lemon = pr.scene_ass(_packaging(palette='lemon', style='boxed'), SCENES, 1)
    assert '&H003CDCF4' in lemon  # lemon F4DC3C in ASS BGR order
    pill = next(line for line in lemon.splitlines() if line.startswith('Style: TagPill'))
    assert pill.split(',')[3] == pr.INK  # dark text on a light accent
    azure = pr.scene_ass(_packaging(), SCENES, 1)
    assert '&H00FF8B5A' in azure and '&H003CDCF4' not in azure
    draft = Draft(id='d', title='T', scenes=SCENES[:1], aspect='portrait', layout='window', packaging=_packaging(palette='mint'))
    graph, _ = pr.scene_video_graph(draft, SCENES[0], 0, pr.FONT_DIR / 'x.ass', 1080, 1920)
    assert 'color=c=0x111917' in graph and 'color=c=0x46D3A6' in graph
def test_packaged_cjk_loads_bundled_font_in_real_ffmpeg(tmp_path):
    """A successful encode can still draw tofu when the font provider rejects a family."""
    import shutil

    from backend.services.publish_export import _escape_filter_path
    from backend.utils.ffmpeg_utils import get_ffmpeg_path

    ffmpeg = get_ffmpeg_path()
    if not shutil.which(ffmpeg):
        pytest.skip('ffmpeg unavailable')
    scene = Scene(id='font', start=0, end=1)
    value = Packaging(template='podcast_en', audience_language='zh',
                      title_lines=['中文字体测试'],
                      cues=[{'start':0, 'end':1, 'text':'字幕应显示中文'}])
    ass = tmp_path / 'cjk.ass'
    ass.write_text(pr.scene_ass(value, [scene], 0), encoding='utf-8')
    graph = f"ass={_escape_filter_path(ass)}:fontsdir={_escape_filter_path(pr.FONT_DIR)}"
    result = subprocess.run([ffmpeg, '-v', 'verbose', '-f', 'lavfi', '-i',
                             'color=black:s=1080x1920:d=1', '-vf', graph,
                             '-frames:v', '1', '-f', 'null', '-'],
                            capture_output=True, text=True, timeout=30, check=False)
    assert result.returncode == 0, result.stderr
    selections = '\n'.join(line for line in result.stderr.splitlines() if 'fontselect:' in line)
    assert 'NotoSansSC-Medium' in selections, selections
    assert 'NotoSansSC.ttf' not in selections, selections
    assert 'failed to find any fallback' not in selections, selections
    assert pr.FONT == 'Noto Sans SC Medium'
    assert 'Noto Sans SC Medium' in ass.read_text(encoding='utf-8')
    assert 'Noto Sans SC Thin' not in ass.read_text(encoding='utf-8')


@pytest.mark.parametrize('at,fit', [(0.25, False), (0.75, True), (1.25, False)])
def test_interview_window_preserves_slide_edges_only_during_fit_shots(tmp_path, at, fit):
    # Side markers stand for text at the edges of an inserted quote card.
    # This track is scene-relative even when the source scene starts later.
    source = tmp_path / 'edge-markers.png'
    image = Image.new('RGB', (1920, 1080), (128, 128, 128))
    image.paste((255, 0, 0), (0, 0, 200, 1080))
    image.paste((0, 255, 0), (1720, 0, 1920, 1080))
    image.save(source)
    scene = Scene(id='slide', start=10, end=12, crop_x=.5, crop_track=[
        {'start': 0, 'crop_x': .5, 'mode': 'crop'},
        {'start': .5, 'crop_x': .5, 'mode': 'fit'},
        {'start': 1, 'crop_x': .5, 'mode': 'crop'},
    ])
    draft = Draft(id='d', title='T', scenes=[scene], aspect='portrait', layout='window',
                  packaging=_packaging(title_lines=[], cues=[], speakers=[], tags=[]))
    ass = tmp_path / 'scene.ass'
    ass.write_text(pr.scene_ass(draft.packaging, draft.scenes, 0), encoding='utf-8')
    graph, label = pr.scene_video_graph(draft, scene, 0, ass, 1080, 1920)
    frame = tmp_path / 'frame.png'
    subprocess.run(['ffmpeg', '-v', 'error', '-threads', '1', '-loop', '1', '-i', str(source),
                    '-filter_complex_threads', '1', '-filter_complex', graph, '-map', f'[{label}]',
                    '-ss', str(at), '-frames:v', '1', '-threads', '1', '-y', str(frame)],
                   check=True, timeout=30)
    rendered = Image.open(frame).convert('RGB')
    left = rendered.getpixel((40, pr.WIN_Y + pr.WIN_H // 2))
    right = rendered.getpixel((1040, pr.WIN_Y + pr.WIN_H // 2))
    if fit:
        assert left[0] > 200 and left[1] < 40, 'left edge of quote card was cropped'
        assert right[1] > 200 and right[0] < 40, 'right edge of quote card was cropped'
    else:
        assert all(abs(channel - 128) < 5 for pixel in (left, right) for channel in pixel)


def test_re_render_of_an_old_empty_fallback_recovers_source_without_mutating_draft(monkeypatch):
    from backend.services.studio import render
    from backend.services.studio.models import Draft
    draft = Draft(id='old', title='Old output', scenes=[{'id': 's', 'start': 0, 'end': 3}],
                  packaging=_packaging(cues=[], fallback=True, burned_captions=False))
    monkeypatch.setattr(render, '_load_srt_entries', lambda _: [
        {'start_time': '00:00:00,000', 'end_time': '00:00:03,000', 'text': 'The original source words.'}])
    warnings = []
    recovered = render.recover_empty_packaging('project', draft, warnings)
    assert [c.text for c in recovered.packaging.cues] == ['The original source words.']
    assert draft.packaging.cues == []
    assert warnings == ['包装未能完整生成，已使用原字幕']
    burned = draft.model_copy(update={'packaging': draft.packaging.model_copy(update={'burned_captions': True})})
    assert render.recover_empty_packaging('project', burned, []) is burned


def _title_dialogues(text):
    return [line for line in _dialogues(text) if any(token in line for token in (',Title,', ',TitleAccent,', ',Hook,'))]


def test_issue_367_template_captions_can_be_switched_off():
    on = pr.scene_ass(_packaging(), SCENES, 0)
    off = pr.scene_ass(_packaging(captions_enabled=False), SCENES, 0)
    assert '第一句' in on
    assert '第一句' not in off and 'first line' not in off
    assert '好的投资人' not in off and '应该像飞行教练' not in off
    assert _packaging().captions_enabled is True  # saved drafts keep captions
    assert _title_dialogues(on) == _title_dialogues(off) == []
    assert any('Sam Altman' in line and 'PlateName' in line for line in _dialogues(on))


def test_classic_templates_do_not_burn_a_title_card():
    """Interview, podcast and cinematic clips keep captions and nameplates, not a title card."""
    scenes = [Scene(id='s', label='s', start=0, end=8)]
    interview = _packaging(
        cues=[{'start': 1.0, 'end': 3.0, 'text': '字幕正文', 'original': 'caption line'}],
        speakers=[{'at': 1.0, 'name': 'Sam Altman', 'role': 'OpenAI CEO'}],
    )
    podcast = _packaging(
        template='podcast_en', audience_language='en', style='cinematic',
        title_lines=['Great investors', 'teach you to fly'],
        cues=[{'start': 1.0, 'end': 3.0, 'text': 'Spoken line'}], speakers=[], tags=[],
    )
    for on_pack in (interview, podcast):
        off_pack = on_pack.model_copy(update={'captions_enabled': False})
        on = pr.scene_ass(on_pack, scenes, 0)
        off = pr.scene_ass(off_pack, scenes, 0)
        burned = pr.scene_ass(off_pack, scenes, 0, titles_only=True)
        assert _title_dialogues(on) == _title_dialogues(off) == _dialogues(burned) == []
        assert not any(',Plate' in line or ',Tag,' in line or ',TagPill,' in line for line in _dialogues(burned))
        for line in on_pack.title_lines:
            assert line not in on and line not in off
    assert '字幕正文' in pr.scene_ass(interview, scenes, 0)
    assert 'Sam Altman' in pr.scene_ass(interview, scenes, 0)
    assert '字幕正文' not in pr.scene_ass(interview.model_copy(update={'captions_enabled': False}), scenes, 0)
    assert 'Spoken line' in pr.scene_ass(podcast, scenes, 0)
    assert 'Spoken line' not in pr.scene_ass(podcast.model_copy(update={'captions_enabled': False}), scenes, 0)


def test_issue_367_switched_off_captions_are_not_recovered_from_source(monkeypatch):
    from backend.services.studio import render
    from backend.services.studio.models import Draft
    draft = Draft(id='off', title='t', scenes=[{'id': 's', 'start': 0, 'end': 3}],
                  packaging=_packaging(cues=[], fallback=True, captions_enabled=False))
    monkeypatch.setattr(render, '_load_srt_entries', lambda _: [
        {'start_time': '00:00:00,000', 'end_time': '00:00:03,000', 'text': 'source words'}])
    warnings = []
    assert render.recover_empty_packaging('p', draft, warnings) is draft
    assert warnings == []


def _assert_valid_ass_text(text: str) -> None:
    """Assert every `{...}` override block is balanced (no nested `{`) and no raw `&H` leaks into visible text."""
    depth = 0
    for ch in text:
        if ch == '{':
            assert depth == 0, f'nested ASS override tag in: {text!r}'
            depth += 1
        elif ch == '}':
            assert depth == 1, f'unmatched closing brace in: {text!r}'
            depth -= 1
    assert depth == 0, f'unclosed ASS override tag in: {text!r}'
    visible = re.sub(r'\{[^}]*\}', '', text)
    assert '&H' not in visible, f'corrupted ASS hex colour leaked into visible text: {text!r}'


def _caption_bodies(ass_doc: str) -> list[str]:
    return [line.split(',,0,0,0,,', 1)[1] for line in _dialogues(ass_doc) if line.startswith('Dialogue: 2,')]


def test_emphasize_does_not_corrupt_ass_hex_tags_or_escapes():
    for text, phrases, expected in [
        (
            'AI 00后',
            ['AI', '00'],
            f'{{\\c{pr.ACCENT}}}AI{{\\c{pr.WHITE}}} {{\\c{pr.ACCENT}}}00{{\\c{pr.WHITE}}}后',
        ),
        (
            'AI Agent 00后',
            ['AI Agent', '00'],
            f'{{\\c{pr.ACCENT}}}AI Agent{{\\c{pr.WHITE}}} {{\\c{pr.ACCENT}}}00{{\\c{pr.WHITE}}}后',
        ),
        (
            'First line\\N(N) items',
            ['N'],
            f'First line\\N({{\\c{pr.ACCENT}}}N{{\\c{pr.WHITE}}}) items',
        ),
        (
            '{\\an2}Line one\\h(h) and\\n(n)',
            ['an2', 'h', 'n'],
            f'{{\\an2}}Li{{\\c{pr.ACCENT}}}n{{\\c{pr.WHITE}}}e one\\h({{\\c{pr.ACCENT}}}h{{\\c{pr.WHITE}}}) and\\n(n)',
        ),
    ]:
        out = pr._emphasize(text, phrases)
        _assert_valid_ass_text(out)
        assert out == expected


def test_boxed_english_highlights_do_not_corrupt_ass_tags_or_line_breaks():
    scene = Scene(id='s1', label='s1', start=0.0, end=5.0)
    pkg = _packaging(
        template='podcast_en',
        audience_language='en',
        source_language='en',
        style='boxed',
        cues=[{'start': 0.2, 'end': 4.8, 'text': 'Python and C are fast', 'original': ''}],
        speakers=[],
        tags=[],
        highlights=[{'at': 0.5, 'text': 'Python'}, {'at': 0.5, 'text': 'C'}],
    )
    bodies = _caption_bodies(pr.scene_ass(pkg, [scene], 0))
    assert len(bodies) == 1
    _assert_valid_ass_text(bodies[0])
    assert f'{{\\c{pr.ACCENT}}}Python{{\\c{pr.WHITE}}}' in bodies[0]
    assert f'{{\\c{pr.ACCENT}}}C{{\\c{pr.WHITE}}}' in bodies[0]

    wrapped_pkg = _packaging(
        template='podcast_en',
        audience_language='en',
        source_language='en',
        style='boxed',
        cues=[{'start': 0.2, 'end': 4.8, 'text': 'First line keeps wrapping cleanly (N) items', 'original': ''}],
        speakers=[],
        tags=[],
        highlights=[{'at': 0.5, 'text': 'N'}],
    )
    wrapped_bodies = _caption_bodies(pr.scene_ass(wrapped_pkg, [scene], 0))
    assert wrapped_bodies
    joined = '\n'.join(wrapped_bodies)
    for body in wrapped_bodies:
        _assert_valid_ass_text(body)
    assert '\\N' in joined
    assert f'({{\\c{pr.ACCENT}}}N{{\\c{pr.WHITE}}})' in joined


def test_non_karaoke_highlights_avoid_double_wrapping_and_handle_overlapping_phrases():
    scene = Scene(id='s1', label='s1', start=0.0, end=6.0)
    pkg = _packaging(
        template='podcast_en',
        audience_language='zh',
        source_language='zh',
        style='pop',
        cues=[
            {'start': 0.2, 'end': 2.0, 'text': '我们用 ai 写代码', 'original': ''},
            {'start': 2.2, 'end': 4.0, 'text': '我们用 AI Agent 提效', 'original': ''},
            {'start': 4.2, 'end': 5.8, 'text': 'AI Agent 改变 AI 时代', 'original': ''},
        ],
        speakers=[],
        tags=[],
        highlights=[
            {'at': 0.5, 'text': 'ai'},
            {'at': 2.5, 'text': 'AI Agent'},
            {'at': 2.5, 'text': 'AI'},
            {'at': 4.5, 'text': 'AI Agent'},
            {'at': 4.5, 'text': 'AI'},
        ],
    )
    bodies = _caption_bodies(pr.scene_ass(pkg, [scene], 0))
    assert len(bodies) == 3
    for body in bodies:
        _assert_valid_ass_text(body)
        assert f'{{\\c{pr.ACCENT}}}{{\\c{pr.ACCENT}}}' not in body

    assert f'我们用 {{\\c{pr.ACCENT}}}ai{{\\c{pr.WHITE}}} 写代码' in bodies[0]
    assert f'我们用 {{\\c{pr.ACCENT}}}AI Agent{{\\c{pr.WHITE}}} 提效' in bodies[1]
    assert f'{{\\c{pr.ACCENT}}}AI Agent{{\\c{pr.WHITE}}} 改变 {{\\c{pr.ACCENT}}}AI{{\\c{pr.WHITE}}} 时代' in bodies[2]


def test_interview_spotlight_emphasizes_tag_without_corrupting_ass():
    scene = Scene(id='s1', label='s1', start=0.0, end=3.0)
    pkg = _packaging(
        template='interview_zh',
        audience_language='zh',
        source_language='en',
        style='spotlight',
        cues=[{'start': 0.2, 'end': 2.8, 'text': '这种手把手的方式非常有效', 'original': ''}],
        speakers=[],
        tags=[{'at': 0.5, 'text': '手把手'}],
    )
    bodies = _caption_bodies(pr.scene_ass(pkg, [scene], 0))
    assert len(bodies) == 1
    _assert_valid_ass_text(bodies[0])
    assert f'{{\\c{pr.ACCENT}}}手把手{{\\c{pr.WHITE}}}' in bodies[0]


@pytest.mark.parametrize('cue_text,first_token', [
    ('İzmir izmir', 'İzmir'),
    ('Izmir izmir', 'Izmir'),
])
def test_boxed_turkish_highlight_colours_only_first_occurrence_despite_unicode_lower(cue_text, first_token):
    scene = Scene(id='s1', label='s1', start=0.0, end=4.0)
    pkg = _packaging(
        template='podcast_en',
        audience_language='tr',
        source_language='tr',
        style='boxed',
        cues=[{'start': 0.2, 'end': 3.8, 'text': cue_text, 'original': ''}],
        speakers=[],
        tags=[],
        highlights=[{'at': 0.5, 'text': 'izmir'}],
    )
    bodies = _caption_bodies(pr.scene_ass(pkg, [scene], 0))
    assert len(bodies) == 1
    _assert_valid_ass_text(bodies[0])
    assert bodies[0].count(f'{{\\c{pr.ACCENT}}}') == 1
    assert f'{{\\c{pr.ACCENT}}}{first_token}{{\\c{pr.WHITE}}} izmir' in bodies[0]


def test_non_karaoke_highlights_guard_ascii_edges_without_blocking_cjk_adjacency():
    scene = Scene(id='s1', label='s1', start=0.0, end=5.0)
    pkg = _packaging(
        template='podcast_en',
        audience_language='zh',
        source_language='zh',
        style='pop',
        cues=[
            {'start': 0.2, 'end': 2.0, 'text': 'EMAIL 和 AI', 'original': ''},
            {'start': 2.2, 'end': 4.5, 'text': '我们用AI写', 'original': ''},
        ],
        speakers=[],
        tags=[],
        highlights=[
            {'at': 0.5, 'text': 'AI'},
            {'at': 2.5, 'text': 'AI'},
        ],
    )
    bodies = _caption_bodies(pr.scene_ass(pkg, [scene], 0))
    assert len(bodies) == 2
    for body in bodies:
        _assert_valid_ass_text(body)
        assert body.count(f'{{\\c{pr.ACCENT}}}') == 1

    assert f'EMAIL 和 {{\\c{pr.ACCENT}}}AI{{\\c{pr.WHITE}}}' in bodies[0]
    assert f'我们用{{\\c{pr.ACCENT}}}AI{{\\c{pr.WHITE}}}写' in bodies[1]


def test_overlapping_phrases_at_different_start_positions_prefer_longer_phrase():
    scene = Scene(id='s1', label='s1', start=0.0, end=6.0)
    spotlight_pkg = _packaging(
        template='interview_zh',
        audience_language='zh',
        source_language='en',
        style='spotlight',
        cues=[
            {'start': 0.2, 'end': 2.8, 'text': '中国人民银行', 'original': ''},
            {'start': 3.0, 'end': 5.8, 'text': '中国人去中国人民银行', 'original': ''},
        ],
        speakers=[],
        tags=[
            {'at': 0.5, 'text': '中国人'},
            {'at': 0.5, 'text': '人民银行'},
        ],
    )
    spotlight_bodies = _caption_bodies(pr.scene_ass(spotlight_pkg, [scene], 0))
    assert len(spotlight_bodies) == 2
    for body in spotlight_bodies:
        _assert_valid_ass_text(body)
    assert f'中国{{\\c{pr.ACCENT}}}人民银行{{\\c{pr.WHITE}}}' in spotlight_bodies[0]
    assert spotlight_bodies[0].count(f'{{\\c{pr.ACCENT}}}') == 1
    assert (
        f'{{\\c{pr.ACCENT}}}中国人{{\\c{pr.WHITE}}}去中国{{\\c{pr.ACCENT}}}人民银行{{\\c{pr.WHITE}}}'
        in spotlight_bodies[1]
    )

    highlight_pkg = _packaging(
        template='podcast_en',
        audience_language='zh',
        source_language='zh',
        style='pop',
        cues=[
            {'start': 0.2, 'end': 2.8, 'text': '中国人民银行', 'original': ''},
            {'start': 3.0, 'end': 5.8, 'text': '中国人去中国人民银行', 'original': ''},
        ],
        speakers=[],
        tags=[],
        highlights=[
            {'at': 0.5, 'text': '中国人'},
            {'at': 0.5, 'text': '人民银行'},
            {'at': 3.5, 'text': '中国人'},
            {'at': 3.5, 'text': '人民银行'},
        ],
    )
    highlight_bodies = _caption_bodies(pr.scene_ass(highlight_pkg, [scene], 0))
    assert len(highlight_bodies) == 2
    for body in highlight_bodies:
        _assert_valid_ass_text(body)
    assert f'中国{{\\c{pr.ACCENT}}}人民银行{{\\c{pr.WHITE}}}' in highlight_bodies[0]
    assert highlight_bodies[0].count(f'{{\\c{pr.ACCENT}}}') == 1
    assert (
        f'{{\\c{pr.ACCENT}}}中国人{{\\c{pr.WHITE}}}去中国{{\\c{pr.ACCENT}}}人民银行{{\\c{pr.WHITE}}}'
        in highlight_bodies[1]
    )


def test_rejected_overlapping_match_resumes_at_next_char_for_repeated_tokens():
    scene = Scene(id='s1', label='s1', start=0.0, end=4.0)
    spotlight_pkg = _packaging(
        template='interview_zh',
        audience_language='zh',
        source_language='en',
        style='spotlight',
        cues=[{'start': 0.2, 'end': 3.8, 'text': '哈哈哈哈哈', 'original': ''}],
        speakers=[],
        tags=[
            {'at': 0.5, 'text': '哈哈哈'},
            {'at': 0.5, 'text': '哈哈'},
        ],
    )
    spotlight_bodies = _caption_bodies(pr.scene_ass(spotlight_pkg, [scene], 0))
    assert len(spotlight_bodies) == 1
    _assert_valid_ass_text(spotlight_bodies[0])
    assert (
        f'{{\\c{pr.ACCENT}}}哈哈哈{{\\c{pr.WHITE}}}{{\\c{pr.ACCENT}}}哈哈{{\\c{pr.WHITE}}}'
        in spotlight_bodies[0]
    )

    highlight_pkg = _packaging(
        template='podcast_en',
        audience_language='zh',
        source_language='zh',
        style='pop',
        cues=[{'start': 0.2, 'end': 3.8, 'text': '哈哈哈哈哈', 'original': ''}],
        speakers=[],
        tags=[],
        highlights=[
            {'at': 0.5, 'text': '哈哈哈'},
            {'at': 0.5, 'text': '哈哈'},
        ],
    )
    highlight_bodies = _caption_bodies(pr.scene_ass(highlight_pkg, [scene], 0))
    assert len(highlight_bodies) == 1
    _assert_valid_ass_text(highlight_bodies[0])
    assert (
        f'{{\\c{pr.ACCENT}}}哈哈哈{{\\c{pr.WHITE}}}{{\\c{pr.ACCENT}}}哈哈{{\\c{pr.WHITE}}}'
        in highlight_bodies[0]
    )
