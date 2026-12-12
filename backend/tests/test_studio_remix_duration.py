"""A time-limited quote remix must never publish a longer encoded body."""

import json
import subprocess

import pytest
from pydantic import ValidationError

from backend.core.failure_codes import UserFacingError
from backend.services.studio import jobs, render, store
from backend.services.studio.models import Draft, DuplicateDraft, Scene
from backend.services.studio.render_parts import preflight_and_probe
from backend.utils.ffmpeg_utils import get_ffmpeg_path


def test_limit_is_optional_and_belongs_to_the_copy(tmp_path, monkeypatch):
    monkeypatch.setenv('AUTOCLIP_DATA_DIR', str(tmp_path))
    store.directory('p1').mkdir(parents=True)
    draft = Draft(id='d1', title='Original', scenes=[Scene(id='s', start=0, end=3)])
    parent = store.save_draft('p1', draft, create=True)
    assert 'remix_limit_seconds' not in parent
    request = DuplicateDraft(draft={**parent, 'remix_limit_seconds': 30}, title='Remix', language='source')
    copy = store.duplicate_draft('p1', request)
    assert Draft.model_validate(copy).remix_limit_seconds == 30
    assert next(d for d in store.read('p1')['drafts'] if d['id'] == draft.id) == parent
    with pytest.raises(ValidationError):
        Draft.model_validate({**parent, 'remix_limit_seconds': 31})


@pytest.mark.parametrize('field', ['audio', 'video', 'format'])
def test_stream_and_container_limits_use_unrounded_seconds(monkeypatch, tmp_path, field):
    times = {'video': '15.000000', 'audio': '15.000000', 'format': '15.000000'}

    def probe(*args, **kwargs):
        streams = [{'codec_type': k, 'duration': times[k]} for k in ('video', 'audio')]
        data = {'streams': streams, 'format': {'duration': times['format']}}
        return subprocess.CompletedProcess(args, 0, stdout=json.dumps(data))

    monkeypatch.setattr(render.project_cancellation, 'run', probe)
    body = tmp_path / 'body.mp4'
    preflight_and_probe.check_remix_duration(body, 15)
    times[field] = '15.001000'  # An ordinary display probe rounds this back to 15.00.
    with pytest.raises(UserFacingError, match='15 秒'):
        preflight_and_probe.check_remix_duration(body, 15)
    times[field] = 'N/A'
    with pytest.raises(UserFacingError):
        preflight_and_probe.check_remix_duration(body, 15)


def test_render_refuses_overrun_before_replacing_previous_output(tmp_path, monkeypatch):
    monkeypatch.setenv('AUTOCLIP_DATA_DIR', str(tmp_path))
    root = store.directory('p1')
    root.mkdir(parents=True)
    source = root / 'source.mp4'
    subprocess.run([
        get_ffmpeg_path(), '-v', 'error', '-f', 'lavfi', '-i', 'testsrc2=s=160x90:r=24:d=16',
        '-f', 'lavfi', '-i', 'sine=f=440:d=16', '-shortest', '-y', str(source),
    ], check=True)
    draft = Draft(id='d1', title='Remix', scenes=[Scene(id='s', start=0, end=15.1)], subtitles=False)
    render.render_draft('p1', source, draft, 'same', lambda _: None)
    out = root / 'output/studio/same.mp4'
    previous = out.read_bytes()
    limited = Draft.model_validate({**draft.model_dump(), 'remix_limit_seconds': 15})
    with pytest.raises(UserFacingError, match='15 秒') as error:
        render.render_draft('p1', source, limited, 'same', lambda _: None)
    assert out.read_bytes() == previous
    assert not list(out.parent.glob('*.part.mp4'))
    assert not jobs._is_plain_fallback_eligible(error.value, limited, {'brand_outro': True})
    assert jobs._is_plain_fallback_eligible(ValueError('overlay'), limited, {'brand_outro': True})
    limited.scenes = [Scene(id='s', start=0, end=14.9)]
    result = render.render_draft('p1', source, limited, 'same', lambda _: None)
    assert result['duration'] <= 15 and out.read_bytes() != previous
