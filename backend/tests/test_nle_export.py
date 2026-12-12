"""Unit and HTTP boundary tests for native NLE project export."""
from __future__ import annotations

import io
import json
import xml.etree.ElementTree as ET
import zipfile
from fractions import Fraction
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.api.v1 import studio as studio_api
from backend.core.database import get_db
from backend.core.failure_codes import UserFacingError
from backend.services.studio import nle_export
from backend.services.studio.models import Draft, Packaging, PackagingCue, Scene


def _sample_draft(**overrides) -> Draft:
    base = dict(
        id='draft-nle-1',
        revision=3,
        title='访谈高光 01 / Demo',
        aspect='portrait',
        layout='crop',
        crop_x=0.75,
        original_audio=True,
        subtitles=True,
        scenes=[
            Scene(id='sc1', label='开场钩子', start=0.0, end=5.0, crop_x=0.75),
            Scene(id='sc2', label='核心观点', start=10.0, end=18.0, crop_x=0.25),
        ],
        packaging=Packaging(
            template='interview_zh',
            audience_language='zh',
            title_lines=['为什么小团队', '反而跑得更快'],
            captions_enabled=True,
            cues=[
                PackagingCue(start=1.0, end=3.5, text='第一句已校对字幕'),
                PackagingCue(start=6.0, end=9.0, text='这段已被剪掉不该出现'),
                PackagingCue(start=11.0, end=14.5, text='第二段核心结论'),
            ],
        ),
    )
    base.update(overrides)
    return Draft(**base)


@pytest.mark.parametrize(
    ('fps', 'timebase', 'ntsc', 'frame_num', 'frame_den'),
    [
        (23.976, 24, True, 1001, 24000),
        (24.0, 24, False, 100, 2400),
        (25.0, 25, False, 100, 2500),
        (29.97, 30, True, 1001, 30000),
        (30.0, 30, False, 100, 3000),
        (50.0, 50, False, 100, 5000),
        (59.94, 60, True, 1001, 60000),
        (60.0, 60, False, 100, 6000),
        (None, 30, False, 100, 3000),
    ],
)
def test_resolve_frame_rate(fps, timebase, ntsc, frame_num, frame_den):
    spec = nle_export.resolve_frame_rate(fps)
    assert spec.timebase == timebase
    assert spec.ntsc is ntsc
    assert spec.frame_num == frame_num
    assert spec.frame_den == frame_den


def test_build_nle_ir_retimes_subtitles_and_respects_rotation(tmp_path):
    source = tmp_path / 'raw interview 01.mp4'
    source.write_bytes(b'fake')
    draft = _sample_draft()

    ir = nle_export.build_nle_ir(
        'proj-1',
        draft,
        source,
        probe_info={'width': 1080, 'height': 1920, 'rotation': 90, 'fps': 29.97, 'duration': 60.0},
        fallback_cues=[(0.5, 2.0, 'should be ignored when packaging cues exist')],
    )

    # Rotation 90 swaps 1080x1920 -> 1920x1080 landscape source on 1080x1920 portrait canvas.
    assert (ir.source_width, ir.source_height) == (1920, 1080)
    assert (ir.canvas_width, ir.canvas_height) == (1080, 1920)
    assert ir.fps_spec.ntsc is True and ir.fps_spec.timebase == 30
    assert len(ir.scenes) == 2
    assert ir.scenes[0].clip_start == pytest.approx(0.0)
    assert ir.scenes[0].clip_end == pytest.approx(5.0)
    assert ir.scenes[1].clip_start == pytest.approx(5.0)
    assert ir.scenes[1].clip_end == pytest.approx(13.0)
    assert ir.total_duration == pytest.approx(13.0)

    # Only cues overlapping active scenes survive, re-timed to contiguous clip clock.
    assert [c.text for c in ir.cues] == ['第一句已校对字幕', '第二段核心结论']
    assert ir.cues[0].clip_start == pytest.approx(1.0)
    assert ir.cues[0].clip_end == pytest.approx(3.5)
    assert ir.cues[1].clip_start == pytest.approx(6.0)
    assert ir.cues[1].clip_end == pytest.approx(9.5)


@pytest.mark.parametrize('packaged', [False, True])
def test_nle_cues_follow_reordered_and_repeated_scenes(tmp_path, packaged):
    # The cold open returns in the body. Simultaneous lines retain their input order.
    cues = [(1, 2, 'Context'), (10.25, 11.5, 'Speaker'), (10.25, 10.75, 'Aside')]
    draft = _sample_draft(
        scenes=[
            Scene(id='hook', role='hook', start=10, end=12),
            Scene(id='context', start=0, end=3),
            Scene(id='answer', start=10, end=12),
        ],
        packaging=Packaging(
            template='interview_zh',
            audience_language='zh',
            cues=[PackagingCue(start=s, end=e, text=t) for s, e, t in cues],
        ) if packaged else None,
    )
    ir = nle_export.build_nle_ir('p', draft, tmp_path / 'clip.mp4', fallback_cues=[] if packaged else cues)
    assert [(c.index, c.clip_start, c.clip_end, c.text) for c in ir.cues] == [
        (1, 0.25, 1.5, 'Speaker'),
        (2, 0.25, 0.75, 'Aside'),
        (3, 3, 4, 'Context'),
        (4, 5.25, 6.5, 'Speaker'),
        (5, 5.25, 5.75, 'Aside'),
    ]
    _, payload = nle_export.package_nle_archive(ir, 'fcpxml')
    with zipfile.ZipFile(io.BytesIO(payload)) as archive:
        srt = archive.read('subtitles.srt').decode()
    assert srt.startswith('1\n00:00:00,250 --> 00:00:01,500\nSpeaker\n')
    assert srt.endswith('5\n00:00:05,250 --> 00:00:05,750\nAside\n')


def test_build_nle_ir_suppresses_cues_when_subtitles_disabled(tmp_path):
    source = tmp_path / 'video.mp4'
    source.write_bytes(b'fake')
    draft = _sample_draft(
        packaging=Packaging(
            template='interview_zh',
            audience_language='zh',
            captions_enabled=False,
            cues=[PackagingCue(start=1.0, end=2.0, text='muted caption')],
        )
    )
    ir = nle_export.build_nle_ir('proj-1', draft, source, {'width': 1920, 'height': 1080, 'fps': 30.0, 'duration': 20.0})
    assert ir.subtitles_enabled is False
    assert ir.cues == ()
    assert nle_export.render_clip_srt(ir) == ''


@pytest.mark.parametrize(('burned_captions', 'translated'), [(None, False), (False, False), (True, False), (True, True)])
def test_nle_export_avoids_duplicate_source_captions(tmp_path, burned_captions, translated):
    packaging = None if burned_captions is None else Packaging(
        template='interview_zh', audience_language='zh', burned_captions=burned_captions,
        cues=[PackagingCue(start=1, end=2, text='translated caption')] if translated else [],
    )
    ir = nle_export.build_nle_ir(
        'proj-1', _sample_draft(packaging=packaging), tmp_path / 'source.mp4',
        {'width': 1920, 'height': 1080, 'fps': 30, 'duration': 30},
        fallback_cues=[(1, 2, 'source caption')],
    )
    expected = ['translated caption'] if translated else ([] if burned_captions else ['source caption'])
    assert [cue.text for cue in ir.cues] == expected
    _, payload = nle_export.package_nle_archive(ir, 'edl')
    with zipfile.ZipFile(io.BytesIO(payload)) as archive:
        assert ('subtitles.srt' in archive.namelist()) is bool(expected)


def test_render_premiere_xml_valid_and_encodes_motion_and_audio(tmp_path):
    source = tmp_path / '素材 空间.mp4'
    source.write_bytes(b'fake')
    ir = nle_export.build_nle_ir('proj-1', _sample_draft(), source, {'width': 1920, 'height': 1080, 'fps': 30.0, 'duration': 30.0})
    xml_text = nle_export.render_premiere_xml(ir)
    root = ET.fromstring(xml_text)

    assert root.tag == 'xmeml'
    assert root.attrib['version'] == '4'
    seq = root.find('sequence')
    assert seq is not None
    assert seq.findtext('rate/timebase') == '30'
    assert seq.findtext('rate/ntsc') == 'FALSE'
    assert seq.findtext('media/video/format/samplecharacteristics/width') == '1080'
    assert seq.findtext('media/video/format/samplecharacteristics/height') == '1920'

    v_clips = seq.findall('media/video/track/clipitem')
    assert len(v_clips) == 2
    assert v_clips[0].findtext('start') == '0'
    assert v_clips[0].findtext('end') == '150'
    assert v_clips[1].findtext('start') == '150'
    assert v_clips[1].findtext('end') == '390'
    assert v_clips[1].findtext('in') == '300'
    assert v_clips[1].findtext('out') == '540'

    pathurl = v_clips[0].findtext('file/pathurl') or ''
    assert pathurl.startswith('file://localhost/')
    assert '%20' in pathurl

    # Portrait crop on landscape source emits Basic Motion filter.
    assert v_clips[0].find('filter/effect/effectid') is not None
    assert v_clips[0].findtext('filter/effect/effectid') == 'basic'

    # Audio track & clipitems are enabled when original_audio=True, non-destructively disabled when False.
    assert seq.findtext('media/audio/track/enabled') == 'TRUE'
    assert len(seq.findall('media/audio/track/clipitem')) == 2
    muted_ir = nle_export.build_nle_ir(
        'proj-1', _sample_draft(original_audio=False), source, {'width': 1920, 'height': 1080, 'fps': 30.0, 'duration': 30.0}
    )
    muted_root = ET.fromstring(nle_export.render_premiere_xml(muted_ir))
    assert muted_root.findtext('sequence/media/audio/track/enabled') == 'FALSE'
    assert all(c.findtext('enabled') == 'FALSE' for c in muted_root.findall('sequence/media/audio/track/clipitem'))


def test_render_fcpxml_and_edl(tmp_path):
    source = tmp_path / 'clip.mp4'
    source.write_bytes(b'fake')
    ir = nle_export.build_nle_ir('proj-1', _sample_draft(), source, {'width': 1920, 'height': 1080, 'fps': 25.0, 'duration': 30.0})

    fcpxml = nle_export.render_fcpxml(ir)
    root = ET.fromstring(fcpxml)
    assert root.tag == 'fcpxml'
    assert root.attrib['version'] == '1.10'
    clips = root.findall('.//spine/asset-clip')
    assert len(clips) == 2
    titles = root.findall('.//spine/asset-clip/title')
    assert len(titles) == 2

    edl = nle_export.render_edl(ir)
    assert 'FCM: NON-DROP FRAME' in edl
    assert '001  AX       AA/V  C        00:00:00:00 00:00:05:00 00:00:00:00 00:00:05:00' in edl
    assert '002  AX       AA/V  C        00:00:10:00 00:00:18:00 00:00:05:00 00:00:13:00' in edl


@pytest.mark.parametrize('fps', [24000 / 1001, 30000 / 1001, 60000 / 1001])
def test_edl_archive_fractional_rate_cut_points(tmp_path, fps):
    draft = _sample_draft(scenes=[
        Scene(id='first', start=0, end=1001),
        Scene(id='second', start=2002, end=2003.001),
    ])
    ir = nle_export.build_nle_ir('proj-1', draft, tmp_path / 'source.mp4',
                               {'width': 1920, 'height': 1080, 'fps': fps, 'duration': 2100})
    _, payload = nle_export.package_nle_archive(ir, 'edl')
    with zipfile.ZipFile(io.BytesIO(payload)) as archive:
        edl = archive.read('timeline.edl').decode('utf-8')
    assert 'FCM: NON-DROP FRAME' in edl
    cuts = [line.split()[-4:] for line in edl.splitlines() if line.startswith(('001 ', '002 '))]
    assert cuts == [
        ['00:00:00:00', '00:16:40:00', '00:00:00:00', '00:16:40:00'],
        ['00:33:20:00', '00:33:21:00', '00:16:40:00', '00:16:41:00'],
    ]


def test_edl_non_frame_aligned_fractional_rate_preserves_equal_source_and_record_spans(tmp_path):
    ir = nle_export.build_nle_ir(
        'proj-1',
        _sample_draft(scenes=[Scene(id='s1', start=0, end=5), Scene(id='s2', start=10, end=18)]),
        tmp_path / 'source.mp4',
        {'width': 1920, 'height': 1080, 'fps': 30000 / 1001, 'duration': 30},
    )
    edl = nle_export.render_edl(ir)
    cuts = [line.split()[-4:] for line in edl.splitlines() if line.startswith(('001 ', '002 '))]
    tb = ir.fps_spec.timebase

    def tc_to_frames(tc: str) -> int:
        hh, mm, ss, ff = (int(part) for part in tc.split(':'))
        return ((hh * 3600) + (mm * 60) + ss) * tb + ff

    assert len(cuts) == 2
    for s_in, s_out, r_in, r_out in cuts:
        assert tc_to_frames(s_out) - tc_to_frames(s_in) == tc_to_frames(r_out) - tc_to_frames(r_in)
    assert cuts == [
        ['00:00:00:00', '00:00:05:00', '00:00:00:00', '00:00:05:00'],
        ['00:00:10:00', '00:00:17:29', '00:00:05:00', '00:00:12:29'],
    ]


@pytest.mark.parametrize(('captions', 'original_audio', 'expected_tags'), [
    (False, True, ['adjust-transform', 'marker']),
    (False, False, ['adjust-transform', 'adjust-volume', 'marker']),
    (True, True, ['adjust-transform', 'title', 'marker']),
    (True, False, ['adjust-transform', 'adjust-volume', 'title', 'marker']),
])
def test_fcpxml_asset_clip_child_order(tmp_path, captions, original_audio, expected_tags):
    draft = _sample_draft(original_audio=original_audio)
    draft.packaging.captions_enabled = captions
    ir = nle_export.build_nle_ir('proj-1', draft, tmp_path / 'clip.mp4')
    clips = ET.fromstring(nle_export.render_fcpxml(ir)).findall('.//spine/asset-clip')

    for clip, scene in zip(clips, draft.scenes, strict=True):
        assert [child.tag for child in clip] == expected_tags
        assert clip.find('marker').get('value') == scene.label
    if captions:
        title = clips[1].find('title')
        assert title.findtext('text/text-style') == '第二段核心结论'
        assert Fraction(title.get('offset').removesuffix('s')) == 11


@pytest.mark.parametrize(('target_app', 'app_id', 'app_source'), [('jianying', 3704, 'lv'), ('capcut', 359289, 'cc')])
def test_render_jianying_draft_schema_and_microseconds(tmp_path, target_app, app_id, app_source):
    source = tmp_path / 'podcast.mp4'
    source.write_bytes(b'fake')
    ir = nle_export.build_nle_ir('proj-1', _sample_draft(), source, {'width': 1920, 'height': 1080, 'fps': 30.0, 'duration': 30.0})

    files = nle_export.render_jianying_draft(ir, target_app=target_app)
    content = json.loads(files['draft_content.json'])
    meta = json.loads(files['draft_meta_info.json'])

    assert content['platform']['app_id'] == app_id
    assert content['platform']['app_source'] == app_source
    assert content['duration'] == 13_000_000
    assert content['canvas_config'] == {'width': 1080, 'height': 1920, 'ratio': '9:16'}
    assert len(content['tracks']) == 3  # video + subtitles + title_lines
    v_segs = content['tracks'][0]['segments']
    assert len(v_segs) == 2
    assert v_segs[0]['source_timerange'] == {'start': 0, 'duration': 5_000_000}
    assert v_segs[1]['target_timerange'] == {'start': 5_000_000, 'duration': 8_000_000}
    # crop_x=0.75 shifts left (negative x), crop_x=0.25 shifts right (positive x)
    assert v_segs[0]['clip']['transform']['x'] < 0
    assert v_segs[1]['clip']['transform']['x'] > 0
    assert meta['draft_id'] == content['id']
    assert meta['tm_duration'] == 13_000_000


@pytest.mark.parametrize('fmt', ['premiere_xml', 'fcpxml', 'edl', 'jianying', 'capcut'])
def test_package_nle_archive_all_formats(tmp_path, fmt):
    source = tmp_path / 'demo.mp4'
    source.write_bytes(b'fake')
    ir = nle_export.build_nle_ir('proj-1', _sample_draft(), source, {'width': 1920, 'height': 1080, 'fps': 30.0, 'duration': 30.0})

    filename, payload = nle_export.package_nle_archive(ir, fmt)
    assert filename.endswith('.zip')
    with zipfile.ZipFile(io.BytesIO(payload), 'r') as zf:
        names = zf.namelist()
        assert any(n.endswith('IMPORT_GUIDE.txt') for n in names)
        assert any(n.endswith('subtitles.srt') for n in names)
        if fmt == 'premiere_xml':
            assert 'timeline.xml' in names
        elif fmt == 'fcpxml':
            assert 'timeline.fcpxml' in names
        elif fmt == 'edl':
            assert 'timeline.edl' in names
        else:
            assert any(n.endswith('/draft_content.json') for n in names)
            assert any(n.endswith('/draft_meta_info.json') for n in names)
            assert any(n.endswith('/timeline.xml') for n in names)


def test_write_local_jianying_draft_creates_fresh_subdir_without_touching_siblings(tmp_path):
    root = tmp_path / 'com.lveditor.draft'
    root.mkdir()
    existing = root / 'UserExistingDraft'
    existing.mkdir()
    sentinel = existing / 'draft_content.json'
    sentinel.write_text('{"keep": true}', encoding='utf-8')

    source = tmp_path / 'demo.mp4'
    source.write_bytes(b'fake')
    ir = nle_export.build_nle_ir('proj-1', _sample_draft(), source, {'width': 1920, 'height': 1080, 'fps': 30.0, 'duration': 30.0})

    dest = nle_export.write_local_jianying_draft(ir, 'jianying', allowed_root=root)
    assert dest.parent == root.resolve()
    assert dest != existing
    assert (dest / 'draft_content.json').is_file()
    assert (dest / 'draft_meta_info.json').is_file()
    assert (dest / 'subtitles.srt').is_file()
    assert sentinel.read_text(encoding='utf-8') == '{"keep": true}'


def test_validate_artifact_id_rejects_traversal():
    assert nle_export.validate_artifact_id('nle-0123456789abcdef') == 'nle-0123456789abcdef'
    for bad in ('', '../evil', 'a/b', 'short', 'nle-bad.zip', '..\\evil'):
        with pytest.raises(UserFacingError):
            nle_export.validate_artifact_id(bad)


def _build_test_client(monkeypatch, tmp_path: Path, *, desktop: bool = False, jianying_root: Path | None = None):
    proj_dir = tmp_path / 'proj-1'
    proj_dir.mkdir(parents=True, exist_ok=True)
    source = proj_dir / 'raw.mp4'
    source.write_bytes(b'fake-mp4')
    draft_dict = _sample_draft().model_dump()

    monkeypatch.setattr(studio_api, 'project_or_404', lambda pid, db: object())
    monkeypatch.setattr(studio_api.store, 'directory', lambda pid: proj_dir)
    monkeypatch.setattr(studio_api.store, 'read', lambda pid: {'drafts': [draft_dict], 'jobs': []})
    monkeypatch.setattr(studio_api, 'validate_draft', lambda pid, draft: None)
    monkeypatch.setattr(studio_api.jobs, 'source', lambda pid: source)
    monkeypatch.setattr('backend.services.publish_export._probe', lambda p: {'width': 1920, 'height': 1080, 'fps': 30.0, 'duration': 30.0})
    monkeypatch.setattr('backend.services.publish_export._load_srt_entries', lambda pid: [])
    monkeypatch.setattr('backend.core.path_utils.is_desktop_mode', lambda: desktop)
    if jianying_root is not None:
        monkeypatch.setattr(
            nle_export,
            'detect_local_nle_draft_dirs',
            lambda: {
                'jianying': {'detected': True, 'path': str(jianying_root)},
                'capcut': {'detected': False, 'path': ''},
            },
        )

    app = FastAPI()
    app.include_router(studio_api.router, prefix='/api/v1/studio')
    app.dependency_overrides[get_db] = lambda: None
    return TestClient(app), proj_dir


def test_http_nle_export_zip_roundtrip_and_guards(monkeypatch, tmp_path):
    client, _ = _build_test_client(monkeypatch, tmp_path, desktop=False)

    dest_res = client.get('/api/v1/studio/nle/destinations')
    assert dest_res.status_code == 200
    assert dest_res.json()['desktop'] is False
    assert dest_res.json()['jianying']['detected'] is False

    # Revision conflict returns 409
    conflict = client.post(
        '/api/v1/studio/proj-1/drafts/draft-nle-1/export-nle',
        json={'format': 'premiere_xml', 'delivery': 'zip', 'revision': 999},
    )
    assert conflict.status_code == 409

    # Local draft delivery rejected outside desktop mode
    not_desktop = client.post(
        '/api/v1/studio/proj-1/drafts/draft-nle-1/export-nle',
        json={'format': 'jianying', 'delivery': 'local_draft', 'revision': 3},
    )
    assert not_desktop.status_code == 400

    # ZIP export + download round-trip
    exp = client.post(
        '/api/v1/studio/proj-1/drafts/draft-nle-1/export-nle',
        json={'format': 'premiere_xml', 'delivery': 'zip', 'revision': 3},
    )
    assert exp.status_code == 200
    data = exp.json()
    assert data['delivery'] == 'zip'
    assert data['scene_count'] == 2
    assert data['cue_count'] == 2
    assert data['artifact_id'].startswith('nle-')

    dl = client.get(f"/api/v1/studio/proj-1/nle/{data['artifact_id']}")
    assert dl.status_code == 200
    assert dl.headers['content-type'] == 'application/zip'
    assert "filename*=UTF-8''" in dl.headers['content-disposition']
    with zipfile.ZipFile(io.BytesIO(dl.content), 'r') as zf:
        assert 'timeline.xml' in zf.namelist()
        assert 'subtitles.srt' in zf.namelist()

    # Invalid artifact id rejected
    bad = client.get('/api/v1/studio/proj-1/nle/bad.zip')
    assert bad.status_code == 422


def test_http_nle_export_local_draft_on_desktop(monkeypatch, tmp_path):
    jy_root = tmp_path / 'jy_drafts'
    jy_root.mkdir()
    client, _ = _build_test_client(monkeypatch, tmp_path, desktop=True, jianying_root=jy_root)

    dest_res = client.get('/api/v1/studio/nle/destinations')
    assert dest_res.status_code == 200
    assert dest_res.json()['desktop'] is True
    assert dest_res.json()['jianying']['detected'] is True

    # Non-jianying/capcut format rejected for local_draft
    bad_fmt = client.post(
        '/api/v1/studio/proj-1/drafts/draft-nle-1/export-nle',
        json={'format': 'premiere_xml', 'delivery': 'local_draft', 'revision': 3},
    )
    assert bad_fmt.status_code == 422

    ok = client.post(
        '/api/v1/studio/proj-1/drafts/draft-nle-1/export-nle',
        json={'format': 'jianying', 'delivery': 'local_draft', 'revision': 3},
    )
    assert ok.status_code == 200
    body = ok.json()
    assert body['delivery'] == 'local_draft'
    written = Path(body['written_path'])
    assert written.parent == jy_root.resolve()
    assert (written / 'draft_content.json').is_file()


def test_http_nle_export_feature_flag_kill_switch(monkeypatch, tmp_path):
    client, _ = _build_test_client(monkeypatch, tmp_path, desktop=False)
    monkeypatch.setenv('AUTOCLIP_FLAGS', 'studio_nle_export_v1=off')

    dest_res = client.get('/api/v1/studio/nle/destinations')
    assert dest_res.status_code == 503
    assert dest_res.json()['detail']['code'] == 'disabled'

    exp_res = client.post(
        '/api/v1/studio/proj-1/drafts/draft-nle-1/export-nle',
        json={'format': 'premiere_xml', 'delivery': 'zip', 'revision': 3},
    )
    assert exp_res.status_code == 503
    assert exp_res.json()['detail']['code'] == 'disabled'

    dl_res = client.get('/api/v1/studio/proj-1/nle/nle-deadbeef')
    assert dl_res.status_code == 503
    assert dl_res.json()['detail']['code'] == 'disabled'
