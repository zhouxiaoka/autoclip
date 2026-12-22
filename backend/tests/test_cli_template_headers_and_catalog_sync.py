"""Regression tests for Customer #0 Case 14 (CLI standalone title/hook passthrough to HTML templates),
Case 15 (fresh data-dir remote template catalog auto-sync), and English template polish.
"""
from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from backend.services import zero_key_pipeline
from backend.services.studio import overlay_fill, render as studio_render
from backend.services.studio.models import Draft, Scene
from backend.services.studio.templates import catalog
from backend.services.studio.templates.catalog import CatalogEntry, CatalogManifest, TemplateCatalogError
from backend.services.studio.templates.spec import NameSpec


def _fake_manifest(*slugs: str) -> CatalogManifest:
    return CatalogManifest(
        schema_version=1,
        generated_at="2026-12-22T00:00:00Z",
        templates=[
            CatalogEntry(
                id=slug,
                version="1.0.0",
                name=NameSpec(zh=slug, en=slug),
                sha256="a" * 64,
                download_url=f"https://example.com/{slug}.zip",
                aspects=["portrait"],
            )
            for slug in slugs
        ],
    )


# ---------------------------------------------------------------------------
# Case 14: Standalone (draft.packaging is None) title/hook passthrough
# ---------------------------------------------------------------------------

class _StopAfterOverlay(BaseException):
    pass


def test_case14_standalone_draft_passes_title_and_hook_to_html_overlay(monkeypatch, tmp_path):
    """When draft.packaging is None (CLI zero-key), encoder must forward title_lines & deck to prepare_overlay."""
    captured: dict = {}

    def fake_prepare_overlay(project_id, template, packaging, duration, **kwargs):
        captured["template"] = template
        captured["packaging"] = packaging
        raise _StopAfterOverlay()

    from backend.services.studio import packaging_html
    from backend.services.studio.render_parts import encoder

    monkeypatch.setattr(packaging_html, "prepare_overlay", fake_prepare_overlay)
    monkeypatch.setattr(studio_render, "_check_render_disk_space", lambda *_a, **_kw: None)

    draft = Draft(
        id="d-case14",
        title="Why AI agents will take a decade",
        hook="Andrej Karpathy on the real bottlenecks holding agents back",
        scenes=[Scene(id="s1", label="s1", start=46.88, end=92.80)],
        language="source",
        aspect="landscape",
        layout="fit",
        subtitles=True,
        html_template="editorial_landscape",
    )
    entries = [
        {"start_time": "00:00:47,000", "end_time": "00:00:51,000", "text": "People underestimate how long agent reliability takes."},
    ]
    warnings: list[str] = []
    with pytest.raises(_StopAfterOverlay):
        encoder._encode_draft(
            "proj-c14",
            tmp_path / "in.mp4",
            draft,
            "job-c14",
            lambda *_a, **_kw: None,
            {"width": 1920, "height": 1080, "fps": 30.0, "duration": 120.0},
            1920,
            1080,
            warnings,
            True,
            entries,
            None,
            None,
            brand_outro=False,
            html_template="editorial_landscape",
            html_fallback="classic",
            features={"html_templates": True},
            safe_area="youtube_long",
            requested_template="editorial_landscape",
        )

    pkg = captured.get("packaging")
    assert isinstance(pkg, dict)
    assert pkg["title_lines"] == ["Why AI agents will take a decade"]
    assert pkg["deck"] == "Andrej Karpathy on the real bottlenecks holding agents back"
    assert pkg["title_enabled"] is True
    assert not any("标题区已留空" in w for w in warnings)

    # Verify overlay_fill build_fill + paint_fill keeps title_lines for editorial_landscape
    fill = overlay_fill.build_fill(
        pkg,
        duration=45.92,
        fps=30,
        template="editorial_landscape",
        scenes=draft.scenes,
        subtitle_mode="single",
    )
    painted = overlay_fill.paint_fill(fill, pkg, template="editorial_landscape")
    assert painted["title_lines"] == ["Why AI agents will take a decade"]
    assert painted["deck"] == "Andrej Karpathy on the real bottlenecks holding agents back"

    # Built-in portrait `editorial` (burn_cover_title=False) still strips title_lines (Case 01 preserved!)
    painted_portrait = overlay_fill.paint_fill(fill, pkg, template="editorial")
    assert painted_portrait["title_lines"] == []


def test_case14_missing_title_and_hook_emits_warning_for_burn_cover_title_template(monkeypatch, tmp_path):
    from backend.services.studio import packaging_html
    from backend.services.studio.render_parts import encoder

    def fake_prepare_overlay(*_a, **_kw):
        raise _StopAfterOverlay()

    monkeypatch.setattr(packaging_html, "prepare_overlay", fake_prepare_overlay)
    monkeypatch.setattr(studio_render, "_check_render_disk_space", lambda *_a, **_kw: None)

    draft = Draft(
        id="d-empty",
        title="   ",
        hook="",
        scenes=[Scene(id="s1", label="s1", start=0.0, end=10.0)],
        language="source",
        aspect="landscape",
        layout="fit",
        subtitles=True,
        html_template="editorial_landscape",
    )
    warnings: list[str] = []
    with pytest.raises(_StopAfterOverlay):
        encoder._encode_draft(
            "proj-empty",
            tmp_path / "in.mp4",
            draft,
            "job-empty",
            lambda *_a, **_kw: None,
            {"width": 1920, "height": 1080, "fps": 30.0, "duration": 20.0},
            1920,
            1080,
            warnings,
            True,
            [],
            None,
            None,
            brand_outro=False,
            html_template="editorial_landscape",
            html_fallback="classic",
            features={"html_templates": True},
            safe_area="youtube_long",
            requested_template="editorial_landscape",
        )
    assert any("editorial_landscape" in w and "标题区" in w for w in warnings), warnings


# ---------------------------------------------------------------------------
# Case 15: Fresh data-dir remote template auto-sync & actionable error messages
# ---------------------------------------------------------------------------

def test_case15_resolve_remote_entry_auto_syncs_on_fresh_datadir(monkeypatch, tmp_path):
    sync_calls: list[bool] = []

    def fake_sync(*, force: bool = False, user_root=None, **_kw):
        sync_calls.append(force)
        return _fake_manifest("magazine_issue", "the_record")

    monkeypatch.setattr(catalog, "sync_catalog", fake_sync)
    entry, err = catalog.resolve_remote_entry("magazine_issue", user_root=tmp_path)
    assert err is None
    assert entry is not None and entry.id == "magazine_issue"
    assert sync_calls == [False]


def test_case15_zero_key_template_resolution_syncs_and_installs_remote_slug(monkeypatch, tmp_path):
    monkeypatch.setenv("AUTOCLIP_DATA_DIR", str(tmp_path))
    installed: list[str] = []

    monkeypatch.setattr(catalog, "sync_catalog", lambda **_kw: _fake_manifest("magazine_issue"))

    def fake_install(slug: str, **_kw):
        installed.append(slug)

    monkeypatch.setattr(catalog, "install_remote_template", fake_install)
    from backend.services.studio.templates import registry as template_registry

    monkeypatch.setattr(
        template_registry,
        "is_valid_style",
        lambda slug: slug in installed,
    )
    resolved = zero_key_pipeline._resolve_zero_key_template(
        "magazine_issue",
        aspect="portrait",
        audience_language="en",
    )
    assert resolved == "magazine_issue"
    assert installed == ["magazine_issue"]


def test_case15_offline_sync_error_is_distinct_and_actionable(monkeypatch, tmp_path):
    monkeypatch.setenv("AUTOCLIP_DATA_DIR", str(tmp_path))

    def fail_sync(**_kw):
        raise TemplateCatalogError("无法连接模板目录，请稍后重试")

    monkeypatch.setattr(catalog, "sync_catalog", fail_sync)
    with pytest.raises(ValueError, match="远程模板目录同步失败"):
        zero_key_pipeline._resolve_zero_key_template(
            "magazine_issue",
            aspect="portrait",
            audience_language="en",
        )


def test_case15_unknown_slug_after_sync_lists_builtin_templates(monkeypatch, tmp_path):
    monkeypatch.setenv("AUTOCLIP_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(catalog, "sync_catalog", lambda **_kw: _fake_manifest("magazine_issue"))

    with pytest.raises(ValueError, match="editorial_landscape"):
        zero_key_pipeline._resolve_zero_key_template(
            "nonexistent_slug_xyz",
            aspect="portrait",
            audience_language="en",
        )


# ---------------------------------------------------------------------------
# English polish regressions (editorial CLIP label, street balance, landscape sentence split)
# ---------------------------------------------------------------------------

def test_english_landscape_two_sentences_do_not_glue_without_punctuation():
    """Exact Karpathy 25.0s SRT repro: must NEVER produce 'todayThe', must split or keep '? '."""
    cues = [
        {
            "start": 0.0,
            "end": 3.2,
            "text": "Why don't you do it today? The reason you don't do it",
        }
    ]
    fill = overlay_fill.build_fill(
        {
            "template": "editorial_landscape",
            "audience_language": "en",
            "source_language": "en",
            "captions_enabled": True,
            "cues": cues,
            "title_lines": ["Demo"],
        },
        duration=3.2,
        fps=30,
        template="editorial_landscape",
        scenes=[Scene(id="s1", label="s1", start=0.0, end=3.2)],
        subtitle_mode="single",
    )
    moments = fill.get("moments") or []
    assert len(moments) == 2, f"expected 2 clean screens for 2 sentences: {moments}"
    s0 = "".join(seg.get("s", "") for seg in (moments[0].get("zh") or [])).strip()
    s1 = "".join(seg.get("s", "") for seg in (moments[1].get("zh") or [])).strip()
    assert s0 == "Why don't you do it today?"
    assert s1 == "The reason you don't do it"

    # Even on an ultra-short cue (0.9s) where both pieces stay in one moment, '?' is preserved
    # and template.js joinSegments inserts a space so 'todayThe' can never occur.
    short_fill = overlay_fill.build_fill(
        {
            "template": "editorial_landscape",
            "audience_language": "en",
            "source_language": "en",
            "captions_enabled": True,
            "cues": [{"start": 0.0, "end": 0.9, "text": "Why don't you do it today? The reason you don't do it"}],
            "title_lines": ["Demo"],
        },
        duration=0.9,
        fps=30,
        template="editorial_landscape",
        scenes=[Scene(id="s1", label="s1", start=0.0, end=0.9)],
        subtitle_mode="single",
    )
    joined_short = " ".join(
        seg.get("s", "") for m in (short_fill.get("moments") or []) for seg in (m.get("zh") or [])
    )
    assert "today?" in joined_short
    assert "todayThe" not in joined_short


def test_editorial_landscape_template_js_joins_latin_segments_with_space():
    js = Path("backend/assets/templates/editorial_landscape/template.js").read_text(encoding="utf-8")
    assert "function joinSegments(" in js
    assert '.join("")' not in js


def test_street_style_css_enables_balanced_wrapping():
    css = Path("backend/assets/templates/street/style.css").read_text(encoding="utf-8")
    assert "text-wrap: balance;" in css


def test_editorial_template_js_uses_clip_prefix_for_english():
    js = Path("backend/assets/templates/editorial/template.js").read_text(encoding="utf-8")
    assert '"CLIP "' in js and '"原片 "' in js
