"""Issue #722: Allow hiding original YouTube channel/source folio on editorial template."""
from backend.services.studio import overlay_fill
from backend.services.studio.models import Packaging, Scene


def _make_packaging(**overrides):
    base = dict(
        version=2,
        template='editorial',
        audience_language='en',
        source_language='en',
        title_lines=['Why small teams ship faster'],
        cues=[{'start': 0.0, 'end': 3.0, 'text': 'Small teams move quickly without layers of meetings'}],
        speakers=[{'at': 0.0, 'name': 'Alex Chen', 'role': 'Founder'}],
        issue='TECH PODCAST CHANNEL · 2026.11.28',
    )
    base.update(overrides)
    return Packaging(**base)


def test_editorial_issue_shown_by_default_and_hidden_when_disabled():
    scenes = [Scene(id='s1', start=0.0, end=3.0)]

    shown = overlay_fill.build_fill(_make_packaging(), 3.0, scenes=scenes, template='editorial')
    assert shown['issue'] == 'TECH PODCAST CHANNEL · 2026.11.28'

    hidden = overlay_fill.build_fill(_make_packaging(issue_enabled=False), 3.0, scenes=scenes, template='editorial')
    assert hidden['issue'] == ''


def test_editorial_issue_disabled_also_suppresses_guest_interview_fallback():
    scenes = [Scene(id='s1', start=0.0, end=3.0)]
    hidden = overlay_fill.build_fill(_make_packaging(issue='', issue_enabled=False), 3.0, scenes=scenes, template='editorial')
    assert hidden['issue'] == ''
