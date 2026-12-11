"""Backend unit & route tests for CaptionAppearance (ASS/HTML/cache), batch sync, and clean-source export (#999)."""
from __future__ import annotations

import json
from pathlib import Path

from fastapi.testclient import TestClient
import pytest

from backend.api.v1.studio_routes.editor_export import _export_download_headers
from backend.services.studio.caption_appearance import (
    CaptionAppearance,
    build_html_caption_css,
    resolve_caption_appearance,
)
from backend.services.studio.models import (
    ApplyCaptionStyleRequest,
    Draft,
    ExportDraftRequest,
    Packaging,
    PackagingCue,
    Scene,
)
from backend.services.studio.overlay_fill import build_fill
from backend.services.studio.packaging_html import overlay_cache_path
from backend.services.studio.packaging_render import scene_ass
from backend.services.studio import store


def _sample_draft(draft_id: str = "d1", title: str = "AI 产品为什么早期失败") -> Draft:
    return Draft(
        id=draft_id,
        title=title,
        hook="开场钩子",
        scenes=[Scene(id="s1", label="S1", start=1.0, end=8.0)],
        language="zh",
        aspect="portrait",
        layout="crop",
        subtitles=True,
        subtitle_mode="bilingual",
        packaging=Packaging(
            template="interview_zh",
            audience_language="zh",
            source_language="en",
            title_lines=["AI 产品"],
            cues=[
                PackagingCue(
                    start=1.2,
                    end=5.5,
                    text="这就是系统设计的核心原则。",
                    original="This is the core principle of system design.",
                )
            ],
        ),
    )


def test_caption_appearance_defaults_and_backward_compatible_serialization() -> None:
    default_app = CaptionAppearance()
    assert default_app.is_default() is True
    assert default_app.to_fill_dict() is None
    assert build_html_caption_css(default_app) == ""

    draft = _sample_draft()
    dumped = draft.model_dump()
    assert "caption_appearance" not in dumped

    custom = CaptionAppearance(
        font_preset="serif",
        size_preset="large",
        color_preset="cinema_yellow",
        position_preset="upper",
    )
    assert custom.is_default() is False
    draft_custom = draft.model_copy(update={"caption_appearance": custom})
    dumped_custom = draft_custom.model_dump()
    assert dumped_custom["caption_appearance"] == {
        "font_preset": "serif",
        "size_preset": "large",
        "color_preset": "cinema_yellow",
        "position_preset": "upper",
    }
    # Round-trip validation
    reloaded = Draft.model_validate(dumped_custom)
    assert reloaded.caption_appearance == custom


def test_ass_renderer_consumes_caption_appearance_with_bilingual_mode() -> None:
    draft = _sample_draft()
    assert draft.packaging is not None

    base_ass = scene_ass(
        draft.packaging,
        draft.scenes,
        0,
        layout="crop",
        subtitle_mode="bilingual",
        caption_appearance=None,
    )
    custom_app = CaptionAppearance(
        font_preset="serif",
        size_preset="large",
        color_preset="cinema_yellow",
        position_preset="upper",
    )
    styled_ass = scene_ass(
        draft.packaging,
        draft.scenes,
        0,
        layout="crop",
        subtitle_mode="bilingual",
        caption_appearance=custom_app,
    )

    assert "Noto Serif CJK SC" in styled_ass
    assert "&H004CE0FF" in styled_ass  # cinema_yellow BGR
    # Large font scale (62 * 1.16 = 72) vs default 62
    assert "Style: Caption,Noto Serif CJK SC,72," in styled_ass
    assert "Style: Caption," in base_ass and ",62," in base_ass
    # Upper position shifts y upward compared to default 1420
    assert "\\pos(540,1420)" in base_ass
    assert "\\pos(540,1228)" in styled_ass
    # Bilingual secondary cue still present alongside custom appearance (may wrap with \N)
    assert "This is the core principle" in styled_ass
    assert "of system design." in styled_ass

    # High-contrast preset sets ASS BorderStyle=3
    hc_ass = scene_ass(
        draft.packaging,
        draft.scenes,
        0,
        layout="crop",
        caption_appearance=CaptionAppearance(color_preset="high_contrast"),
    )
    assert ",3,14,0,2,48,48,0,1" in hc_ass


def test_html_fill_css_and_overlay_cache_key_change_with_caption_appearance() -> None:
    draft = _sample_draft()
    fill_default = build_fill(
        draft.packaging,
        7.0,
        scenes=draft.scenes,
        template="editorial",
        subtitle_mode="bilingual",
        caption_appearance=None,
    )
    assert "caption_appearance" not in fill_default

    custom = CaptionAppearance(
        font_preset="rounded",
        size_preset="small",
        color_preset="high_contrast",
        position_preset="lower",
    )
    fill_custom = build_fill(
        draft.packaging,
        7.0,
        scenes=draft.scenes,
        template="editorial",
        subtitle_mode="bilingual",
        caption_appearance=custom,
    )
    assert fill_custom["caption_appearance"] == custom.to_fill_dict()

    cache_default = overlay_cache_path("proj-test", "editorial", fill_default, frames=210)
    cache_custom = overlay_cache_path("proj-test", "editorial", fill_custom, frames=210)
    assert cache_default != cache_custom

    css = build_html_caption_css(custom)
    assert "#cap, .ac-mk-caption" in css
    assert "zoom:" not in css
    assert "scale(0.86)" in css
    assert "rgba(12, 13, 16, 0.84)" in css
    assert "translateY(72px)" in css


def test_batch_apply_caption_style_updates_other_drafts_atomically(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(store, "get_projects_directory", lambda: tmp_path)
    pid = "proj-batch-1"
    (tmp_path / pid).mkdir(parents=True, exist_ok=True)
    d1 = _sample_draft("d1", "Clip 1").model_dump()
    d2 = _sample_draft("d2", "Clip 2").model_dump()
    d3 = _sample_draft("d3", "Clip 3").model_dump()
    store.write(pid, {"drafts": [d1, d2, d3], "jobs": [], "events": [], "output_variants": []})

    custom = CaptionAppearance(
        font_preset="sans",
        size_preset="large",
        color_preset="warm_gold",
        position_preset="upper",
    )
    res = store.apply_caption_style_to_project(
        pid,
        source_draft_id="d1",
        caption_appearance=custom,
        subtitle_mode="bilingual",
        subtitles=False,
        strip_caption_punctuation=True,
    )
    assert res["updated_count"] == 2
    assert set(res["updated_draft_ids"]) == {"d2", "d3"}

    state = store.read(pid)
    by_id = {d["id"]: d for d in state["drafts"]}
    # Source draft untouched by batch apply; other drafts updated & revision bumped
    assert by_id["d1"]["revision"] == 1
    assert by_id["d2"]["revision"] == 2
    assert by_id["d3"]["revision"] == 2
    assert by_id["d2"]["caption_appearance"] == custom.model_dump()
    assert by_id["d2"]["packaging"]["captions_enabled"] is False
    assert by_id["d2"]["subtitles"] is False
    assert by_id["d3"]["strip_caption_punctuation"] is True

    # Re-applying identical style is a clean no-op
    res_again = store.apply_caption_style_to_project(
        pid,
        source_draft_id="d1",
        caption_appearance=custom,
        subtitle_mode="bilingual",
        subtitles=False,
        strip_caption_punctuation=True,
    )
    assert res_again["updated_count"] == 0


def test_clean_source_request_and_download_headers() -> None:
    req = ExportDraftRequest(revision=2, clean_source=True)
    assert req.clean_source is True

    normal_hdr = _export_download_headers("深度拆解 AI 架构", "abcdef123456", clean_source=False)
    clean_hdr = _export_download_headers("深度拆解 AI 架构", "abcdef123456", clean_source=True)
    assert "_clean_abcdef12.mp4" in clean_hdr["Content-Disposition"]
    assert "_clean_" not in normal_hdr["Content-Disposition"]

    # Validate ApplyCaptionStyleRequest schema
    apply_req = ApplyCaptionStyleRequest(
        source_draft_id="d1",
        caption_appearance=CaptionAppearance(color_preset="cinema_yellow"),
        subtitle_mode="bilingual",
    )
    assert apply_req.caption_appearance is not None
    assert resolve_caption_appearance(apply_req.caption_appearance).ass_primary == "&H004CE0FF"
