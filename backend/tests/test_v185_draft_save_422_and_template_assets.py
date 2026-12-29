"""Regression tests for v1.8.5 draft save 422 resilience and template preview asset headers."""
from __future__ import annotations

import pytest
from fastapi import HTTPException

from backend.api.v1.studio_routes import editor_export, templates as templates_route
from backend.services.studio.models import sanitize_draft_dict


def _base_draft(**overrides):
    draft = {
        "id": "draft_1",
        "title": "Test Clip",
        "hook": "Hello",
        "scenes": [
            {
                "id": "s1",
                "label": "Scene 1",
                "start": 0.0,
                "end": 12.0,
                "evidence": "evidence",
                "crop_x": 0.5,
                "crop_track": [{"start": 0.0, "crop_x": 0.5, "mode": "crop", "ease": 0.0}],
            }
        ],
        "aspect": "portrait",
        "layout": "crop",
        "revision": 1,
    }
    draft.update(overrides)
    return draft


def test_editor_draft_save_tolerates_persisted_metadata_extras_and_llm_length_drift():
    noisy = _base_draft(
        score=0.92,
        reason="rescreen high signal",
        ending_review_required=True,
        hook="H" * 160,
        scenes=[
            {
                "id": "s1",
                "label": "L" * 150,
                "start": 0.0,
                "end": 10.0,
                "evidence": "E" * 1200,
                "caption_end": 9.8,
                "extra_scene_meta": "ignored",
                "crop_x": 0.4,
                "crop_track": [
                    {"start": 0.0, "crop_x": 0.4, "mode": "crop", "ease": 0.0, "confidence": 0.99}
                ],
            }
        ],
        packaging={
            "version": 2,
            "template": "editorial",
            "audience_language": "en",
            "source_language": "en",
            "title_lines": ["A" * 55, "B" * 48],
            "kicker": "K" * 24,
            "deck": "D" * 100,
            "issue": "I" * 100,
            "extra_pkg_flag": True,
            "cues": [
                {
                    "start": 0.0,
                    "end": 2.0,
                    "text": "T" * 650,
                    "emphasis": "E" * 40,
                    "speaker": "S" * 50,
                    "source_id": "legacy-cue-1",
                    "manually_edited": True,
                }
            ],
        },
    )

    draft = editor_export._validate_editor_draft_payload(noisy)
    assert draft.id == "draft_1"
    assert len(draft.hook) == 120
    assert len(draft.scenes[0].label) == 120
    assert len(draft.scenes[0].evidence) == 1000
    assert draft.packaging is not None
    assert all(len(line) <= 40 for line in draft.packaging.title_lines)
    assert len(draft.packaging.kicker) == 16
    assert len(draft.packaging.cues[0].text) == 600


def test_editor_draft_save_allows_already_persisted_remote_template_when_offline(monkeypatch):
    from backend.services.studio.templates import catalog

    monkeypatch.setattr(catalog, "get_remote_entry", lambda _slug, **_kw: None)

    payload = _base_draft(html_template="undertone_16x9")
    # Matches persisted stored_draft -> succeeds offline without 422
    saved = editor_export._validate_editor_draft_payload(
        payload,
        stored_draft={"id": "draft_1", "html_template": "undertone_16x9"},
    )
    assert saved.html_template == "undertone_16x9"

    # Unrelated unknown slug NOT matching stored_draft -> still rejected with 422
    with pytest.raises(HTTPException) as exc:
        editor_export._validate_editor_draft_payload(
            _base_draft(html_template="nonexistent_tpl"),
            stored_draft={"id": "draft_1", "html_template": "editorial"},
        )
    assert exc.value.status_code == 422


def test_editor_draft_save_still_rejects_genuinely_invalid_payloads():
    with pytest.raises(HTTPException) as empty_title:
        editor_export._validate_editor_draft_payload(_base_draft(title="   "))
    assert empty_title.value.status_code == 422

    with pytest.raises(HTTPException) as empty_scenes:
        editor_export._validate_editor_draft_payload(_base_draft(scenes=[]))
    assert empty_scenes.value.status_code == 422

    with pytest.raises(HTTPException) as bad_crop:
        editor_export._validate_editor_draft_payload(_base_draft(crop_x=1.8))
    assert bad_crop.value.status_code == 422


def test_template_preview_asset_returns_range_and_cache_headers(monkeypatch, tmp_path):
    from backend.services.studio.templates import catalog

    mp4 = tmp_path / "preview.mp4"
    mp4.write_bytes(b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 32)
    monkeypatch.setattr(catalog, "resolve_or_fetch_preview_asset", lambda _tid, _fn: mp4)

    resp = templates_route.template_preview_asset("highlight_note", "preview.mp4")
    assert resp.media_type == "video/mp4"
    assert resp.headers.get("accept-ranges") == "bytes"
    assert "max-age=" in (resp.headers.get("cache-control") or "")
    # Sanity check sanitize_draft_dict passes through non-dict safely
    assert sanitize_draft_dict("raw") == "raw"
