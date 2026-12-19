"""Regression tests for Style Clone Beta reliability (vision fallback + extract hardening)."""
from __future__ import annotations

import errno
import subprocess
from pathlib import Path

import pytest
from PIL import Image

from backend.core.failure_codes import UserFacingError
from backend.services.studio.intelligence import VisionRequestError
from backend.services.studio.templates import cloner


def _write_colored_frames(
    tmp_path: Path,
    *,
    count: int = 3,
    size: tuple[int, int] = (90, 160),
    color: tuple[int, int, int] = (20, 90, 220),
) -> list[Path]:
    tmp_path.mkdir(parents=True, exist_ok=True)
    out: list[Path] = []
    for idx in range(count):
        p = tmp_path / f'frame_{idx + 1:02d}.jpg'
        Image.new('RGB', size, color=color).save(p, format='JPEG')
        out.append(p)
    return out


def test_start_clone_job_degrades_to_visual_rule_fallback_on_vision_failed(tmp_path, monkeypatch):
    monkeypatch.setattr(cloner, 'get_data_directory', lambda: tmp_path)
    frames = _write_colored_frames(tmp_path / 'src_frames', count=3, color=(20, 95, 235))
    fake_video = tmp_path / 'ref.mp4'
    fake_video.write_bytes(b'fake-mp4-bytes')
    monkeypatch.setattr(cloner, 'extract_reference_frames', lambda _v, _o, count=6: frames)

    def _boom_vision(_content):
        raise VisionRequestError('vision_failed', 'Upstream 429 rate limited', http_status=429)

    job = cloner.start_clone_job(
        reference_file=fake_video,
        prompt_hint='',
        vision_caller=_boom_vision,
        render_preview=False,
        sync_run=True,
    )
    assert job['status'] == 'ready'
    assert job['step'] == 'ready'
    assert job['extraction_mode'] == 'visual_rule_fallback'
    assert job['blueprint'] is not None
    assert job['blueprint']['accent_color'].startswith('#')
    assert job['blueprint']['caption_y'] == pytest.approx(0.72, abs=0.05)


def test_visual_rule_fallback_handles_bright_landscape_corrupt_frames_and_prompt_hint(tmp_path):
    frames = _write_colored_frames(tmp_path, count=2, size=(160, 90), color=(230, 232, 235))
    corrupt = tmp_path / 'corrupt.jpg'
    corrupt.write_bytes(b'not-a-valid-jpeg')

    bp = cloner.infer_blueprint_from_visual_rules(
        frames=[*frames, corrupt],
        prompt_hint='使用薄荷绿 衬线大字 胶片颗粒',
        depth_mode='on',
    )
    assert bp.accent_color == '#34D399'
    assert bp.font_style == 'serif'
    assert bp.font_scale == 'L'
    assert bp.grain_enabled is True
    assert bp.depth_enabled is True
    assert bp.caption_paint == 'black_box'
    assert bp.caption_y == pytest.approx(0.82, abs=0.05)


def test_extract_reference_frames_handles_ultra_short_clip_with_zero_sec_fallback(tmp_path, monkeypatch):
    video = tmp_path / 'short.mp4'
    video.write_bytes(b'short-video-bytes')
    out_dir = tmp_path / 'frames'
    monkeypatch.setattr(cloner, '_ffmpeg_bin', lambda: 'ffmpeg')
    monkeypatch.setattr(cloner, '_ffprobe_bin', lambda: 'ffprobe')
    monkeypatch.setattr(cloner.subprocess, 'check_output', lambda *_a, **_kw: '0.35\n')

    seen_cmds: list[list[str]] = []

    def _fake_run(cmd, **_kw):
        seen_cmds.append(cmd)
        # Fail scaled pass (simulating odd-dimension/rotated codec), succeed on 0s unscaled fallback
        if '-vf' in cmd:
            return subprocess.CompletedProcess(cmd, 1, '', 'scale error')
        Path(cmd[-1]).write_bytes(b'\xff\xd8\xff\xd9')
        return subprocess.CompletedProcess(cmd, 0, '', '')

    monkeypatch.setattr(cloner.subprocess, 'run', _fake_run)
    frames = cloner.extract_reference_frames(video, out_dir, count=3)
    assert len(frames) == 1
    assert frames[0].name == 'frame_01.jpg'
    assert any('-ss' in cmd and cmd[cmd.index('-ss') + 1] == '0' for cmd in seen_cmds)


def test_extract_reference_frames_rejects_empty_file_with_structured_code(tmp_path, monkeypatch):
    empty_vid = tmp_path / 'empty.mp4'
    empty_vid.write_bytes(b'')
    monkeypatch.setattr(cloner, '_ffmpeg_bin', lambda: 'ffmpeg')
    monkeypatch.setattr(cloner, '_ffprobe_bin', lambda: None)

    with pytest.raises(UserFacingError) as exc_info:
        cloner.extract_reference_frames(empty_vid, tmp_path / 'frames', count=3)
    assert exc_info.value.code == 'extract_failed'


def test_extract_reference_frames_propagates_enospc_as_disk_full(tmp_path, monkeypatch):
    video = tmp_path / 'ref.mp4'
    video.write_bytes(b'fake-mp4')
    monkeypatch.setattr(cloner, '_ffmpeg_bin', lambda: 'ffmpeg')
    monkeypatch.setattr(cloner, '_ffprobe_bin', lambda: None)

    def _raise_enospc(*_a, **_kw):
        raise OSError(errno.ENOSPC, 'No space left on device')

    monkeypatch.setattr(cloner.subprocess, 'run', _raise_enospc)
    with pytest.raises(UserFacingError) as exc_info:
        cloner.extract_reference_frames(video, tmp_path / 'frames', count=2)
    assert exc_info.value.code == 'disk_full'


def test_infer_blueprint_survives_calibration_exception(tmp_path, monkeypatch):
    frames = _write_colored_frames(tmp_path, count=2)
    from backend.services.studio.templates.cloner_parts import geometry

    monkeypatch.setattr(geometry, 'calibrate_colors', lambda *_a, **_kw: (_ for _ in ()).throw(ZeroDivisionError('bad box')))
    bp = cloner.infer_blueprint(
        frames=frames,
        vision_caller=lambda _c: {
            'name_zh': '测试风格',
            'name_en': 'Test Style',
            'desc_zh': '测试',
            'desc_en': 'Test',
            'accent_color': '#FFE548',
            'text_color': '#FFFFFF',
            'caption_motion': 'spring_pop',
            'header_style': 'none',
            'font_style': 'sans',
            'font_scale': 'M',
            'depth_enabled': False,
            'grain_enabled': False,
            'category': 'general',
        },
    )
    assert bp.name_en == 'Test Style'
