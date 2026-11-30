"""发布导出：SRT 切片、预设、ffmpeg 真导出一条（有 ffmpeg 才跑）"""
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))


@pytest.fixture
def data_dir(tmp_path, monkeypatch):
    d = tmp_path / "data"
    monkeypatch.setenv("AUTOCLIP_DATA_DIR", str(d))
    monkeypatch.setenv("AUTOCLIP_APP_DIR", str(d))
    d.mkdir()
    return d


def test_slice_srt_shifts_to_zero():
    from backend.services.publish_export import slice_srt
    entries = [
        {"start_time": "00:00:08,000", "end_time": "00:00:10,000", "text": "前"},
        {"start_time": "00:00:12,000", "end_time": "00:00:14,500", "text": "中"},
        {"start_time": "00:00:20,000", "end_time": "00:00:22,000", "text": "后"},
    ]
    body = slice_srt(entries, 10.0, 16.0)
    assert "中" in body and "前" not in body and "后" not in body
    assert "00:00:02,000 --> 00:00:04,500" in body


def test_list_presets_has_vertical_and_horizontal():
    from backend.services.publish_export import list_presets
    keys = {p["key"] for p in list_presets()}
    assert keys == {"douyin", "xiaohongshu", "shorts", "bilibili", "original", "1080p60"}


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="本机没有 ffmpeg")
@pytest.mark.parametrize('temp_name', ['export temp', "Ana's [editing], café"])
def test_export_original_reencodes_and_is_idempotent(data_dir, tmp_path, monkeypatch, temp_name):
    from backend.core.path_utils import get_project_directory
    from backend.services.publish_export import ExportRequest, export_clip

    temp_root = tmp_path / temp_name
    temp_root.mkdir()
    monkeypatch.setattr(tempfile, 'tempdir', str(temp_root))
    pid, cid = "exp1", "1"
    pdir = get_project_directory(pid)
    raw = pdir / "raw"
    raw.mkdir(parents=True)
    video = raw / "input.mp4"
    subprocess.run(
        ["ffmpeg", "-hide_banner", "-loglevel", "error",
         "-f", "lavfi", "-i", "color=c=blue:s=1280x720:d=3",
         "-f", "lavfi", "-i", "sine=f=440:d=3", "-shortest", "-y", str(video)],
        check=True,
    )
    (pdir / "metadata").mkdir(parents=True, exist_ok=True)
    (pdir / "metadata" / "clips_metadata.json").write_text(json.dumps([
        {"id": cid, "generated_title": "测试片", "start_time": "00:00:00,500", "end_time": "00:00:02,500"}
    ]), encoding="utf-8")
    (pdir / "raw" / "input.srt").write_text(
        "1\n00:00:00,000 --> 00:00:02,000\n你好世界\n\n2\n00:00:02,000 --> 00:00:03,000\n第二句\n",
        encoding="utf-8",
    )

    req = ExportRequest(pid, cid, preset="original", subtitles=True, title_card=False)
    r1 = export_clip(req)
    assert r1["ok"] and Path(r1["path"]).exists() and Path(r1["path"]).stat().st_size > 0
    assert r1.get("cached") is False
    r2 = export_clip(req)
    assert r2.get("cached") is True and r2["path"] == r1["path"]


@pytest.mark.skipif(not shutil.which('ffmpeg'), reason='本机没有 ffmpeg')
def test_1080p60_actual_file_and_cache_keep_spec(data_dir, tmp_path, monkeypatch):
    from backend.services import publish_export as export
    video = tmp_path / '24fps portrait.mp4'
    subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i','testsrc2=size=180x320:rate=24:duration=1',
                    '-f','lavfi','-i','sine=frequency=440:duration=1','-c:v','libx264','-c:a','aac',str(video)], check=True)
    monkeypatch.setattr(export, 'find_source_video', lambda _:video)
    monkeypatch.setattr(export, 'load_clip_meta', lambda *_:{'id':'1','title':'spec','start_time':'00:00:00,000','end_time':'00:00:01,000'})
    original = export.export_clip(export.ExportRequest('spec','1','original',False,False))
    assert original['fps'] == 24 and original['width'] == 180
    req = export.ExportRequest('spec','1','1080p60',False,False)
    output = export.export_clip(req)
    assert output['path'] != original['path']
    assert (output['width'], output['height'], output['fps'], output['video_codec']) == (1920,1080,60,'h264')
    streams = json.loads(subprocess.check_output(['ffprobe','-v','error','-show_streams','-of','json',output['path']]))['streams']
    assert next(s for s in streams if s['codec_type']=='audio')['codec_name'] == 'aac'
    assert int(next(s for s in streams if s['codec_type']=='video')['nb_frames']) == 60
    again = export.export_clip(req)
    assert again['cached'] and again['fps'] == 60 and again['width'] == 1920
    with pytest.raises(ValueError, match='固定横屏'):
        export.export_clip(export.ExportRequest('spec','1','1080p60',layout='none'))


@pytest.mark.skipif(not shutil.which('ffmpeg'), reason='本机没有 ffmpeg')
@pytest.mark.parametrize('size, rotation, preset, layout, portrait', [
    ('180x320', None, 'original', None, True),
    ('320x180', 90, 'original', None, True),    # a phone clip: stored landscape, shown portrait
    ('320x180', None, 'original', None, False),
    ('320x180', None, 'douyin', 'none', False),  # layout=none keeps the landscape source frame
    ('320x180', None, 'douyin', None, True),
])
def test_captions_are_sized_for_the_frame_they_are_burned_on(data_dir, tmp_path, monkeypatch, size, rotation, preset, layout, portrait):
    """The line budget and the font size both follow the output frame, not only the preset's size."""
    from backend.services import publish_export as export
    video = tmp_path / 'source.mp4'
    subprocess.run(['ffmpeg', '-v', 'error', '-f', 'lavfi', '-i', f'color=size={size}:rate=30:duration=1',
                    '-c:v', 'libx264', str(video)], check=True)
    if rotation:
        plain, video = video, tmp_path / 'phone.mp4'
        rotated = subprocess.run(['ffmpeg', '-v', 'error', '-display_rotation:v:0', str(rotation), '-i', str(plain),
                                  '-c', 'copy', str(video)], capture_output=True, check=False)
        if b'Unrecognized option' in rotated.stderr:  # FFmpeg before 6 writes the display matrix from the rotate tag
            subprocess.run(['ffmpeg', '-v', 'error', '-i', str(plain), '-c', 'copy',
                            '-metadata:s:v:0', f'rotate={rotation}', str(video)], check=True)
        else:
            rotated.check_returncode()
    monkeypatch.setattr(export, 'find_source_video', lambda _: video)
    monkeypatch.setattr(export, 'load_clip_meta', lambda *_: {'id': '1', 'title': 't', 'start_time': '00:00:00,000', 'end_time': '00:00:01,000'})
    monkeypatch.setattr(export, '_load_srt_entries', lambda _: [{'start_time': '00:00:00,000', 'end_time': '00:00:01,000', 'text': '字幕'}])
    seen = {}
    slice_srt, build_filter = export.slice_srt, export._build_filter

    def record_limit(entries, start, end, line_limit=None):
        seen['limit'] = line_limit
        return slice_srt(entries, start, end, line_limit)

    def record_graph(*args, **kwargs):
        built = build_filter(*args, **kwargs)
        seen['graph'] = built[0]
        return built

    monkeypatch.setattr(export, 'slice_srt', record_limit)
    monkeypatch.setattr(export, '_build_filter', record_graph)
    result = export.export_clip(export.ExportRequest('frame', '1', preset=preset, subtitles=True, title_card=False, layout=layout))

    assert (result['height'] > result['width']) == portrait
    assert seen['limit'] == export.subtitle_line_limit(result['width'], result['height'])
    # `clean` is Fontsize=16; a portrait frame burns it at 0.47 of that.
    assert ('Fontsize=7.5,' in seen['graph']) == portrait
    assert ('Fontsize=16,' in seen['graph']) != portrait


@pytest.mark.skipif(not shutil.which('ffmpeg'), reason='本机没有 ffmpeg')
def test_studio_1080p60_reencodes_final_file_without_double_text(data_dir, tmp_path, monkeypatch):
    from backend.services import publish_export as export
    video = tmp_path / 'studio final.mp4'
    subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i','color=size=320x180:rate=30:duration=1',
                    '-c:v','libx264',str(video)],check=True)
    monkeypatch.setattr(export,'load_clip_meta',lambda *_:{'source_type':'studio','video_path':str(video),'title':'finished','duration_sec':1})
    def forbidden(*_):
        pytest.fail('must retain Studio rendered text instead of loading raw subtitles')
    monkeypatch.setattr(export,'find_source_video',forbidden)
    monkeypatch.setattr(export,'_load_srt_entries',forbidden)
    output=export.export_clip(export.ExportRequest('spec','studio-1','1080p60'))
    assert (output['width'],output['height'],output['fps']) == (1920,1080,60)
    assert '不重复烧录' in output['warnings'][0]


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="本机没有 ffmpeg")
@pytest.mark.parametrize("cleanup_denied", [False, True])
def test_export_finalizes_atomically_on_project_volume(data_dir, tmp_path, monkeypatch, cleanup_denied):
    import errno

    from backend.services import output_branding
    from backend.services import publish_export as export

    video = tmp_path / "source.mp4"
    subprocess.run(
        ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=size=320x180:duration=1", str(video)],
        check=True,
    )
    monkeypatch.setattr(export, "find_source_video", lambda _: video)
    monkeypatch.setattr(export, "load_clip_meta", lambda *_: {
        "id": "1", "start_time": "00:00:00,000", "end_time": "00:00:01,000",
    })
    if cleanup_denied:
        temporary_directory = export.tempfile.TemporaryDirectory

        class BusyTemporaryDirectory(temporary_directory):
            @classmethod
            def _rmtree(cls, path, ignore_errors=False, repeated=False):
                if not ignore_errors:
                    raise PermissionError(errno.EACCES, "temporary directory is busy", path)
                return super()._rmtree(path, ignore_errors=ignore_errors, repeated=repeated)

        monkeypatch.setattr(export.tempfile, "TemporaryDirectory", BusyTemporaryDirectory)
    replace = output_branding.os.replace

    def replace_on_project_volume(source, destination):
        source, destination = Path(source), Path(destination)
        if source.name == "content.mp4" and not source.is_relative_to(destination.parent):
            raise OSError(errno.EXDEV, "Invalid cross-device link")
        return replace(source, destination)

    monkeypatch.setattr(output_branding.os, "replace", replace_on_project_volume)
    request = export.ExportRequest("external-volume", "1", preset="original", subtitles=False, title_card=False)
    result = export.export_clip(request)
    output = Path(result["path"])

    assert result["ok"] and output.is_file() and output.stat().st_size > 0
    assert not list(output.parent.glob(".ac-export-*"))
    assert export.export_clip(request)["cached"]
