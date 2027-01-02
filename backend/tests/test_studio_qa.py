"""Shadow QA gate: each checker, the time budget, and an unchanged export."""
import hashlib
import json
import subprocess

import pytest

from backend.core import sentry_setup
from backend.services.studio import features, jobs, store
from backend.services.studio.models import QaReport
from backend.services.studio.qa import avsync, ending, face, jitter, loudness, record, report
from backend.utils.ffmpeg_utils import get_ffmpeg_path
from backend.utils.word_timing import write_word_timing


def _ctx(**overrides):
    values = dict(
        output=None, source=None, scenes=[], width=1080, height=1920, strategy_id='original',
        words=None, captions=False, title=False, packaged=False, title_y=0.12,
    )
    values.update(overrides)
    return report.Context(**values)


def _encode(path, *extra):
    subprocess.run([get_ffmpeg_path(), '-y', '-v', 'error', *extra, str(path)], check=True, timeout=30)


def test_avsync_threshold_and_buckets():
    assert avsync.judge_drift(0) == ('pass', 'lt40')
    assert avsync.judge_drift(40) == ('pass', 'lt40')
    assert avsync.judge_drift(-40) == ('pass', 'lt40')
    assert avsync.judge_drift(40.1) == ('fail', '40_80')
    assert avsync.judge_drift(80) == ('fail', '40_80')
    assert avsync.judge_drift(80.1) == ('fail', '80_200')
    assert avsync.judge_drift(200) == ('fail', '80_200')
    assert avsync.judge_drift(-250) == ('fail', 'gt200')


def test_avsync_media_fixtures(tmp_path):
    synced = tmp_path / 'synced.mp4'
    late = tmp_path / 'late.mp4'
    _encode(synced, '-f', 'lavfi', '-i', 'color=c=black:s=64x64:r=25:d=1',
            '-f', 'lavfi', '-i', 'sine=frequency=440:sample_rate=48000:duration=1', '-shortest')
    _encode(late, '-f', 'lavfi', '-i', 'color=c=black:s=64x64:r=25:d=1',
            '-itsoffset', '0.12', '-f', 'lavfi', '-i', 'sine=frequency=440:sample_rate=48000:duration=1', '-shortest')
    assert avsync.check(_ctx(output=synced), 5) == ('skip', 'start_only')
    outcome, bucket = avsync.check(_ctx(output=late), 5)
    assert outcome == 'fail'
    assert bucket in {'80_200', 'gt200'}
    silent = tmp_path / 'silent.mp4'
    _encode(silent, '-f', 'lavfi', '-i', 'color=c=black:s=64x64:r=25:d=0.4')
    assert avsync.check(_ctx(output=silent), 5) == ('skip', 'no_audio')


def test_loudness_targets_peak_and_summary_text():
    assert loudness.judge_levels(-14.0, -1.5) == ('pass', 'in_target')
    assert loudness.judge_levels(-15.0, -1.0) == ('pass', 'in_target')
    assert loudness.judge_levels(-13.0, -2.0) == ('pass', 'in_target')
    assert loudness.judge_levels(-16.0, -2.0) == ('fail', 'quiet_1_3')
    assert loudness.judge_levels(-18.1, -2.0) == ('fail', 'quiet_gt3')
    assert loudness.judge_levels(-12.0, -2.0) == ('fail', 'loud_1_3')
    assert loudness.judge_levels(-10.0, -2.0) == ('fail', 'loud_gt3')
    assert loudness.judge_levels(-14.0, -0.9) == ('fail', 'peak')
    assert loudness.judge_levels(-10.0, -0.2) == ('fail', 'peak_and_level')
    quiet = 'I: -16.4 LUFS\nLRA: 4.0 LU\nThreshold: -26.0 LUFS\nPeak: -2.0 dBFS\n'
    hot = 'I: -16.4 LUFS\nLRA: 4.0 LU\nThreshold: -26.0 LUFS\nPeak: -0.4 dBFS\n'
    assert loudness.parse_summary(quiet) == (-16.4, -2.0)
    assert loudness.judge_levels(*loudness.parse_summary(quiet)) == ('fail', 'quiet_1_3')
    assert loudness.judge_levels(*loudness.parse_summary(hot)) == ('fail', 'peak_and_level')


def test_loudness_media_fixtures(tmp_path):
    quiet = tmp_path / 'quiet.m4a'
    loud = tmp_path / 'loud.m4a'
    _encode(quiet, '-f', 'lavfi', '-i', 'sine=frequency=440:sample_rate=48000:duration=3',
            '-af', 'volume=-30dB', '-c:a', 'aac')
    _encode(loud, '-f', 'lavfi', '-i', 'sine=frequency=440:sample_rate=48000:duration=3',
            '-af', 'volume=10dB', '-c:a', 'aac')
    quiet_levels = loudness.measure(quiet, 15)
    loud_levels = loudness.measure(loud, 15)
    assert loudness.judge_levels(*quiet_levels)[0] == 'fail'
    assert loudness.judge_levels(*loud_levels)[0] == 'fail'
    assert quiet_levels[0] < -14 < loud_levels[0]


def test_jitter_track_and_sampled_motion(monkeypatch):
    calm = jitter.judge_motion(0, 60, 0.1, 0.1)
    assert calm == ('pass', 'calm')
    width = 1000
    flashing = report.SceneSpan(0, 30, [(0.0, 0.0), (0.2, 0.2), (0.4, 0.0)])
    assert jitter.flashes(flashing.points, width) == 1
    assert jitter.check(_ctx(width=width, scenes=[flashing]), 1) == ('fail', 'flash')
    steady = report.SceneSpan(0, 30, [(0.0, 0.40), (10.0, 0.55), (20.0, 0.70)])
    assert jitter.check(_ctx(width=width, scenes=[steady]), 1) == ('pass', 'calm')

    def noisy(_path, _at, _timeout):
        # Under the 96px sample's noise floor. Scaling these used to fail RMS.
        return [(0.05, 0.0), (0.04, 0.0), (0.06, 0.0)]

    def wobble(_path, _at, _timeout):
        # ~0.5 sample px is about 6 output px: visible, and not a pan.
        return [(0.50, 0.0), (-0.45, 0.0), (0.55, 0.0)]

    def pan(_path, _at, _timeout):
        return [(2.0, 0.0), (2.1, 0.0), (1.9, 0.0)]

    ctx = _ctx(width=1080, scenes=[report.SceneSpan(0, 2)])
    ctx.output = type('File', (), {'is_file': lambda self: True})()
    monkeypatch.setattr(jitter, '_sample_shifts', noisy)
    assert jitter.check(ctx, 1) == ('pass', 'calm')
    monkeypatch.setattr(jitter, '_sample_shifts', wobble)
    assert jitter.check(ctx, 1) == ('fail', 'rms')
    monkeypatch.setattr(jitter, '_sample_shifts', pan)
    assert jitter.check(ctx, 1) == ('pass', 'calm')


def test_shift_estimator_sees_a_two_pixel_move():
    width, height = 32, 32

    def frame(column):
        raw = bytearray([30]) * (width * height)
        for y in range(8, 24):
            for x in range(column, column + 6):
                raw[y * width + x] = 220
        return bytes(raw)

    dx, dy = jitter.estimate_shift(frame(8), frame(10), width, height)
    assert abs(dx - 2.0) < 0.75
    assert abs(dy) < 0.75
    still_x, still_y = jitter.estimate_shift(frame(8), frame(8), width, height)
    assert abs(still_x) < 0.5
    assert abs(still_y) < 0.5


def test_ending_word_and_sentence_boundaries():
    words = [
        {'start': 0.0, 'end': 0.4, 'text': 'hello'},
        {'start': 0.4, 'end': 1.0, 'text': 'there.'},
        {'start': 1.2, 'end': 1.6, 'text': 'Next'},
    ]
    assert ending.judge_ending(words, 1.0, 0.0) == ('pass', 'complete')
    assert ending.judge_ending(words, 0.2, 0.0) == ('fail', 'mid_word')
    assert ending.judge_ending(words, 0.92, 0.0) == ('pass', 'complete')
    open_sentence = [
        {'start': 0.0, 'end': 1.0, 'text': 'there'},
        {'start': 1.2, 'end': 1.6, 'text': 'more'},
    ]
    assert ending.judge_ending(open_sentence, 1.0, 0.0) == ('fail', 'mid_sentence')
    assert ending.judge_ending(open_sentence, 1.0, 0.0)[1] != 'mid_word'
    paused = [
        {'start': 0.0, 'end': 1.0, 'text': 'there'},
        {'start': 1.8, 'end': 2.2, 'text': 'later'},
    ]
    assert ending.judge_ending(paused, 1.0, 0.0) == ('pass', 'complete')
    assert ending.judge_ending([], 1.0, 0.0) == ('skip', 'no_words')
    for last_word in ('القرار؟', 'دی۔', 'छोड़ी।', 'القرار؟»', 'عملي.»'):
        finished = [
            {'start': 0.0, 'end': 1.0, 'text': last_word},
            {'start': 1.2, 'end': 1.6, 'text': 'next'},
        ]
        assert ending.judge_ending(finished, 1.0, 0.0) == ('pass', 'complete')
    quoted_name = [{'start': 0.0, 'end': 1.0, 'text': '«بغداد»'}, {'start': 1.2, 'end': 1.6, 'text': 'next'}]
    assert ending.judge_ending(quoted_name, 1.0, 0.0) == ('fail', 'mid_sentence')
    assert ending.check(_ctx(), 1) == ('skip', 'no_words')


def test_ending_uses_the_transcript_sidecar_and_drops_the_words(tmp_path, monkeypatch):
    srt = tmp_path / 'input.srt'
    srt.write_text('1\n00:00:00,000 --> 00:00:01,000\nhello there\n\n2\n00:00:01,200 --> 00:00:01,600\nmore\n', encoding='utf-8')
    write_word_timing(srt, [
        {'start': 0.0, 'end': 1.0, 'text': 'hello there', 'words': [
            {'start': 0.0, 'end': 0.4, 'text': 'hello'},
            {'start': 0.4, 'end': 1.0, 'text': 'there'},
        ]},
        {'start': 1.2, 'end': 1.6, 'text': 'more', 'words': [
            {'start': 1.2, 'end': 1.6, 'text': 'more'},
        ]},
    ])
    source = tmp_path / 'input.mp4'
    source.write_bytes(b'synthetic')
    monkeypatch.setattr('backend.services.publish_export.find_source_video', lambda _project: source)
    words = record._words(source)
    assert ending.judge_ending(words, 0.2, 0.0) == ('fail', 'mid_word')
    assert ending.judge_ending(words, 1.0, 0.0) == ('fail', 'mid_sentence')
    body = report.run_checks(
        report.Context(words=words, scenes=[report.SceneSpan(0.0, 1.0)]),
        (('ending', ending.check),),
    )
    dumped = json.dumps(body)
    assert 'hello' not in dumped and 'there' not in dumped and 'more' not in dumped
    assert body['checks'][0]['bucket'] == 'mid_sentence'


def test_face_overlap_buckets_and_detected_boxes(monkeypatch, tmp_path):
    assert face.judge_cover(0) == ('pass', 'none')
    assert face.judge_cover(0.09) == ('fail', 'lt10')
    assert face.judge_cover(0.10) == ('fail', '10_40')
    assert face.judge_cover(0.40) == ('fail', '10_40')
    assert face.judge_cover(0.41) == ('fail', 'gt40')
    clear = _ctx(captions=True)
    covered = _ctx(captions=True)
    rects = face.overlay_rects(1080, 1920, captions=True, title=False, packaged=False, title_y=0.12)
    assert face.covered_fraction((400, 400, 200, 200), rects) == 0
    assert face.covered_fraction((100, 1800, 80, 80), rects) > 0.4
    output = tmp_path / 'frame.mp4'
    output.write_bytes(b'not-decoded-here')

    def boxes(_path, _at, _w, _h, _timeout):
        return [(400.0, 400.0, 200.0, 200.0)]

    monkeypatch.setattr(face, 'detect_faces', boxes)
    monkeypatch.setattr('backend.services.studio.framing.is_installed', lambda: True)
    clear.output = output
    assert face.check(clear, 1) == ('pass', 'none')
    monkeypatch.setattr(face, 'detect_faces', lambda *_args: [(100.0, 1800.0, 80.0, 80.0)])
    covered.output = output
    assert face.check(covered, 1) == ('fail', 'gt40')
    assert face.check(_ctx(captions=False, title=False), 1) == ('pass', 'none')
    monkeypatch.setattr('backend.services.studio.framing.is_installed', lambda: False)
    assert face.check(covered, 1) == ('skip', 'no_detector')


def test_caption_check_still_runs_when_presence_skips(monkeypatch, tmp_path):
    output = tmp_path / 'frame.mp4'
    output.write_bytes(b'not-decoded-here')
    ctx = _ctx(
        captions=True, output=output, source=output,
        scenes=[report.SceneSpan(0.0, 2.0, [(0.0, 0.2)])],
    )
    monkeypatch.setattr(face, '_presence_check', lambda *_args, **_kwargs: ('skip', 'timeout'))
    monkeypatch.setattr('backend.services.studio.framing.is_installed', lambda: True)
    monkeypatch.setattr(face, 'detect_faces', lambda *_args: [(100.0, 1800.0, 80.0, 80.0)])
    assert face.check(ctx, 2.0) == ('fail', 'gt40')


def test_budget_skips_a_slow_checker_and_keeps_going():
    ticks = [0.0]

    def clock():
        return ticks[0]

    def slow(_ctx, _limit):
        ticks[0] = 20.0
        return 'fail', 'flash'

    def fine(_ctx, _limit):
        return 'pass', 'complete'

    body = report.run_checks(_ctx(), (('jitter', slow), ('ending', fine)), clock=clock)
    assert body['checks'][0]['checker'] == 'jitter'
    assert body['checks'][0]['outcome'] == 'skip'
    assert body['checks'][0]['bucket'] == 'timeout'
    assert body['checks'][1] == {
        'checker': 'ending', 'outcome': 'skip', 'bucket': 'budget', 'duration_ms': 0,
    }


def test_checker_exception_is_a_skip_and_a_sanitized_sentry_event(monkeypatch, tmp_path):
    captured = {}

    def explode(_ctx, _limit):
        raise RuntimeError(r'boom C:\secret\clip.mp4 transcript hello')

    def capture(error, phase):
        captured['error'] = error
        captured['phase'] = phase

    monkeypatch.setattr(report, 'capture_studio_exception', capture)
    body = report.run_checks(_ctx(), (('loudness', explode),))
    assert body['checks'][0]['outcome'] == 'skip'
    assert body['checks'][0]['bucket'] == 'error'
    assert str(captured['error']) == 'loudness'
    assert captured['phase'] == 'qa'
    assert 'secret' not in str(captured['error'])
    monkeypatch.setenv('AUTOCLIP_APP_DIR', str(tmp_path))
    event = {
        'tags': {'area': 'studio', 'phase': 'qa', 'error_code': 'unexpected', 'path': r'C:\secret\clip.mp4'},
        'exception': {'values': [{'type': 'QaCheckerError', 'value': r'C:\secret\clip.mp4 hello'}]},
    }
    clean = sentry_setup.before_send(event)
    assert clean['tags'] == {'area': 'studio', 'phase': 'qa', 'error_code': 'unexpected'}
    assert 'secret' not in json.dumps(clean)
    assert 'hello' not in json.dumps(clean)


def test_report_model_keeps_buckets_only():
    body = report.run_checks(_ctx(), record.RUNNERS)
    parsed = QaReport.model_validate(body)
    assert parsed.mode == 'shadow'
    assert [item.checker for item in parsed.checks] == list(report.CHECKERS)
    assert set(parsed.model_dump()) == {'schema_version', 'mode', 'duration_ms', 'checks'}
    with pytest.raises(Exception):
        QaReport.model_validate({**body, 'checks': [{**body['checks'][0], 'bucket': 'C:/secret'}]})


def test_feature_defaults_and_safe_mode_kill_switch():
    assert features.DEFAULTS['qa_gate_blocking'] == 'shadow'
    assert features.normalize_flag('qa_gate_blocking', 'blocking') == 'block'
    assert features.resolve_features(None)['qa_gate_blocking'] == 'shadow'
    assert features.resolve_features({'qa_gate_blocking': 'block'})['qa_gate_blocking'] == 'block'
    killed = features.resolve_features({'autoclip_safe_mode': True, 'qa_gate_blocking': 'block'})
    assert killed['qa_gate_blocking'] == 'off'
    forced = features.resolve_features({'autoclip_safe_mode': True}, env='qa_gate_blocking=block')
    assert forced['qa_gate_blocking'] == 'off'
    assert record.effective_mode({'qa_gate_blocking': 'block'}) == 'shadow'
    assert record.effective_mode({'qa_gate_blocking': 'off'}) == 'off'
    assert record.effective_mode({'autoclip_safe_mode': True, 'qa_gate_blocking': 'shadow'}) == 'off'
    assert features.flag_enabled(features.DEFAULTS, 'qa_gate_blocking') is False


def _project(tmp_path, monkeypatch, features_snapshot):
    monkeypatch.setenv('AUTOCLIP_APP_DIR', str(tmp_path))
    monkeypatch.setenv('AUTOCLIP_DATA_DIR', str(tmp_path))
    (tmp_path / 'privacy.json').write_text('{"crash_reports":false,"analytics":false}')
    monkeypatch.setattr(jobs, 'sync_project_completion', lambda _project_id: None)
    monkeypatch.setattr(jobs, '_design_covers', lambda *_args, **_kwargs: None)
    root = store.directory('qa-shadow')
    (root / 'raw').mkdir(parents=True)
    source = root / 'raw' / 'input.mp4'
    source.write_bytes(b'controlled original input')
    store.write('qa-shadow', {
        'drafts': [],
        'events': [],
        'jobs': [{'job_id': 'job-1', 'status': 'queued', 'instance': store.INSTANCE}],
        'output_variants': [{
            'id': 'v1', 'draft_id': 'd1', 'draft_revision': 1, 'strategy_id': 'original',
            'strategy_version': 1, 'status': 'running', 'render_job_id': 'job-1',
        }],
        'generation': {'status': 'rendering', 'auto_start': True, 'features': features_snapshot},
        'analysis': {'status': 'running', 'phase': 'rendering', 'run_id': 'flow', 'instance': store.INSTANCE},
    })
    return root, source


def test_shadow_render_writes_qa_and_leaves_the_export_bytes(tmp_path, monkeypatch):
    root, source = _project(tmp_path, monkeypatch, {'qa_gate_blocking': 'shadow'})
    output = root / 'output' / 'studio' / 'job-1.mp4'
    payload = b'rendered-bytes-v1'

    def fake_render(*_args, **_kwargs):
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_bytes(payload)
        return {'path': str(output), 'width': 1080, 'height': 1920}

    monkeypatch.setattr(jobs, 'render_draft', fake_render)
    before = hashlib.sha256(source.read_bytes()).hexdigest()
    seen = {}
    from backend.services.studio.qa import schedule as qa_schedule
    real_schedule = qa_schedule.schedule_after_render

    def spy(project_id, draft, job_id, result):
        saved = store.read(project_id)
        seen['status'] = saved['output_variants'][0]['status']
        seen['cover_pending'] = saved['jobs'][0].get('cover_pending')
        return real_schedule(project_id, draft, job_id, result)

    monkeypatch.setattr(qa_schedule, 'schedule_after_render', spy)
    jobs._render('qa-shadow', object(), 'job-1')
    assert seen == {'status': 'completed', 'cover_pending': False}
    from backend.services.studio.qa.schedule import drain
    drain(40)
    assert output.read_bytes() == payload
    assert hashlib.sha256(source.read_bytes()).hexdigest() == before
    saved = store.read('qa-shadow')
    job = saved['jobs'][0]
    variant = saved['output_variants'][0]
    assert job['status'] == 'completed'
    assert job['result']['path'] == str(output)
    assert variant['status'] == 'completed'
    assert variant['qa']['mode'] == 'shadow'
    assert [item['checker'] for item in variant['qa']['checks']] == list(report.CHECKERS)
    assert job['qa'] == variant['qa']
    sidecar = json.loads(output.with_suffix('.qa.json').read_text(encoding='utf-8'))
    assert sidecar['mode'] == 'shadow'
    assert 'rendered-bytes' not in json.dumps(sidecar)
    assert all(item['bucket'] != 'error' for item in sidecar['checks'])
    assert output.read_bytes() == payload


def test_block_is_recorded_as_shadow_and_a_checker_crash_cannot_fail_the_export(tmp_path, monkeypatch):
    root, _source = _project(tmp_path, monkeypatch, {'qa_gate_blocking': 'block'})
    output = root / 'output' / 'studio' / 'job-1.mp4'
    payload = b'still-the-export'
    captured = []

    def fake_render(*_args, **_kwargs):
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_bytes(payload)
        return {'path': str(output), 'width': 64, 'height': 64}

    def boom(*_args, **_kwargs):
        raise RuntimeError(r'C:\secret\clip.mp4')

    monkeypatch.setattr(jobs, 'render_draft', fake_render)
    monkeypatch.setattr('backend.services.studio.qa.schedule._spawn', boom)
    monkeypatch.setattr(
        'backend.services.studio.qa.schedule.capture_studio_exception',
        lambda error, phase: captured.append((str(error), phase)),
    )
    jobs._render('qa-shadow', object(), 'job-1')
    from backend.services.studio.qa.schedule import drain
    drain(10)
    saved = store.read('qa-shadow')
    assert saved['jobs'][0]['status'] == 'completed'
    assert saved['output_variants'][0]['status'] == 'completed'
    assert 'qa' not in saved['output_variants'][0]
    assert output.read_bytes() == payload
    assert captured == [('runner', 'qa')]
    assert 'secret' not in captured[0][0]


def test_off_and_safe_mode_do_not_write_a_report(tmp_path, monkeypatch):
    root, _source = _project(tmp_path, monkeypatch, {'qa_gate_blocking': 'off'})
    output = root / 'output' / 'studio' / 'job-1.mp4'

    def fake_render(*_args, **_kwargs):
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_bytes(b'untouched')
        return {'path': str(output), 'width': 64, 'height': 64}

    monkeypatch.setattr(jobs, 'render_draft', fake_render)
    jobs._render('qa-shadow', object(), 'job-1')
    saved = store.read('qa-shadow')
    assert saved['jobs'][0]['status'] == 'completed'
    assert 'qa' not in saved['jobs'][0]
    assert 'qa' not in saved['output_variants'][0]
    assert not output.with_suffix('.qa.json').exists()
    assert output.read_bytes() == b'untouched'

    def arm_safe(data):
        data['jobs'].append({'job_id': 'job-2', 'status': 'queued', 'instance': store.INSTANCE})
        data['output_variants'].append({
            'id': 'v2', 'draft_id': 'd1', 'draft_revision': 1, 'strategy_id': 'original',
            'strategy_version': 1, 'status': 'running', 'render_job_id': 'job-2',
        })
        data['generation']['features'] = {'autoclip_safe_mode': True, 'qa_gate_blocking': 'shadow'}
        data['generation']['status'] = 'rendering'

    store.change('qa-shadow', arm_safe)
    second = root / 'output' / 'studio' / 'job-2.mp4'

    def render_second(*_args, **_kwargs):
        second.write_bytes(b'also-untouched')
        return {'path': str(second)}

    monkeypatch.setattr(jobs, 'render_draft', render_second)
    jobs._render('qa-shadow', object(), 'job-2')
    again = store.read('qa-shadow')
    assert again['jobs'][-1]['status'] == 'completed'
    assert 'qa' not in again['jobs'][-1]
    assert not second.with_suffix('.qa.json').exists()


def test_correlation_lag_on_a_shifted_noise():
    import numpy as np
    rate = avsync.RATE
    rng = np.random.default_rng(7)
    margin = int(0.25 * rate)
    src = rng.standard_normal(rate + margin * 2).astype(np.float32)
    shift = int(0.08 * rate)
    matched = src[margin:margin + rate]
    late = src[margin + shift:margin + shift + rate]
    assert abs(avsync._lag_ms(matched.tobytes(), src.tobytes(), 0.25)) < 5
    assert abs(avsync._lag_ms(late.tobytes(), src.tobytes(), 0.25) - 80) < 5
    assert avsync._lag_ms(np.zeros(rate, dtype=np.float32).tobytes(), src.tobytes(), 0.25) is None


def test_avsync_correlates_the_source_segment(tmp_path):
    src = tmp_path / 'src.mp4'
    late = tmp_path / 'late.mp4'
    noise = 'anoisesrc=color=white:sample_rate=48000:duration=4:amplitude=0.4'
    _encode(src, '-f', 'lavfi', '-i', 'color=c=black:s=64x64:r=25:d=4',
            '-f', 'lavfi', '-i', noise, '-shortest', '-c:v', 'libx264', '-preset', 'ultrafast', '-c:a', 'aac')
    _encode(late, '-f', 'lavfi', '-i', 'color=c=black:s=64x64:r=25:d=4',
            '-itsoffset', '0.08', '-f', 'lavfi', '-i', noise, '-shortest',
            '-c:v', 'libx264', '-preset', 'ultrafast', '-c:a', 'aac')
    scenes = [report.SceneSpan(0, 4)]
    assert avsync.check(_ctx(output=src, source=src, scenes=scenes), 8) == ('pass', 'lt40')
    outcome, bucket = avsync.check(_ctx(output=late, source=src, scenes=scenes), 8)
    assert outcome == 'fail'
    assert bucket in {'40_80', '80_200'}


def test_loudness_does_not_decode_video(monkeypatch, tmp_path):
    seen = {}

    def fake_run(cmd, timeout, text=False):
        seen['cmd'] = cmd

        class Proc:
            returncode = 0
            stderr = 'I: -14.0 LUFS\nPeak: -2.0 dBFS\n'
            stdout = ''

        return Proc()

    monkeypatch.setattr(loudness, 'run', fake_run)
    assert loudness.measure(tmp_path / 'clip.mp4', 4) == (-14.0, -2.0)
    cmd = seen['cmd']
    assert cmd.index('-vn') > cmd.index('-i')
    assert '-sn' in cmd and '-dn' in cmd and '-map' in cmd
    limits = report.checker_limits(60)
    assert 3 <= limits['loudness'] <= 5


def test_non_python_host_uses_the_packaged_runtime(tmp_path, monkeypatch):
    import os
    from pathlib import Path
    from backend.services.studio.qa import schedule as qa_schedule
    resources = tmp_path / 'resources'
    if os.name == 'nt':
        runtime = resources / 'python' / 'python.exe'
        venv_runtime = resources / 'venv' / 'Scripts' / 'python.exe'
    else:
        runtime = resources / 'python' / 'bin' / 'python3'
        venv_runtime = resources / 'venv' / 'bin' / 'python'
    runtime.parent.mkdir(parents=True)
    venv_runtime.parent.mkdir(parents=True)
    runtime.write_bytes(b'portable')
    venv_runtime.write_bytes(b'venv')
    host = resources / 'autoclip-backend.exe'
    host.write_bytes(b'')
    monkeypatch.setattr(qa_schedule.sys, 'executable', str(host))
    cmd, kwargs = qa_schedule._command()
    assert Path(cmd[-3]) == runtime
    assert cmd[-2:] == ['-m', 'backend.services.studio.qa.worker']
    flags = qa_schedule._windows_creation_flags(0x00004000)
    assert flags & 0x08000000
    assert flags & 0x00000200
    assert flags & 0x00004000
    if os.name == 'nt':
        assert kwargs['creationflags'] & 0x08000000
    else:
        assert kwargs.get('start_new_session') is True


def test_windows_taskkill_hides_the_console(monkeypatch):
    from backend.services.studio.qa import schedule as qa_schedule
    monkeypatch.setattr(qa_schedule.os, 'name', 'nt')
    seen = {}

    def run(command, **run_kwargs):
        seen['command'] = command
        seen['flags'] = run_kwargs.get('creationflags')
        return None

    monkeypatch.setattr(qa_schedule.subprocess, 'run', run)
    proc = type('Proc', (), {
        'pid': 4321,
        'poll': lambda self: None,
        'wait': lambda self, timeout=0: 0,
        'kill': lambda self: None,
    })()
    qa_schedule._kill(proc)
    assert seen['command'][:4] == ['taskkill', '/F', '/T', '/PID']
    assert seen['flags'] & 0x08000000


def test_windows_low_priority_hides_the_console(monkeypatch):
    from backend.services import render_limits
    monkeypatch.setattr(render_limits.sys, 'platform', 'win32')
    cmd, kwargs = render_limits.low_priority(['ffmpeg', '-version'])
    assert cmd[-2:] == ['ffmpeg', '-version']
    assert kwargs['creationflags'] & 0x08000000
    assert kwargs['creationflags'] & 0x00004000


def test_analytics_identity_rejects_paths_and_stores_anonymous_ids(tmp_path, monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from backend.api.v1.settings import router
    monkeypatch.setenv('AUTOCLIP_APP_DIR', str(tmp_path))
    app = FastAPI()
    app.include_router(router)
    client = TestClient(app)
    rejected = client.put('/settings/analytics-identity', json={'distinct_id': '../private/path'})
    assert rejected.status_code == 422
    assert not (tmp_path / 'analytics.json').exists()
    accepted = client.put('/settings/analytics-identity', json={'distinct_id': '018f6b2a-7c3d-7b2a-8c11-111111111111'})
    assert accepted.status_code == 200
    stored = json.loads((tmp_path / 'analytics.json').read_text(encoding='utf-8'))
    assert stored == {'distinct_id': '018f6b2a-7c3d-7b2a-8c11-111111111111'}
    assert not list(tmp_path.glob('analytics.json.*.tmp'))


def test_analytics_identity_change_is_used_by_later_events(tmp_path, monkeypatch):
    import os
    from backend.services.studio.qa import telemetry
    old = '018f6b2a-7c3d-7b2a-8c11-111111111111'
    new = '018f6b2a-7c3d-7b2a-8c11-222222222222'
    monkeypatch.setenv('AUTOCLIP_APP_DIR', str(tmp_path))
    monkeypatch.setenv('AUTOCLIP_ANONYMOUS_DEVICE_ID', old)
    monkeypatch.setenv('AUTOCLIP_POSTHOG_KEY', 'phc_test')
    (tmp_path / 'analytics.json').write_text(json.dumps({'distinct_id': old}), encoding='utf-8')
    assert telemetry.remember_distinct_id(new)
    assert telemetry.anonymous_distinct_id() == new
    # The launch env is only a fallback. The file wins for events in this process.
    assert os.environ['AUTOCLIP_ANONYMOUS_DEVICE_ID'] == old
    assert telemetry.remember_distinct_id(new)
    assert telemetry.anonymous_distinct_id() == new
    captured = {}

    def urlopen(request, timeout=1.5):
        captured['body'] = json.loads(request.data.decode())

        class _Resp:
            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

        return _Resp()

    monkeypatch.setattr(telemetry.urllib.request, 'urlopen', urlopen)
    telemetry.emit_checked({'duration_ms': 1, 'checks': []}, 'loudness_target')
    assert captured['body']['distinct_id'] == new
    assert telemetry.stored_distinct_id() == new
    assert telemetry._analytics_allowed() is True


def test_identity_temp_file_includes_the_pid(tmp_path, monkeypatch):
    import os
    from pathlib import Path
    from backend.services.studio.qa import telemetry
    monkeypatch.setenv('AUTOCLIP_APP_DIR', str(tmp_path))
    names = []
    original = Path.replace

    def spy(self, target):
        if self.name.endswith('.tmp'):
            names.append(self.name)
        return original(self, target)

    monkeypatch.setattr(Path, 'replace', spy)
    assert telemetry.remember_distinct_id('018f6b2a-7c3d-7b2a-8c11-111111111111')
    assert len(names) == 1
    assert names[0].startswith(f'analytics.json.{os.getpid()}.')
    assert names[0].endswith('.tmp')
    assert names[0] != 'analytics.json.tmp'


def test_event_variant_comes_from_the_generation(tmp_path, monkeypatch):
    _project(tmp_path, monkeypatch, {'qa_gate_blocking': 'block'})
    assert record._assigned_variant('qa-shadow') == 'block'


def test_hard_cap_kills_the_child(monkeypatch):
    import sys
    from backend.services.studio.qa import schedule as qa_schedule
    monkeypatch.setattr(qa_schedule, 'HARD_CAP_S', 0.6)
    monkeypatch.setattr(qa_schedule, '_command', lambda: ([sys.executable, '-c', 'import time; time.sleep(30)'], {}))
    body = qa_schedule._spawn({})
    assert [row['bucket'] for row in body['checks']] == ['timeout'] * len(report.CHECKERS)


def test_backend_emits_one_qa_event(monkeypatch, tmp_path):
    from backend.services.studio.qa import telemetry
    monkeypatch.setenv('AUTOCLIP_APP_DIR', str(tmp_path))
    monkeypatch.setenv('AUTOCLIP_POSTHOG_KEY', 'phc_test')
    monkeypatch.delenv('VITE_PUBLIC_POSTHOG_KEY', raising=False)
    (tmp_path / 'privacy.json').write_text('{"analytics":false,"crash_reports":false}')
    called = []
    monkeypatch.setattr(telemetry.urllib.request, 'urlopen', lambda *args, **kwargs: called.append(args))
    report_body = {
        'schema_version': 1, 'mode': 'shadow', 'duration_ms': 900,
        'checks': [
            {'checker': name, 'outcome': 'pass', 'bucket': 'lt40' if name == 'avsync' else 'none', 'duration_ms': 10}
            for name in report.CHECKERS
        ],
    }
    telemetry.emit_checked(report_body, 'original')
    assert called == []
    (tmp_path / 'privacy.json').write_text('{"analytics":true,"crash_reports":false}')
    captured = {'bodies': []}

    class Resp:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def read(self):
            return b''

    def urlopen(req, timeout=0):
        captured['timeout'] = timeout
        captured['bodies'].append(json.loads(req.data.decode()))
        return Resp()

    monkeypatch.setattr(telemetry.urllib.request, 'urlopen', urlopen)
    (tmp_path / 'analytics.json').write_text('{"distinct_id":"018f6b2a-7c3d-7b2a-8c11-111111111111"}')
    telemetry.emit_checked(report_body, 'original', variant='block')
    telemetry.emit_checked(report_body, 'original', variant='block')
    bodies = captured['bodies']
    assert len(bodies) == 2
    assert bodies[0]['distinct_id'] == bodies[1]['distinct_id'] == '018f6b2a-7c3d-7b2a-8c11-111111111111'
    body = bodies[0]
    assert body['event'] == 'studio_qa_checked'
    assert body['properties']['studio_schema_version'] == 2
    assert body['properties']['qa_mode'] == 'shadow'
    assert body['properties']['runtime'] == 'python'
    assert body['properties']['$feature/qa_gate_blocking'] == 'block'
    for name in report.CHECKERS:
        assert body['properties'][f'qa_{name}'] == 'pass'
    assert 'lt40' == body['properties']['qa_avsync_bucket']
    assert 'api_key' not in body['properties']
    assert 'private' not in json.dumps(body['properties'])
    assert captured['timeout'] <= 2
    (tmp_path / 'analytics.json').unlink()
    telemetry.emit_checked(report_body, 'original')
    telemetry.emit_checked(report_body, 'original')
    minted = captured['bodies'][-2:]
    assert minted[0]['distinct_id'] == minted[1]['distinct_id']
    assert minted[0]['distinct_id'] != body['distinct_id']
    assert minted[0]['properties']['$feature/qa_gate_blocking'] == 'shadow'
    stored = json.loads((tmp_path / 'analytics.json').read_text(encoding='utf-8'))
    assert stored['distinct_id'] == minted[0]['distinct_id']


def test_portrait_minute_finishes_under_the_cap_and_skips_under_30_percent(tmp_path):
    import time
    from pathlib import Path
    video = tmp_path / 'portrait.mp4'
    subprocess.run([
        get_ffmpeg_path(), '-y', '-v', 'error',
        '-f', 'lavfi', '-i', 'color=c=0x202020:s=1080x1920:r=8:d=60',
        '-f', 'lavfi', '-i', 'anoisesrc=color=white:sample_rate=48000:duration=60:amplitude=0.2',
        '-shortest', '-c:v', 'libx264', '-preset', 'ultrafast', '-crf', '36', '-pix_fmt', 'yuv420p',
        '-c:a', 'aac', '-ac', '1', str(video),
    ], check=True, timeout=180)
    from backend.services.studio.qa import schedule as qa_schedule
    limits = report.checker_limits(60)
    payload = {
        'output': str(video), 'source': str(video),
        'scenes': [{'start': 0.0, 'end': 60.0, 'points': []}],
        'width': 1080, 'height': 1920, 'strategy_id': 'original',
        'words': [{'start': 58.0, 'end': 59.2, 'text': 'done.'}],
        'captions': True, 'title': False, 'packaged': False, 'title_y': 0.12,
        'limits': limits,
    }
    started = time.monotonic()
    body = qa_schedule._spawn(payload)
    elapsed = time.monotonic() - started
    skips = [row for row in body['checks'] if row['outcome'] == 'skip']
    summary = {
        'elapsed_s': round(elapsed, 3),
        'duration_ms': body['duration_ms'],
        'skip_rate': len(skips) / len(body['checks']),
        'checks': [
            {key: row[key] for key in ('checker', 'outcome', 'bucket', 'duration_ms')}
            for row in body['checks']
        ],
    }
    Path('/tmp/qa-benchmark.json').write_text(json.dumps(summary), encoding='utf-8')
    assert elapsed < 12.5, summary
    assert len(skips) / len(body['checks']) < 0.30, summary
