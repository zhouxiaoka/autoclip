from backend.services.platform_strategy import platform_strategy
from backend.services.studio import overlay_fill, packaging
from backend.services.studio.models import Packaging, PackagingCue
from backend.services.studio.templates import cloner, registry


def moments(tmp_path, cues, policy="auto"):
    bp = cloner.StyleBlueprint(emoji_position="below", emoji_policy=policy)
    cloner.synthesize_template_dir("topic_probe", bp, tmp_path / "topic_probe")
    pkg = Packaging(
        version=2,
        template="editorial",
        audience_language="en",
        source_language="en",
        cues=cues,
    )
    with registry.override_user_templates_root(tmp_path):
        return overlay_fill.build_fill(
            Packaging.model_validate_json(pkg.model_dump_json()),
            6,
            template="topic_probe",
        )["moments"]


def test_saved_dialogue_without_hints(tmp_path):
    cues = [
        PackagingCue(text=t, start=a, end=b)
        for a, b, t in [
            (0, 0.57, "When we began"),
            (0.57, 1.53, "studying a second language,"),
            (1.56, 2.5, "we talked about"),
            (2.51, 2.81, "our own"),
            (2.81, 3.75, "software tools."),
        ]
    ]
    result = moments(tmp_path, cues)
    assert list(dict.fromkeys(m["emoji"] for m in result if m.get("emoji"))) == [
        "🎓",
        "⚙️",
    ]
    assert not any(m.get("emoji") for m in moments(tmp_path, cues, "explicit"))


def test_context_hint_survives_packaging_and_respects_explicit(tmp_path):
    def call(prompt, data):
        assert "emoji_topic" in prompt
        return {
            "title_lines": ["Keep it simple"],
            "accent_line": 0,
            "segments": [],
            "marks": [
                {"line": 0, "text": "simple", "emoji_topic": "travel"},
                {"line": 1, "text": "short", "emoji_topic": "bogus"},
            ],
        }

    lines = [
        {"start": 0, "end": 2, "text": "Keep it simple"},
        {"start": 2, "end": 4, "text": "Make it short"},
    ]
    pkg = packaging.build_packaging(
        {"title": "Keep it simple", "hook": ""},
        lines,
        platform_strategy("tiktok"),
        call=call,
    )
    assert pkg["cues"][0]["emoji_topic"] == "travel"
    assert not pkg["cues"][1].get("emoji_topic")
    assert moments(tmp_path, pkg["cues"])[0]["emoji"] == "✈️"
    assert not moments(tmp_path, pkg["cues"], "explicit")[0].get("emoji")
    pkg["cues"][0]["emoji"] = "🎯"
    assert moments(tmp_path, pkg["cues"])[0]["emoji"] == "🎯"


def test_short_screen_continuation_stays_inside_source_cue():
    from backend.services.studio.overlay_fill_parts.builder import _attach_auto_emoji

    parts = [
        {"t0": 0, "t1": 0.4, "_emoji_cue": 0, "zh": [{"s": "摄影"}]},
        {"t0": 0.4, "t1": 1.0, "_emoji_cue": 0, "zh": [{"s": "的乐趣"}]},
        {"t0": 1.0, "t1": 1.5, "_emoji_cue": 1, "zh": [{"s": "编程"}]},
        {"t0": 1.5, "t1": 1.9, "_emoji_cue": 2, "zh": [{"s": "音乐"}]},
        {"t0": 1.9, "t1": 2.3, "_emoji_cue": 3, "zh": [{"s": "的乐趣"}]},
    ]
    _attach_auto_emoji(parts, {"auto_emoji": True})
    assert [m.get("emoji") for m in parts] == ["📷", "📷", None, "🎵", None]
    assert not any("_emoji_cue" in m for m in parts)


def test_no_topic_on_neutral_and_no_extra_symbols_in_legacy():
    from backend.services.studio.overlay_fill_parts.builder import _attach_auto_emoji

    neutral = [
        {"t0": 0, "t1": 1, "zh": [{"s": "as we said"}], "_emoji_cue": 0},
        {"t0": 2, "t1": 3, "zh": [{"s": "music"}]},
    ]
    _attach_auto_emoji(neutral, {"auto_emoji": True})
    assert all("emoji" not in m for m in neutral)


def test_duration_and_ordinal_are_distinct():
    from backend.services.studio.overlay_fill_parts.builder import _attach_auto_emoji

    parts = [
        {"t0": 0, "zh": [{"s": "a second attempt"}]},
        {"t0": 2, "zh": [{"s": "every second counts"}]},
    ]
    _attach_auto_emoji(parts, {"auto_emoji": True})
    assert [p.get("emoji") for p in parts] == [None, "⏱️"]
