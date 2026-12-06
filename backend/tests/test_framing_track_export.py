"""Unit tests for R2 per-frame framing_track.json trajectory export."""
from __future__ import annotations

import json

from backend.services.studio import framing
from backend.services.studio.models import CropPoint, Draft, Scene


def test_export_framing_track_crop_ease_and_fit(tmp_path):
    draft = Draft(
        id='d-track',
        title='Track Export',
        hook='Track Export',
        aspect='portrait',
        layout='crop',
        scenes=[
            Scene(
                id='s1',
                start=0.0,
                end=2.0,
                crop_x=0.25,
                crop_track=[
                    CropPoint(start=0.0, crop_x=0.0, mode='crop'),
                    CropPoint(start=1.0, crop_x=1.0, mode='crop', ease=0.5),
                ],
            ),
        ],
    )
    out_json = tmp_path / 'framing_track.json'
    pts = framing.export_framing_track(draft, 1920, 1080, fps=10.0, out_path=out_json)
    assert out_json.is_file()
    loaded = json.loads(out_json.read_text(encoding='utf-8'))
    assert loaded == pts
    assert len(loaded) == 21
    # 16:9 -> 9:16 portrait crop window inside 1920x1080 is 608x1080
    assert loaded[0]['x'] == 0
    assert loaded[0]['y'] == 0
    assert loaded[0]['w'] == 608
    assert loaded[0]['h'] == 1080
    assert loaded[0]['src_w'] == 1920
    assert loaded[0]['src_h'] == 1080
    assert loaded[0]['layout'] == 'crop'
    assert loaded[0]['speaker_id'] == 'scene_s1_k0'

    # Mid-ease at t=1.2s is strictly between 0 and max_x
    mid = [p for p in loaded if abs(p['t'] - 1.2) < 0.05][0]
    assert 0 < mid['x'] < (1920 - 608)

    # After ease at t=1.6s reaches right edge max_x
    end = [p for p in loaded if abs(p['t'] - 1.6) < 0.05][0]
    assert end['x'] == 1920 - 608

    # Fit layout outputs full source frame
    draft.layout = 'fit'
    fit_pts = framing.export_framing_track(draft, 1920, 1080, fps=5.0)
    assert all(
        p['x'] == 0 and p['y'] == 0 and p['w'] == 1920 and p['h'] == 1080 and p['layout'] == 'fit'
        for p in fit_pts
    )


def test_auto_frame_writes_framing_track_json_when_requested(tmp_path):
    draft = Draft(
        id='d-af',
        title='AF',
        hook='AF',
        aspect='portrait',
        layout='crop',
        scenes=[Scene(id='s1', start=0.0, end=2.0)],
    )
    fake_scans = [{
        'shots': [(0.0, 2.0, [{'t': 0.5, 'faces': [{'x': 0.3, 'y': 0.2, 'w': 0.12, 'h': 0.2, 'mouth': 0.5}]}])],
        'faces': 1,
        'samples': 1,
    }]
    out_json = tmp_path / 'framing_track.json'
    res = framing.auto_frame(
        tmp_path / 'v.mp4',
        draft,
        1920,
        1080,
        scans=fake_scans,
        track_out_path=out_json,
    )
    assert out_json.is_file()
    assert res['framing_track_path'] == str(out_json)
    assert res['framing_track_points'] == 21
    pts = json.loads(out_json.read_text(encoding='utf-8'))
    assert all(0 <= p['x'] and p['x'] + p['w'] <= 1920 for p in pts)
