"""Atomic, privacy-safe shard cache and interrupted-window replay regressions."""
from __future__ import annotations

import pytest
from types import SimpleNamespace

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


def test_step2_shard_cache_reuses_validated_pre_refinement_result(tmp_path):
    import json

    from backend.tests.test_recent_feedback import prepared_extractor, topic

    extractor = prepared_extractor(tmp_path)
    calls = []

    def call(_prompt, input_data, **_kwargs):
        calls.append(1)
        if "00:00:30,000 -->" in input_data["srt_text"]:
            return json.dumps([topic(start=30, end=60)])
        return json.dumps([topic()])

    extractor.llm_client.call_with_retry = call
    outline = [dict(title='current', chunk_index=0)]
    first = extractor.extract_timeline(outline)
    second = extractor.extract_timeline(outline)
    assert first and second == first
    assert len(calls) == 1


def test_step2_persists_before_global_refinement_failure(tmp_path, monkeypatch):
    import json

    from backend.pipeline import quality
    from backend.pipeline.failures import PipelineFailure
    from backend.tests.test_recent_feedback import prepared_extractor, topic

    extractor = prepared_extractor(tmp_path)
    calls = []

    def call(*_args, **_kwargs):
        calls.append(1)
        return json.dumps([topic()])

    def fail_refinement(*_args, **_kwargs):
        raise RuntimeError("refinement fixture failure")

    extractor.llm_client.call_with_retry = call
    monkeypatch.setattr(quality, "refine_timeline", fail_refinement)
    outline = [dict(title='current', chunk_index=0)]
    with pytest.raises(PipelineFailure):
        extractor.extract_timeline(outline)

    for cached in extractor.llm_raw_output_dir.glob("chunk_*.txt"):
        cached.unlink()
    with pytest.raises(PipelineFailure):
        extractor.extract_timeline(outline)
    assert len(calls) == 1


def test_step2_refines_the_mixed_cache_and_model_chunks_once(tmp_path, monkeypatch):
    import json

    from backend.pipeline import quality
    from backend.tests.test_recent_feedback import cue, prepared_extractor, topic

    extractor = prepared_extractor(tmp_path)
    (extractor.srt_chunks_dir / "chunk_1.json").write_text(
        json.dumps([dict(cue(30, 60), index=2)]),
        encoding="utf-8",
    )
    calls = []

    def call(_prompt, input_data, **_kwargs):
        calls.append(1)
        if "00:00:30,000 -->" in input_data["srt_text"]:
            return json.dumps([topic(start=30, end=60)])
        return json.dumps([topic()])

    extractor.llm_client.call_with_retry = call
    real_refinement = quality.refine_timeline
    refinements = []

    def counted_refinement(*args, **kwargs):
        refinements.append(1)
        return real_refinement(*args, **kwargs)

    monkeypatch.setattr(quality, "refine_timeline", counted_refinement)
    outlines = [
        dict(title='first', chunk_index=0),
        dict(title='second', chunk_index=1),
    ]
    first = extractor.extract_timeline(outlines)
    assert first
    assert len(calls) == 2
    assert len(refinements) == 1

    second = extractor.extract_timeline(outlines)
    assert second == first
    assert len(calls) == 2
    assert len(refinements) == 2


def test_step2_rejects_shell_timeline_cache_and_recomputes(tmp_path, monkeypatch):
    import json

    from backend.pipeline import shard_cache
    from backend.tests.test_recent_feedback import prepared_extractor, topic

    extractor = prepared_extractor(tmp_path)
    calls = []

    def malformed_load(_metadata_dir, _key, *, validate=None):
        with pytest.raises(ValueError):
            validate([{}])
        return None

    def call(*_args, **_kwargs):
        calls.append(1)
        return json.dumps([topic()])

    monkeypatch.setattr(shard_cache, "load", malformed_load)
    extractor.llm_client.call_with_retry = call
    result = extractor.extract_timeline([dict(title='current', chunk_index=0)])
    assert result
    assert calls == [1]


def test_step2_partial_split_does_not_publish_a_root_cache_hit(tmp_path):
    import json

    from backend.tests.test_step1_step2_timeout_split import _http_error, _make_step2_fixture

    extractor, outlines = _make_step2_fixture(tmp_path, entry_count=16)
    right_calls = {'count': 0}

    def call(_prompt, input_data=None, **_kwargs):
        srt_text = (input_data or {}).get("srt_text", "")
        if len(srt_text) >= 1200:
            raise _http_error(413, "context_length_exceeded")
        if "第1句" in srt_text:
            return json.dumps([{
                "outline": "left survives",
                "start_time": "00:00:00,000",
                "end_time": "00:00:50,000",
                "content": ["left"],
            }], ensure_ascii=False)
        right_calls['count'] += 1
        if right_calls['count'] == 1:
            raise TimeoutError("right half timed out")
        return json.dumps([{
            "outline": "right recovers",
            "start_time": "00:01:30,000",
            "end_time": "00:02:30,000",
            "content": ["right"],
        }], ensure_ascii=False)

    extractor.llm_client.call_with_retry = call
    first = extractor.extract_timeline(outlines)
    assert [item["outline"] for item in first] == ["left survives"]

    second = extractor.extract_timeline(outlines)
    assert [item["outline"] for item in second] == ["left survives", "right recovers"]
    assert right_calls['count'] == 2


def _timeline_item():
    return {
        "id": "1",
        "chunk_index": 0,
        "outline": "fixture topic",
        "content": "fixture content",
        "start_time": "00:00:00,000",
        "end_time": "00:00:30,000",
    }


def test_step3_fallback_scores_are_retried_and_only_valid_scores_are_cached(tmp_path):
    from backend.pipeline.scoring_backend import LLMScoringBackend
    from backend.pipeline.step3_scoring import ClipScorer

    backend = LLMScoringBackend(SimpleNamespace(), "fixture scoring")
    calls = []

    def fail(_clips):
        calls.append("failed")
        raise RuntimeError("fixture backend failure")

    backend.score = fail
    scorer = ClipScorer(metadata_dir=tmp_path, scoring_backend=backend)
    first = scorer.score_clips([_timeline_item()])
    assert first[0]["score_source"] == "fallback"

    def recovered(clips):
        calls.append("recovered")
        return [{
            "id": clips[0]["id"],
            "outline": clips[0]["outline"],
            "final_score": 0.93,
            "recommend_reason": "complete",
        }]

    backend.score = recovered
    second = scorer.score_clips([_timeline_item()])
    assert second[0]["final_score"] == 0.93
    assert second[0]["score_source"] == "llm"
    assert calls == ["failed", "recovered"]

    third = scorer.score_clips([_timeline_item()])
    assert third == second
    assert calls == ["failed", "recovered"]


def test_step3_skips_identityless_or_unstable_custom_backends(tmp_path):
    from backend.pipeline.step3_scoring import ClipScorer

    class CustomBackend:
        def __init__(self):
            self.calls = 0

        def score(self, clips):
            self.calls += 1
            return [{
                "id": clips[0]["id"],
                "outline": clips[0]["outline"],
                "final_score": 0.8,
                "recommend_reason": "backend",
            }]

    class BrokenIdentity(CustomBackend):
        def shard_cache_identity(self):
            raise RuntimeError("unstable identity")

    identityless = CustomBackend()
    scorer = ClipScorer(metadata_dir=tmp_path, scoring_backend=identityless)
    scorer.score_clips([_timeline_item()])
    scorer.score_clips([_timeline_item()])
    assert identityless.calls == 2

    broken = BrokenIdentity()
    scorer = ClipScorer(metadata_dir=tmp_path, scoring_backend=broken)
    assert scorer.score_clips([_timeline_item()])[0]["final_score"] == 0.8
    assert scorer.score_clips([_timeline_item()])[0]["final_score"] == 0.8
    assert broken.calls == 2


def test_step3_without_metadata_still_scores_chunks(tmp_path):
    from backend.pipeline.step3_scoring import ClipScorer

    class CustomBackend:
        def __init__(self):
            self.calls = 0

        def score(self, clips):
            self.calls += 1
            return [{
                "id": clips[0]["id"],
                "outline": clips[0]["outline"],
                "final_score": 0.7,
                "recommend_reason": "metadata is optional",
            }]

    backend = CustomBackend()
    scorer = ClipScorer(metadata_dir=None, scoring_backend=backend)
    result = scorer.score_clips([_timeline_item()])
    assert result[0]["final_score"] == 0.7
    assert backend.calls == 1
    assert not list(tmp_path.rglob(shard_cache.CACHE_DIR_NAME))


def test_step3_preserves_llm_backend_subclass_score_override(tmp_path):
    import json

    from backend.pipeline.scoring_backend import LLMScoringBackend
    from backend.pipeline.step3_scoring import ClipScorer

    class OverrideBackend(LLMScoringBackend):
        def __init__(self):
            super().__init__(SimpleNamespace(), "base prompt")
            self.calls = 0

        def score(self, clips):
            self.calls += 1
            return [{
                "id": clips[0]["id"],
                "outline": clips[0]["outline"],
                "final_score": 0.88,
                "recommend_reason": "subclass override",
            }]

    backend = OverrideBackend()
    backend.client.call_with_retry = lambda *_args, **_kwargs: json.dumps(
        [{"id": "1", "outline": "fixture topic", "final_score": 0.1}]
    )
    backend.client.parse_json_response = json.loads
    result = ClipScorer(metadata_dir=tmp_path, scoring_backend=backend).score_clips(
        [_timeline_item()]
    )
    assert result[0]["final_score"] == 0.88
    assert backend.calls == 1


def test_step3_cache_identity_uses_the_backend_prompt(tmp_path):
    import json

    from backend.pipeline.scoring_backend import LLMScoringBackend
    from backend.pipeline.step3_scoring import ClipScorer

    class Client:
        def __init__(self, score):
            self.score = score
            self.calls = []

        def call_with_retry(self, prompt, clips):
            self.calls.append((prompt, clips))
            return json.dumps([{
                "id": clips[0]["id"],
                "outline": clips[0]["outline"],
                "final_score": self.score,
                "recommend_reason": "prompt-specific",
            }])

        @staticmethod
        def parse_json_response(value):
            return json.loads(value)

    first_client = Client(0.21)
    second_client = Client(0.79)
    first = ClipScorer(
        metadata_dir=tmp_path,
        scoring_backend=LLMScoringBackend(first_client, "first prompt"),
    ).score_clips([_timeline_item()])
    second = ClipScorer(
        metadata_dir=tmp_path,
        scoring_backend=LLMScoringBackend(second_client, "different prompt"),
    ).score_clips([_timeline_item()])

    assert first[0]["final_score"] == 0.21
    assert second[0]["final_score"] == 0.79
    assert len(first_client.calls) == len(second_client.calls) == 1


def test_step3_incomplete_cached_scores_are_a_miss(tmp_path, monkeypatch):
    import json

    from backend.pipeline.scoring_backend import LLMScoringBackend
    from backend.pipeline.step3_scoring import ClipScorer

    class Client:
        calls = 0

        def call_with_retry(self, _prompt, clips):
            self.calls += 1
            return json.dumps([{
                "id": clips[0]["id"],
                "outline": clips[0]["outline"],
                "final_score": 0.91,
                "recommend_reason": "recomputed",
            }])

        @staticmethod
        def parse_json_response(value):
            return json.loads(value)

    def malformed_load(_metadata_dir, _key, *, validate=None):
        with pytest.raises(ValueError):
            validate([{}])
        return None

    monkeypatch.setattr(shard_cache, "load", malformed_load)
    client = Client()
    result = ClipScorer(
        metadata_dir=tmp_path,
        scoring_backend=LLMScoringBackend(client, "prompt"),
    ).score_clips([_timeline_item()])
    assert result[0]["final_score"] == 0.91
    assert client.calls == 1


def test_step4_cache_key_ignores_worker_mutated_generated_title(tmp_path):
    import json

    from backend.pipeline.step4_title import TitleGenerator

    calls = []

    class FakeClient:
        def call_with_retry(self, _prompt, _clips):
            calls.append(1)
            return json.dumps({"1": "generated"})

        @staticmethod
        def parse_json_response(value):
            return json.loads(value)

    generator = object.__new__(TitleGenerator)
    generator.metadata_dir = tmp_path
    generator.llm_raw_output_dir = tmp_path / "step4_llm_raw_output"
    generator.title_prompt = "fixture title prompt"
    generator.llm_client = FakeClient()

    first_input = [{
        "id": "1",
        "chunk_index": 0,
        "outline": "outline",
        "content": "content",
        "recommend_reason": "reason",
        "generated_title": "old mutated value",
    }]
    first = generator.generate_titles(first_input)
    assert first[0]["generated_title"] == "generated"

    second_input = [{
        "id": "1",
        "chunk_index": 0,
        "outline": "outline",
        "content": "content",
        "recommend_reason": "reason",
        "generated_title": "different retry value",
    }]
    second = generator.generate_titles(second_input)
    assert second[0]["generated_title"] == "generated"
    assert len(calls) == 1


@pytest.mark.parametrize("invalid_titles", [{"1": 123}, {}])
def test_step4_rejects_invalid_title_maps_as_cache_misses(tmp_path, invalid_titles):
    import json

    from backend.pipeline.step4_title import TitleGenerator

    responses = [json.dumps(invalid_titles), json.dumps({"1": "valid title"})]
    calls = []

    class FakeClient:
        def call_with_retry(self, _prompt, _clips):
            calls.append(1)
            return responses[len(calls) - 1]

        @staticmethod
        def parse_json_response(value):
            return json.loads(value)

    generator = object.__new__(TitleGenerator)
    generator.metadata_dir = tmp_path
    generator.llm_raw_output_dir = tmp_path / "step4_llm_raw_output"
    generator.title_prompt = "fixture title prompt"
    generator.llm_client = FakeClient()
    clip = [{
        "id": "1",
        "chunk_index": 0,
        "outline": "fallback outline",
        "content": "content",
        "recommend_reason": "reason",
    }]

    first = generator.generate_titles([dict(item) for item in clip])
    assert first[0]["generated_title"] == "fallback outline"
    second = generator.generate_titles([dict(item) for item in clip])
    assert second[0]["generated_title"] == "valid title"
    assert len(calls) == 2


def test_store_failures_never_escape_or_publish_partial_results(tmp_path, monkeypatch):
    key = _key()
    metadata_file = tmp_path / "metadata-file"
    metadata_file.write_text("keep", encoding="utf-8")
    assert shard_cache.store(metadata_file, key, {"ok": True}, validate=_validate) is False
    assert metadata_file.read_text(encoding="utf-8") == "keep"

    real_dumps = shard_cache.json.dumps

    def fail_envelope(value, *args, **kwargs):
        if isinstance(value, dict) and "generation" in value:
            raise TypeError("unserializable result")
        return real_dumps(value, *args, **kwargs)

    monkeypatch.setattr(shard_cache.json, "dumps", fail_envelope)
    assert shard_cache.store(tmp_path, key, {"ok": True}, validate=_validate) is False


def test_fresh_generation_ignores_surviving_shards_after_delete_failure(tmp_path, monkeypatch):
    metadata = tmp_path / "metadata"
    metadata.mkdir()
    key = _key()
    assert shard_cache.store(metadata, key, {"ok": True}, validate=_validate)
    old_path = shard_cache.cache_path(metadata, key)
    assert old_path.is_file()

    real_unlink = shard_cache.Path.unlink

    def locked_unlink(path, *args, **kwargs):
        if shard_cache.CACHE_DIR_NAME in path.parts:
            raise PermissionError("temporary Windows shard lock")
        return real_unlink(path, *args, **kwargs)

    monkeypatch.setattr(shard_cache.Path, "unlink", locked_unlink)
    shard_cache.clear_analysis_shards(metadata)
    assert old_path.is_file()
    assert shard_cache.load(metadata, key, validate=_validate) is None


def test_fresh_generation_recovers_after_marker_write_failure(tmp_path, monkeypatch):
    metadata = tmp_path / "metadata"
    metadata.mkdir()
    key = _key()
    real_write_generation = shard_cache._write_generation
    fail = {'value': True}

    def flaky_write_generation(path):
        if fail['value']:
            raise PermissionError("temporary generation lock")
        return real_write_generation(path)

    monkeypatch.setattr(shard_cache, '_write_generation', flaky_write_generation)
    shard_cache.clear_analysis_shards(metadata)
    assert shard_cache.store(metadata, key, {"ok": True}, validate=_validate)
    assert shard_cache.load(metadata, key, validate=_validate) is None

    fail['value'] = False
    shard_cache.clear_analysis_shards(metadata)
    assert shard_cache.store(metadata, key, {"ok": True}, validate=_validate)
    assert shard_cache.load(metadata, key, validate=_validate) == {"ok": True}


def test_cache_write_started_before_fresh_redo_cannot_publish_into_new_generation(tmp_path):
    metadata = tmp_path / "metadata"
    metadata.mkdir()
    key = _key(generation=shard_cache.generation(metadata))
    shard_cache.clear_analysis_shards(metadata)

    assert shard_cache.store(metadata, key, {"ok": True}, validate=_validate) is False
    assert shard_cache.load(metadata, key, validate=_validate) is None


def test_corrupt_generation_marker_fails_closed_instead_of_reusing_generation_zero(tmp_path):
    metadata = tmp_path / "metadata"
    metadata.mkdir()
    key = _key()
    assert shard_cache.store(metadata, key, {"ok": True}, validate=_validate)
    shard_cache.clear_analysis_shards(metadata)
    assert shard_cache.store(metadata, key, {"ok": True}, validate=_validate)
    old_path = shard_cache.cache_path(metadata, key)
    assert metadata.joinpath(shard_cache.CACHE_DIR_NAME, "generation-1").is_dir()
    marker = metadata / shard_cache.GENERATION_FILE
    marker.write_text("not-an-integer", encoding="utf-8")

    assert old_path.is_file()
    assert shard_cache.load(metadata, key, validate=_validate) is None
    assert shard_cache.store(metadata, key, {"ok": True}, validate=_validate) is False

    shard_cache.clear_analysis_shards(metadata)
    assert marker.read_text(encoding="utf-8") == "2"
    assert shard_cache.store(metadata, key, {"ok": True}, validate=_validate)
    assert shard_cache.load(metadata, key, validate=_validate) == {"ok": True}


def test_pin_call_route_uses_one_snapshot_for_identity_and_request(monkeypatch):
    from backend.core import llm_manager

    route_a = SimpleNamespace(
        info={
            "provider": "dashscope",
            "model": "qwen-a",
            "base_url": "https://a.example/v1",
        },
        settings={},
    )
    route_b = SimpleNamespace(
        info={
            "provider": "openai",
            "model": "gpt-b",
            "base_url": "https://b.example/v1",
        },
        settings={},
    )
    manager = SimpleNamespace(current=route_a)
    manager._snapshot_call_route = lambda: manager.current
    monkeypatch.setattr(llm_manager, "get_llm_manager", lambda: manager)
    seen = []

    def call(_prompt, _payload, *, _route=None):
        seen.append(_route)
        return {}

    pinned, identity = shard_cache.pin_call_route(call)
    manager.current = route_b
    pinned("prompt", {})

    assert seen == [route_a]
    assert identity == {
        "provider": "dashscope",
        "model": "qwen-a",
        "endpoint_hash": shard_cache.digest("https://a.example/v1"),
    }


def test_text_json_forwards_the_pinned_route(monkeypatch):
    from backend.services.studio import intelligence
    from backend.utils import llm_client

    route = SimpleNamespace(info={"available": True})
    seen = {}

    class FakeClient:
        def __init__(self):
            self.llm_manager = SimpleNamespace(
                get_current_provider_info=lambda: {"available": False}
            )

        def call_with_retry(
            self,
            prompt,
            data,
            response_validator=None,
            *,
            _route=None,
            **_kwargs,
        ):
            seen.update(prompt=prompt, data=data, route=_route)
            response = '{"ok":true}'
            if response_validator is not None:
                response_validator(response)
            return response

    monkeypatch.setattr(llm_client, "LLMClient", FakeClient)
    assert intelligence.text_json("fixture", {"rows": 1}, _route=route) == {"ok": True}
    assert seen == {"prompt": seen["prompt"], "data": {"rows": 1}, "route": route}
