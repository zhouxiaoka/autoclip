"""Atomic, privacy-safe shard cache and interrupted-window replay regressions."""
from __future__ import annotations

import pytest

from backend.pipeline import shard_cache


def _key(**overrides):
    value = {
        "engine": "fixture",
        "engine_version": 1,
        "source": {"srt": "private subtitle source"},
        "prompt": "private prompt",
        "payload": {"rows": "private payload"},
        "window": {"index": 0, "first_row": 0, "last_row": 1, "content_hash": "abc"},
        "route": {
            "provider": "dashscope",
            "model": "qwen-plus",
            "endpoint_hash": "endpoint-digest",
        },
    }
    value.update(overrides)
    return shard_cache.make_key(**value)


def _validate(value):
    if not isinstance(value, dict) or value.get("ok") is not True:
        raise ValueError("invalid fixture result")
    return value


def test_atomic_store_retries_windows_permission_error_and_round_trips(tmp_path, monkeypatch):
    key = _key()
    real_replace = shard_cache.os.replace
    attempts = {"n": 0}

    def flaky_replace(source, target):
        attempts["n"] += 1
        if attempts["n"] < 3:
            raise PermissionError("temporary Windows lock")
        return real_replace(source, target)

    monkeypatch.setattr(shard_cache.os, "replace", flaky_replace)
    monkeypatch.setattr(shard_cache.time, "sleep", lambda _seconds: None)
    assert shard_cache.store(
        tmp_path,
        key,
        {"ok": True, "items": [1, 2, 3]},
        validate=_validate,
    )
    assert attempts["n"] == 3
    assert shard_cache.load(tmp_path, key, validate=_validate) == {
        "ok": True,
        "items": [1, 2, 3],
    }


def test_cache_persists_only_hashes_not_secrets_source_headers_or_paths(tmp_path):
    key = _key()
    assert shard_cache.store(tmp_path, key, {"ok": True}, validate=_validate)
    target = shard_cache.cache_path(tmp_path, key)
    text = target.read_text(encoding="utf-8")
    assert "sk-private" not in text
    assert "Authorization" not in text
    assert "private subtitle source" not in text
    assert "private prompt" not in text
    assert "private payload" not in text
    assert str(tmp_path) not in text
    assert '"base_url"' not in text
    assert '"source_text"' not in text


def test_invalid_result_is_not_published_and_corrupt_cache_is_a_miss(tmp_path):
    key = _key()
    assert shard_cache.store(tmp_path, key, {"ok": False}, validate=_validate) is False
    assert shard_cache.load(tmp_path, key, validate=_validate) is None

    assert shard_cache.store(tmp_path, key, {"ok": True}, validate=_validate)
    target = shard_cache.cache_path(tmp_path, key)
    target.write_text("{broken", encoding="utf-8")
    assert shard_cache.load(tmp_path, key, validate=_validate) is None


def test_model_prompt_source_and_engine_changes_invalidate_key(tmp_path):
    base = _key()
    assert shard_cache.store(tmp_path, base, {"ok": True}, validate=_validate)
    variants = [
        _key(route={"provider": "openai", "model": "gpt-test", "endpoint_hash": "endpoint-digest"}),
        _key(prompt="changed prompt"),
        _key(source={"srt": "changed subtitle source"}),
        _key(engine_version=2),
    ]
    assert all(shard_cache.load(tmp_path, variant, validate=_validate) is None for variant in variants)


def test_clear_analysis_shards_keeps_stamp_and_external_subtitle(tmp_path):
    metadata = tmp_path / "metadata"
    metadata.mkdir()
    stamp = metadata / "pipeline_stamp.json"
    stamp.write_text('{"source":{}}', encoding="utf-8")
    attached = tmp_path / "input.srt"
    attached.write_text("1\n00:00:00,000 --> 00:00:01,000\nkeep\n", encoding="utf-8")
    key = _key()
    assert shard_cache.store(metadata, key, {"ok": True}, validate=_validate)

    shard_cache.clear_analysis_shards(metadata)
    assert not (metadata / shard_cache.CACHE_DIR_NAME).exists()
    assert stamp.is_file()
    assert attached.is_file()


def test_clip_windows_resume_after_failure_without_replaying_completed_windows(tmp_path, monkeypatch):
    from backend.pipeline import clip_finder

    entries = [
        {
            "start_time": f"00:00:{index * 10:02d},000",
            "end_time": f"00:00:{index * 10 + 9:02d},000",
            "text": f"完整句子 {index}。",
        }
        for index in range(4)
    ]
    monkeypatch.setattr(clip_finder, "windows", lambda rows, size: [(0, 1), (2, 3)])
    calls = []

    def call(prompt, payload):
        calls.append(payload)
        return {"clips": []}

    with pytest.raises(clip_finder.ClipFinderError):
        clip_finder.find_clips(
            entries,
            call,
            threshold=0.5,
            metadata_dir=tmp_path,
            window=clip_finder.CLOUD_WINDOW,
        )
    assert len(calls) == 2

    with pytest.raises(clip_finder.ClipFinderError):
        clip_finder.find_clips(
            entries,
            call,
            threshold=0.5,
            metadata_dir=tmp_path,
            window=clip_finder.CLOUD_WINDOW,
        )
    assert len(calls) == 2


def test_step2_success_is_cached_only_after_final_validation(tmp_path):
    import json

    from backend.tests.test_recent_feedback import prepared_extractor, topic

    extractor = prepared_extractor(tmp_path)
    calls = []

    def call(*_args, **_kwargs):
        calls.append(1)
        return json.dumps([topic()])

    extractor.llm_client.call_with_retry = call
    outline = [dict(title='current', chunk_index=0)]
    first = extractor.extract_timeline(outline)
    second = extractor.extract_timeline(outline)
    assert first and second == first
    assert len(calls) == 1
