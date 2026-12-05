"""Wave 1 1-7: UserFacingError carries explicit catalog error_codes instead of collapsing into generic 'validation'."""
from types import SimpleNamespace

import pytest

from backend.core.failure_codes import UserFacingError, sentence, user_visible_error
from backend.core.sentry_setup import studio_error_code
from backend.pipeline.failures import PipelineFailure
from backend.services.studio import preflight


def test_user_facing_error_preserves_explicit_catalog_code_and_message():
    err = UserFacingError(sentence('no_complete_version'), code='no_complete_version')
    assert studio_error_code(err) == 'no_complete_version'
    assert user_visible_error(err) == sentence('no_complete_version')

    # Without an explicit code, legacy UserFacingError keeps 'validation' compatibility.
    plain = UserFacingError('自定义提示')
    assert studio_error_code(plain) == 'validation'
    assert user_visible_error(plain) == '自定义提示'

    # An unknown/non-catalog code falls back safely to 'validation'.
    unknown = UserFacingError('自定义提示', code='not_a_real_catalog_code')
    assert studio_error_code(unknown) == 'validation'


def test_preflight_enforce_preserves_asr_failure_code():
    asr_err = PipelineFailure(stage='SUBTITLE', code='whisper_not_installed', message='未安装 Whisper')
    result = preflight.PreflightResult(
        inputs=preflight.ResolvedInputs(video=None),
        probe=preflight.NOT_PROBED,
        settings=preflight.SettingsSnapshot('whisper_local', None, False, 'subtitle', False),
        route='subtitle',
        route_certain=True,
        asr_failure=asr_err,
    )
    with pytest.raises(UserFacingError) as exc_info:
        preflight.enforce(result)
    assert studio_error_code(exc_info.value) == 'whisper_not_installed'
    assert user_visible_error(exc_info.value) == asr_err.user_message()


def test_initial_derive_short_longform_source_reports_no_complete_version(monkeypatch):
    from backend.services.studio import jobs

    monkeypatch.setattr(jobs, '_known_source_duration', lambda _video: 20.0)
    with pytest.raises(UserFacingError) as exc_info:
        jobs._initial_derive(
            'p1',
            {'preferences': {}},
            SimpleNamespace(),
            {},
            ['youtube_long'],
            {'outro_enabled': True, 'outro_version': 'v1'},
            [],
        )
    assert studio_error_code(exc_info.value) == 'no_complete_version'


def test_readiness_and_render_use_fine_grained_codes(monkeypatch):
    from backend.services import ai_model_settings
    from backend.services.studio import readiness, render

    monkeypatch.setattr(ai_model_settings, 'load', lambda: (_ for _ in ()).throw(RuntimeError('corrupt')))
    with pytest.raises(UserFacingError) as exc_info:
        readiness.ensure_analysis_usable()
    assert studio_error_code(exc_info.value) == 'llm_not_configured'

    monkeypatch.setattr(render, '_probe', lambda _video: {'width': 0, 'height': 0, 'duration': 10.0})
    monkeypatch.setattr(render, '_clamp_scenes_to_video_stream', lambda d, _i: d)
    monkeypatch.setattr(render, 'validate_scenes', lambda *_a, **_k: None)
    from backend.services.studio.models import Draft, Scene
    draft = Draft(id='d1', title='t', scenes=[Scene(id='s1', start=0.0, end=5.0)])
    with pytest.raises(UserFacingError) as render_exc:
        render.render_draft('p1', 'fake.mp4', draft, 'j1', lambda *_a, **_k: None)
    assert studio_error_code(render_exc.value) == 'source_unreadable'
