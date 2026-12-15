from backend.services.studio.automotion.v11 import (
    HtmlOverlayScene,
    SubtitleCue,
    plan_v11_beats_from_cues,
    render_overlay_html,
    select_style_kit,
)


def plan(*texts):
    cues = [
        SubtitleCue(start=2 + i * 8, end=5 + i * 8, text=text)
        for i, text in enumerate(texts)
    ]
    return plan_v11_beats_from_cues(cues, duration_sec=35)


def test_auto_never_compares_share_with_year():
    beats = plan("50% of revenue", "A fire in 2012")
    assert [b.kind for b in beats] == ["kpi_counter"]
    assert beats[0].start == 2


def test_two_unrelated_percentages_are_independent():
    beats = plan("Costs rose 18%", "Retention is 85%")
    assert [(b.kind, b.start) for b in beats] == [
        ("kpi_counter", 2),
        ("kpi_counter", 10),
    ]
    assert len({b.beat_id for b in beats}) == 2


def test_single_figure_preserves_sign_and_precision_without_fake_meter():
    beats = plan("Margin changed by -2.5%")
    assert len(beats) == 1
    scene = HtmlOverlayScene(
        chapter_label="Margin",
        duration_sec=35,
        beats=beats,
        subtitles=(),
        aspect="9:16",
        width=720,
        height=1280,
    )
    html = render_overlay_html(
        scene, select_style_kit(title="Margin"), gsap_src="gsap.min.js"
    )
    assert ">-2.5%</div>" in html
    assert 'class="meter-track"' not in html


def test_no_year_chart_or_early_reveal():
    assert not plan("2012", "2024")
    assert not plan_v11_beats_from_cues(
        [SubtitleCue(start=34, end=35, text="40%")], duration_sec=35
    )
