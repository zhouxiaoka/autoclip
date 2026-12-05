"""Red-first regressions for Wave 2 (2-6) ONNX subject_matte & cv2 framing subprocess isolation."""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest


def test_subject_matte_runs_in_isolated_subprocess_and_degrades_on_crash(tmp_path, monkeypatch):
    """If the ONNX matte worker crashes (e.g. SIGSEGV / OOM exit -11), main process survives and returns None."""
    from backend.services.studio import framing, subject_matte

    video = tmp_path / 'in.mp4'
    video.write_bytes(b'video')
    dest = tmp_path / 'matte.mp4'
    dest.write_bytes(b'partial-garbage')

    monkeypatch.setattr(framing, 'load_cv2', lambda: object())
    seen_cmds: list[list[str]] = []

    def fake_run(cmd, **kwargs):
        seen_cmds.append(list(cmd))
        return subprocess.CompletedProcess(cmd, returncode=-11, stdout=b'', stderr=b'Fatal Python error: Segmentation fault')

    monkeypatch.setattr(subject_matte, '_run_worker_subprocess', fake_run)

    result = subject_matte.generate_scene_matte(
        video,
        start=0.0,
        duration=5.0,
        picture_filter='[0:v]null[base]',
        picture_label='base',
        fps=30,
        dest=dest,
    )
    assert result is None
    assert not dest.exists()
    assert len(seen_cmds) == 1
    assert any('subject_matte_worker.py' in arg for arg in seen_cmds[0])


def test_subject_matte_propagates_cancellation(tmp_path, monkeypatch):
    """JobStopped during isolated matte worker must propagate rather than silently degrading."""
    from backend.core.project_cancellation import JobStopped
    from backend.services.studio import framing, subject_matte

    video = tmp_path / 'in.mp4'
    video.write_bytes(b'video')
    monkeypatch.setattr(framing, 'load_cv2', lambda: object())
    monkeypatch.setattr(
        subject_matte,
        '_run_worker_subprocess',
        lambda *a, **k: (_ for _ in ()).throw(JobStopped('p1')),
    )

    with pytest.raises(JobStopped):
        subject_matte.generate_scene_matte(
            video,
            start=0.0,
            duration=5.0,
            picture_filter='[0:v]null[base]',
            picture_label='base',
            dest=tmp_path / 'matte.mp4',
        )


def test_framing_scan_speakers_uses_isolated_subprocess_and_deserializes_shots(tmp_path, monkeypatch):
    """framing.scan_speakers delegates heavy cv2/YuNet work to framing_worker.py and restores shot tuples."""
    from backend.services.studio import framing
    from backend.services.studio.models import Scene

    video = tmp_path / 'in.mp4'
    video.write_bytes(b'video')
    monkeypatch.delenv('AUTOCLIP_FRAMING_IN_PROCESS', raising=False)
    monkeypatch.setattr(framing, 'is_installed', lambda: True)

    seen_cmds: list[list[str]] = []

    def fake_run(cmd, **kwargs):
        seen_cmds.append(list(cmd))
        out_idx = cmd.index('--output') + 1
        payload = [
            {
                'shots': [
                    [0.0, 5.0, [{'offset': 1.0, 't': 1.0, 'frontal': [{'x': 0.5, 'w': 0.2}], 'turned': [], 'wide': []}]]
                ],
                'faces': 1,
                'samples': 1,
            }
        ]
        Path(cmd[out_idx]).write_text(json.dumps(payload), encoding='utf-8')
        return subprocess.CompletedProcess(cmd, returncode=0, stdout=b'', stderr=b'')

    monkeypatch.setattr(framing, '_run_worker_subprocess', fake_run)

    scans = framing.scan_speakers(video, [Scene(id='s1', start=0.0, end=5.0, label='intro')])
    assert len(seen_cmds) == 1
    assert any('framing_worker.py' in arg for arg in seen_cmds[0])
    assert len(scans) == 1
    assert scans[0]['faces'] == 1
    assert isinstance(scans[0]['shots'][0], tuple)
    assert scans[0]['shots'][0][:2] == (0.0, 5.0)


def test_local_speaker_framing_falls_back_to_full_frame_when_worker_crashes(tmp_path, monkeypatch):
    """When the isolated framing worker crashes with SIGSEGV, _local_speaker_framing degrades to full_frame."""
    from backend.services.studio import framing, jobs

    video = tmp_path / 'in.mp4'
    video.write_bytes(b'video')
    monkeypatch.delenv('AUTOCLIP_FRAMING_IN_PROCESS', raising=False)
    monkeypatch.setattr(framing, 'is_installed', lambda: True)
    monkeypatch.setattr('backend.services.publish_export._probe', lambda _v: {'width': 1920, 'height': 1080, 'duration': 10.0})
    monkeypatch.setattr(
        framing,
        '_run_worker_subprocess',
        lambda cmd, **k: subprocess.CompletedProcess(cmd, returncode=-11, stdout=b'', stderr=b'segfault'),
    )

    draft_dict = {
        'id': 'd1',
        'title': 'T',
        'scenes': [{'id': 's1', 'start': 0.0, 'end': 5.0, 'label': 'L'}],
    }
    scenes, mode = jobs._local_speaker_framing(
        draft_dict, video, window=None, wait_sec=0.0, scans={}, cues=[]
    )
    assert scenes is None
    assert mode == 'full_frame'
