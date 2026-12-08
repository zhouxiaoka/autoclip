"""Publish kit: per-platform post copy within platform rules, designed covers, the bundle (no model calls)."""
import io
import zipfile
import pytest

from PIL import Image

from backend.services.studio import cover_design, post_copy, publish_kit

LINES = ['Nvidia sends a GDS2 file to TSMC.', 'The moat is the supply chain and the trust of partners.']


def test_one_call_writes_copy_for_every_platform_within_its_rules():
    sent = []
    long_title = '英伟达真正的护城河不是芯片而是整条供应链的信任与规模引力'

    def call(prompt, data):
        sent.append(data)
        return {'posts': {
            'xiaohongshu': {'title': long_title, 'description': '要点一。要点二。', 'tags': ['#英伟达', '黄仁勋', '英伟达', 'AI 芯片', '供应链', '台积电', 'GPU', '护城河', '多余']},
            'tiktok': {'title': 'Nvidia&#39;s real moat', 'description': '**Supply chain** trust.', 'tags': ['Nvidia', 'AI']},
        }}

    posts = post_copy.build_posts('Nvidia 的护城河', LINES, ['xiaohongshu', 'tiktok', 'douyin'], source='Dwarkesh Patel', call=call)
    assert len(sent) == 1 and sent[0]['rules']['xiaohongshu']['title_max'] == 20
    xhs = posts['xiaohongshu']
    assert len(xhs['title']) <= 20 and xhs['tags'][:2] == ['英伟达', '黄仁勋'] and len(xhs['tags']) == 8  # deduped, capped, no '#'
    assert posts['tiktok'] == {'title': "Nvidia's real moat", 'description': 'Supply chain trust.', 'tags': ['Nvidia', 'AI']}
    assert posts['douyin'] == {'title': 'Nvidia 的护城河', 'description': '', 'tags': []}  # missing: falls back to the clip title


def test_copy_falls_back_to_the_clip_title_when_the_model_fails():
    def broken(*_):
        raise RuntimeError('provider down')
    assert post_copy.build_posts('一个标题', LINES, ['bilibili'], call=broken) == {'bilibili': {'title': '一个标题', 'description': '', 'tags': []}}


def _frame(width=1920, height=1080):
    out = io.BytesIO()
    Image.new('RGB', (width, height), (120, 90, 60)).save(out, format='JPEG')
    return out.getvalue()


def test_covers_match_each_platform_slot_and_keep_the_title_band_clear():
    for strategy, size in (('douyin', (1080, 1920)), ('xiaohongshu', (1080, 1440)), ('bilibili', (1146, 717))):
        data = cover_design.design(_frame(), width=size[0], height=size[1], title_lines=['电子变 Token', '无法被完全商品化'],
                                   palette='coral', speaker=('Jensen Huang', '英伟达 CEO'), crop_centre=.4)
        image = Image.open(io.BytesIO(data))
        assert image.size == size == cover_design.size_for(strategy)
    portrait = Image.open(io.BytesIO(cover_design.design(_frame(), width=1080, height=1920, title_lines=['A', 'B'], palette='mint')))
    assert portrait.getpixel((10, 10)) == portrait.getpixel((1070, 10))  # flat palette band above the photo


def test_the_cover_names_the_guest_and_follows_the_track_to_the_speaker():
    packaging = {'speakers': [{'name': 'Dwarkesh Patel', 'role': '访谈主持人'}, {'name': 'Jensen Huang', 'role': '英伟达CEO'}]}
    assert cover_design.cover_speaker(packaging) == ('Jensen Huang', '英伟达CEO')
    assert cover_design.cover_speaker({'speakers': [{'name': 'Host', 'role': 'podcast host'}]}) is None
    # A 4:3 window at the left edge (position 0) of a 1920×1080 frame is centred at 720 px.
    assert abs(cover_design.speaker_centre(0.0, 'window', 1920, 1080) - 720 / 1920) < 1e-6
    assert cover_design.speaker_centre(None, 'crop', 1920, 1080) is None


def test_the_kit_bundles_video_cover_and_copy(tmp_path):
    video, cover = tmp_path / 'v.mp4', tmp_path / 'c.jpg'
    video.write_bytes(b'mp4')
    cover.write_bytes(_frame(10, 10))
    data, name = publish_kit.kit_zip(video, cover, {'title': 'AI/还不能当实习生', 'description': '一句话', 'tags': ['AI', 'Karpathy']}, '抖音 9:16')
    names = zipfile.ZipFile(io.BytesIO(data)).namelist()
    assert name == 'AI 还不能当实习生.zip' and names == ['AI 还不能当实习生.mp4', 'AI 还不能当实习生 封面.jpg', 'AI 还不能当实习生 发布文案.txt']
    text = zipfile.ZipFile(io.BytesIO(data)).read(names[2]).decode()
    assert '#AI #Karpathy' in text and '抖音' in text


def test_reference_prompt_requests_a_finished_cover():
    title = '最好的12个月？'
    prompt = publish_kit.reference_prompt('douyin', [title])
    assert prompt.count(title) == 1
    assert '1080×1920' in prompt and '排好字' in prompt


def test_disk_kit_contains_the_whole_video_without_an_in_memory_archive(tmp_path, monkeypatch):
    video = tmp_path / 'long.mp4'
    video.write_bytes(b'video-data' * 100_000)
    with monkeypatch.context() as patch:
        patch.setattr(publish_kit.io, 'BytesIO', lambda: pytest.fail('HTTP kit must be built on disk'))
        path, name = publish_kit.kit_file(video, None, {'title': 'Long interview'}, 'YouTube', english=True)
    try:
        with zipfile.ZipFile(path) as archive:
            assert archive.read('Long interview.mp4') == video.read_bytes()
        assert name == 'Long interview.zip'
    finally:
        path.unlink()


def test_failed_disk_kit_removes_its_temporary_file(tmp_path, monkeypatch):
    monkeypatch.setattr(publish_kit.tempfile, 'tempdir', str(tmp_path))
    with pytest.raises(FileNotFoundError):
        publish_kit.kit_file(tmp_path / 'missing.mp4', None, {}, 'YouTube')
    assert list(tmp_path.iterdir()) == []


def test_kit_file_stages_in_explicit_directory_and_export_handles_exdev_fallback(tmp_path, monkeypatch):
    import errno
    import os

    video = tmp_path / 'clip.mp4'
    video.write_bytes(b'video-bytes')
    dest_dir = tmp_path / 'bind-mount' / 'publish-kits'
    other_fs_tmp = tmp_path / 'overlay-tmp'
    other_fs_tmp.mkdir()
    monkeypatch.setattr(publish_kit.tempfile, 'tempdir', str(other_fs_tmp))

    staged, _ = publish_kit.kit_file(video, None, {'title': 'Same FS'}, 'YouTube', english=True, directory=dest_dir)
    try:
        assert staged.parent == dest_dir
        assert list(other_fs_tmp.iterdir()) == []
    finally:
        staged.unlink(missing_ok=True)

    # Defense-in-depth: even if a source temp zip sits on another mount and os.replace raises EXDEV,
    # export_kit_file falls back to a same-directory atomic replace and removes the temp file.
    foreign_zip = other_fs_tmp / 'foreign-kit.zip'
    with zipfile.ZipFile(foreign_zip, 'w') as archive:
        archive.writestr('Fallback.mp4', b'video-bytes')
    monkeypatch.setattr(publish_kit, 'kit_file', lambda *a, **kw: (foreign_zip, 'Fallback.zip'))

    real_replace = os.replace

    def cross_fs_replace(src, dst):
        if os.path.dirname(os.path.abspath(src)) != os.path.dirname(os.path.abspath(dst)):
            raise OSError(errno.EXDEV, 'Invalid cross-device link', str(src), None, str(dst))
        return real_replace(src, dst)

    monkeypatch.setattr(os, 'replace', cross_fs_replace)

    final_kit = dest_dir / 'fallback.zip'
    out_path, name = publish_kit.export_kit_file(final_kit, video, None, {'title': 'Fallback'}, 'YouTube', english=True)
    assert out_path == final_kit and name == 'Fallback.zip'
    assert final_kit.is_file()
    with zipfile.ZipFile(final_kit) as archive:
        assert archive.read('Fallback.mp4') == b'video-bytes'
    assert not foreign_zip.exists()
    assert [p.name for p in dest_dir.iterdir()] == ['fallback.zip']


@pytest.mark.parametrize('description', [
    '坦诚分享，出自【】。你怎么看？',
    '浏览器与 Sora 分散了聚焦——出自《Hard Fork》播客。',
    '团队新领导正在加入。出自节目：《》',
    'A frank discussion from the Hard Fork podcast.',
])
def test_unknown_source_cannot_ship_invented_or_empty_attribution(description):
    calls=[]
    def call(prompt, data):
        calls.append(data)
        return {'posts': {'douyin': {'title':'重新聚焦核心能力','description':description,'tags':['AI战略']}}}
    result=post_copy.build_posts('重新聚焦', ['We over-diversified on the product side.'], ['douyin'], source=' ', call=call)
    assert result['douyin']['description']=='', 'missing provenance must not become an invented programme or placeholder'
    assert result['douyin']['title']=='重新聚焦核心能力'
    assert calls[0]['source']==''


def test_unknown_source_keeps_description_without_attribution():
    def call(*_):
        return {'posts': {'douyin': {'title':'重新聚焦核心能力','description':'重新聚焦核心能力，避免目标过多。','tags':['AI战略']}}}
    assert post_copy.build_posts('重新聚焦', LINES, ['douyin'], call=call)['douyin']['description']=='重新聚焦核心能力，避免目标过多。'


@pytest.mark.parametrize(('lines', 'tags', 'expected'), [
    (['We built a browser and Sora.'], ['Meta', '扎克伯格', 'Sora'], ['Sora']),
    (['Metaphors matter. Greg and Fiji helped.'], ['Meta', 'Greg', 'Fiji'], ['Greg', 'Fiji']),
    (['Sora helps. 公司管理需要聚焦。'], ['a', 'b', 'c', 'd', 'e', 'Sora', '公司管理'], ['Sora', '公司管理']),
])
def test_unknown_source_tags_use_literal_subtitle_evidence(lines, tags, expected):
    def call(*_):
        return {'posts': {'douyin': {'title': '聚焦核心能力', 'description': '', 'tags': tags}}}
    result = post_copy.build_posts('参考标题里的 Meta 不是事实依据', lines, ['douyin'], call=call)
    assert result['douyin']['tags'] == expected


def test_question_then_answer_bounds_and_short_cover_quote():
    rows = [{'text': 'What changed? We had to start over.', 'start': 2, 'end': 12}]
    assert 5 < cover_design._answer_start(rows, 2, 12) < 7
    assert cover_design._answer_start([dict(rows[0], text='A statement.')], 2, 12) is None
    long = '‘My mistake’—the speaker reflects on last year, then declares: ‘We will try to make a fresh start’'
    assert ' '.join(cover_design.headline_lines(long)) == 'My mistake'


def test_model_art_is_delivered_without_recomposing_or_overprinting():
    from backend.services.cover import delivery_jpeg, title_matches
    jpeg = _frame(403, 721)
    assert delivery_jpeg(jpeg) == jpeg
    assert not cover_design.keeps_scene(jpeg, Image.new('RGB', (360, 640), 'white'))
    assert not title_matches('最好的12个月？ 最好的12个月？', ['最好的12个月？'])
