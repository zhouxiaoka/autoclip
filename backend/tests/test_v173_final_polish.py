"""Regression tests for v1.7.3 final pre-RC polish (B9, B3, #1005, D#1004, vision hardening)."""
from __future__ import annotations

import json
import os
from pathlib import Path
from urllib.parse import unquote

import pytest

from backend.api.v1.studio_routes.editor_export import _export_download_headers
from backend.core.failure_codes import UserFacingError
from backend.core.model_catalog import is_non_chat_model
from backend.services import ai_model_settings as ai
from backend.services.studio import import_queue, legacy_migration, store
from backend.services.studio.jobs_parts import content_analysis


def test_b9_initialize_marker_atomic_and_retries_permission_error(tmp_path: Path, monkeypatch):
    ledger = tmp_path / "queue.sqlite3"
    marker = import_queue.initialized_marker(ledger)
    calls = {"replace": 0}
    real_replace = os.replace

    def flaky_replace(src, dst):
        calls["replace"] += 1
        if calls["replace"] < 3:
            raise PermissionError("simulated Windows Defender handle lock")
        return real_replace(src, dst)

    monkeypatch.setattr(import_queue.os, "replace", flaky_replace)
    monkeypatch.setattr(import_queue.time, "sleep", lambda _d: None)

    import_queue._initialize_marker(ledger)

    assert calls["replace"] == 3
    assert marker.read_bytes() == import_queue._INITIALIZED
    # No leftover temp files in directory
    assert [p.name for p in tmp_path.iterdir()] == [marker.name]

    # Corrupt existing marker still raises QueueCorrupt
    marker.write_bytes(b"corrupt")
    with pytest.raises(import_queue.QueueCorrupt):
        import_queue._initialize_marker(ledger)


def test_b3_ensure_legacy_migrated_skips_write_lock_for_ready_studio_project(tmp_path: Path, monkeypatch):
    project_id = "proj-ready-b3"
    meta_dir = tmp_path / project_id / "metadata"
    meta_dir.mkdir(parents=True)
    native_data = {
        "schema_version": 2,
        "drafts": [{"id": "d1", "origin": "auto-content"}],
        "events": [],
        "output_variants": [{"id": "v1", "status": "running", "instance": store.INSTANCE}],
        "jobs": [{"job_id": "j1", "status": "running", "instance": store.INSTANCE}],
        "analysis": {"status": "completed"},
        "generation": {"status": "rendering", "auto_start": True},
        "legacy_migrated_at": "2026-12-10T00:00:00Z",
    }
    (meta_dir / "studio.json").write_text(json.dumps(native_data), encoding="utf-8")
    monkeypatch.setattr(store, "get_projects_directory", lambda: tmp_path)
    monkeypatch.setattr(store, "has_pending_receipts", lambda _pid: False)
    monkeypatch.setattr(store, "interrupted_run", lambda _data: False)

    def _boom_recover(_pid):
        raise AssertionError("store.recover() must not acquire write lock on fast path")

    monkeypatch.setattr(store, "recover", _boom_recover)

    # Even while project_lock is held by an active worker, read_unlocked_snapshot succeeds lock-free
    result = legacy_migration.ensure_legacy_migrated(project_id, db=None)
    assert result["legacy_migrated_at"] == "2026-12-10T00:00:00Z"

    # When a completed job has variant_links pointing to a still-running variant, recover() MUST run
    stale_link_data = {
        **native_data,
        "jobs": [{"job_id": "j1", "status": "completed", "variant_links": ["v1"], "instance": store.INSTANCE}],
    }
    (meta_dir / "studio.json").write_text(json.dumps(stale_link_data), encoding="utf-8")
    called = {"recover": 0}

    def _ok_recover(_pid):
        called["recover"] += 1
        return stale_link_data

    monkeypatch.setattr(store, "recover", _ok_recover)
    legacy_migration.ensure_legacy_migrated(project_id, db=None)
    assert called["recover"] == 1


def test_gh1005_apply_strategy_respects_explicit_aspect_override():
    base_draft = {
        "id": "d1",
        "title": "Landscape Demo",
        "scenes": [{"id": "s1", "label": "S1", "start": 0.0, "end": 12.0}],
        "aspect": "landscape",
        "layout": "fit",
    }
    # Explicit landscape override must not be overwritten to portrait by douyin strategy
    overridden = content_analysis._apply_strategy(
        base_draft,
        "douyin",
        aspect_override="landscape",
    )
    assert overridden.aspect == "landscape"
    assert overridden.layout == "fit"

    # Without explicit override, platform strategy default (portrait) still applies
    defaulted = content_analysis._apply_strategy(base_draft, "douyin")
    assert defaulted.aspect == "portrait"


def test_d1004_export_download_headers_sanitizes_multilingual_titles_with_rfc5987():
    headers_zh = _export_download_headers('深度访谈：AI 编程的<未来>?/2026*精选', "abcdef1234567890")
    cd_zh = headers_zh["Content-Disposition"]
    assert cd_zh.startswith('attachment; filename="')
    assert 'filename="AI_2026_abcdef12.mp4"' in cd_zh
    assert "filename*=UTF-8''" in cd_zh
    utf8_part = cd_zh.split("filename*=UTF-8''", 1)[1]
    decoded = unquote(utf8_part)
    assert decoded == "深度访谈：AI 编程的未来2026精选_abcdef12.mp4"
    for bad in '<>:"/\\|?*':
        assert bad not in decoded

    headers_ru = _export_download_headers("Лучшие моменты: выпуск #1", "98765432fedcba")
    cd_ru = headers_ru["Content-Disposition"]
    assert 'filename="1_98765432.mp4"' in cd_ru
    assert unquote(cd_ru.split("filename*=UTF-8''", 1)[1]) == "Лучшие моменты выпуск #1_98765432.mp4"

    headers_empty = _export_download_headers('***???:::', "12345678abcdef")
    assert 'filename="clip_12345678.mp4"' in headers_empty["Content-Disposition"]


def test_vision_config_rejects_non_chat_models():
    assert is_non_chat_model("gpt-image-1") is True
    assert is_non_chat_model("whisper-1") is True
    assert is_non_chat_model("qwen-audio-asr") is True
    assert is_non_chat_model("text-embedding-3-small") is True
    assert is_non_chat_model("gpt-4o-mini") is False

    settings = ai.ModelSettings(
        connections=[
            ai.Connection(
                id="c1",
                provider="openai",
                name="OpenAI",
                api_key="sk-test",
                base_url="https://api.openai.com/v1",
            )
        ],
        analysis=ai.Assignment(connection_id="c1", model="gpt-4o-mini", capability="multimodal"),
        vision=ai.Assignment(connection_id="c1", model="gpt-image-1", capability="multimodal"),
    )
    assert ai.capability(settings, settings.vision) is None
    assert ai.sees_images(settings, settings.vision) is False

    asr_assignment = ai.Assignment(connection_id="c1", model="whisper-1", capability="multimodal")
    assert ai.sees_images(settings, asr_assignment) is False


def test_vision_runtime_fallback_handles_400_and_dirty_json_while_preserving_auth_errors(tmp_path: Path):
    video = tmp_path / "input.mp4"
    video.write_bytes(b"fake")
    (tmp_path / "input.srt").write_text("1\n00:00:00,000 --> 00:00:02,000\nhello\n", encoding="utf-8")
    auto_plan = {"analysis_preferences": {"analysis_mode": "auto"}}

    # 400 vision_unsupported, dirty JSON, and JSONDecodeError must gracefully degrade to subtitle
    assert content_analysis._can_fallback_visual_to_subtitle(
        UserFacingError("模型不支持图片输入", code="vision_unsupported"), video, auto_plan
    ) is True
    assert content_analysis._can_fallback_visual_to_subtitle(
        json.JSONDecodeError("Expecting value", "", 0), video, auto_plan
    ) is True
    assert content_analysis._can_fallback_visual_to_subtitle(
        ValueError("Empty JSON response"), video, auto_plan
    ) is True

    # Auth/quota errors, valid empty visual results (`timeline_empty`), and bare silent-video ValueError must NOT be masked
    assert content_analysis._can_fallback_visual_to_subtitle(
        UserFacingError("API Key 无效", code="invalid_key"), video, auto_plan
    ) is False
    assert content_analysis._can_fallback_visual_to_subtitle(
        UserFacingError("没有找到可用镜头", code="timeline_empty"), video, auto_plan
    ) is False
    assert content_analysis._can_fallback_visual_to_subtitle(
        ValueError("没有找到可用镜头"), video, auto_plan
    ) is False
