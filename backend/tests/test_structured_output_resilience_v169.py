"""v1.6.9 Nuke #4 (PR-1, #803): Structured output self-repair and graceful degradation.

Covers:
1. game_highlights.analyze_game_chapters: numeric string/float frame coercion, malformed row skip,
   and soft fallback to nominated candidates instead of empty-kept UserFacingError (#803).
2. game_highlights.review_outcomes & subtitle_drafts: partial-review salvage, integer coercion,
   missing standalone verdict coercion, and fallback to nominated commentary scenes when review_outcomes
   filters everything out.
3. intelligence.analyze: clamping overlong scan scenes and clamping / falling back on invalid or
   out-of-window refine results instead of aborting a completed scan.
4. cloud_transcription.request_chunk: OpenAI-compatible whisper-1 word-list / chunks / SRT fallback
   when verbose_json omits `segments`, while still rejecting timestamp-free plain text.
5. step2_timeline: small-model envelope aliases (`data`/`results`/`highlights`), field aliases
   (`topic`/`time_range`/`begin_time`), and extended fractional timestamp normalization.
"""
from __future__ import annotations

import json
import httpx

from backend.pipeline.step2_timeline import TimelineExtractor
from backend.services import cloud_transcription as asr
from backend.services.ai_model_settings import Connection
from backend.services.studio import game_highlights as games, intelligence
from backend.services.studio.models import Preferences, Scene


def test_game_chapters_coerces_frame_strings_skips_bad_rows_and_falls_back_when_review_rejects_all(
    tmp_path, monkeypatch
):
    monkeypatch.setattr(games, "_read_game_objectives", lambda *a: [])
    monkeypatch.setattr(games, "reaction_times", lambda *a: [])
    monkeypatch.setattr(intelligence, "sample", lambda *a, **kw: [])

    def respond(phase, parts):
        if phase == "game_chapter":
            return {
                "events": [
                    # Malformed first row (missing after) should be skipped, not abort the whole scan
                    {"before": "bad", "after": None, "evidence": "broken row"},
                    # Valid row with string/float frame numbers should be coerced cleanly
                    {"before": "4", "after": 6.0, "evidence": "Boss phase cleared with counter spike"},
                ]
            }
        # Reviewer rejects every candidate as routine and omits standalone / uses string frame
        ids = [
            p["text"].split()[1].split("，")[0]
            for p in parts
            if p.get("type") == "text" and p["text"].startswith("候选编号 ")
        ]
        return {
            "reviews": [
                {
                    "id": ident,
                    "outcome": "play",
                    "standalone": "routine",
                    "frame": "5",
                    "proof": "Normal gameplay exchange",
                    "subject": "Boss phase exchange",
                }
                for ident in ids
            ]
        }

    monkeypatch.setattr(intelligence, "vision_call_at", respond)
    scenes, coverage = games.analyze_game_chapters(
        tmp_path / "replay.mp4", Preferences(goal="highlight", duration=30), 300, "", None
    )
    assert len(scenes) >= 1
    assert any(row.get("disposition") == "fallback_selected" for row in coverage["selection"])


def test_review_outcomes_salvages_partial_group_and_subtitle_drafts_falls_back_to_nominated(
    tmp_path, monkeypatch
):
    (tmp_path / "input.srt").write_text(
        "1\n00:00:10,000 --> 00:00:45,000\nWhat an insane dodge right before the boss slam!\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(
        intelligence,
        "text_json",
        lambda _p, _payload: {
            "events": [
                {
                    "action": 15,
                    "reaction": 32,
                    "score": 92,
                    "outcome": "play",
                    "quote": "insane dodge",
                    "label": "极限闪避反打",
                }
            ]
        },
    )
    monkeypatch.setattr(intelligence, "source_frame_analysis_allowed", lambda: True)
    monkeypatch.setattr(intelligence, "sample", lambda *a, **kw: [])
    # Reviewer classifies the sole candidate as routine -> review_outcomes returns []
    monkeypatch.setattr(
        intelligence,
        "vision_call_at",
        lambda _phase, parts: {
            "reviews": [
                {
                    "id": p["text"].split()[1].split("，")[0],
                    "outcome": "play",
                    "impact": "routine",
                    "before_frame": "2",
                    "after_frame": "6",
                    "frame": "5",
                    "proof": "Gameplay",
                    "subject": "Gameplay",
                }
                for p in parts
                if p.get("type") == "text" and p["text"].startswith("候选编号 ")
            ]
        },
    )
    audit_log: list[dict] = []
    drafts = games.subtitle_drafts(
        tmp_path / "game.mp4",
        Preferences(goal="highlight", duration=30),
        90,
        auto_frame_review=True,
        selection_log=audit_log,
    )
    assert len(drafts) == 1
    assert drafts[0]["title"] == "极限闪避反打"
    assert any(r.get("disposition") == "fallback_selected" for r in audit_log)


def test_review_outcomes_tolerates_missing_scene_id_and_invalid_standalone(tmp_path, monkeypatch):
    scenes = [
        Scene(id="s1", start=0, end=25, evidence="event 1"),
        Scene(id="s2", start=30, end=55, evidence="event 2"),
    ]
    monkeypatch.setattr(intelligence, "sample", lambda *a, **kw: [])
    # Model only returns s1 (omits s2) and omits standalone / passes string frame
    monkeypatch.setattr(
        intelligence,
        "vision_call_at",
        lambda _p, _parts: {
            "reviews": [
                {
                    "id": "s1",
                    "outcome": "milestone",
                    "standalone": "independent",
                    "frame": "4",
                    "proof": "Cleared stage",
                    "subject": "通关节点",
                }
            ]
        },
    )
    selection = {}
    ranked = games.review_outcomes(tmp_path / "v.mp4", scenes, "zh", selection=selection)
    assert [s.id for s in ranked] == ["s1"]
    assert selection["s2"]["disposition"] == "unclear"


def test_visual_analyze_clamps_minor_refine_drift_and_rejects_gross_drift(
    tmp_path, monkeypatch
):
    import pytest
    from backend.core.failure_attribution import ModelResponseInvalid

    monkeypatch.setattr(intelligence, "_probe", lambda _v: {"duration": 120.0})
    monkeypatch.setattr(intelligence, "sample", lambda *a, **kw: [])

    # Case 1: refine drifts by 1.2s outside sample window [18, 52] and slightly over 30s -> clamped cleanly
    def minor_drift(phase, _parts):
        if phase == "scan":
            return {
                "events": [
                    {
                        "id": "e1",
                        "label": "核心转折",
                        "start": 20.0,
                        "end": 50.0,
                        "evidence": "Big moment",
                        "event_type": "gameplay",
                        "watch_score": 90,
                    }
                ]
            }
        return {
            "events": [
                {
                    "id": "e1",
                    "label": "核心转折",
                    "start": 16.8,
                    "end": 48.0,  # 31.2s, 1.2s outside window start=18.0
                    "evidence": "Refined moment",
                    "event_type": "gameplay",
                }
            ]
        }

    monkeypatch.setattr(intelligence, "vision_call_at", minor_drift)
    events, coverage = intelligence.analyze(tmp_path / "v.mp4", Preferences(goal="highlight", duration=30))
    assert len(events) == 1
    assert 18.0 <= events[0].start and events[0].end <= 52.0
    assert events[0].end - events[0].start <= 30.05
    assert coverage["refined_event_id"] == "e1"

    # Case 2: refine returns grossly out-of-window timestamps -> still raises ModelResponseInvalid
    def gross_drift(phase, _parts):
        if phase == "scan":
            return minor_drift("scan", _parts)
        return {
            "events": [
                {
                    "id": "e1",
                    "label": "核心转折",
                    "start": 90.0,
                    "end": 110.0,
                    "evidence": "Out of window hallucination",
                    "event_type": "gameplay",
                }
            ]
        }

    monkeypatch.setattr(intelligence, "vision_call_at", gross_drift)
    with pytest.raises(ModelResponseInvalid):
        intelligence.analyze(tmp_path / "v.mp4", Preferences(goal="highlight", duration=30))

    # Case 3: end slightly exceeding source duration (<= 1s) is clamped, and one overlong
    # candidate alongside a valid candidate is duration_filtered instead of failing the scan
    def mixed_scan(phase, _parts):
        if phase == "scan":
            return {
                "events": [
                    {
                        "id": "e_long",
                        "label": "超长高光",
                        "start": 10.0,
                        "end": 60.0,  # 50s > 30s -> duration_filtered
                        "evidence": "Long segment",
                        "event_type": "gameplay",
                        "watch_score": 95,
                    },
                    {
                        "id": "e_tail",
                        "label": "收尾高光",
                        "start": 95.0,
                        "end": 120.4,  # +0.4s past duration=120.0 -> clamped to 120.0
                        "evidence": "Tail highlight",
                        "event_type": "gameplay",
                        "watch_score": 88,
                    },
                ]
            }
        return {"events": []}

    monkeypatch.setattr(intelligence, "vision_call_at", mixed_scan)
    events3, coverage3 = intelligence.analyze(tmp_path / "v.mp4", Preferences(goal="highlight", duration=30))
    assert [e.id for e in events3] == ["e_tail"]
    assert events3[0].end == 120.0
    assert any(r["id"] == "e_long" and r["disposition"] == "duration_filtered" for r in coverage3["selection"])


def test_cloud_transcription_salvages_words_and_srt_fallback_without_fabricating_timestamps(tmp_path):
    audio = tmp_path / "audio.wav"
    audio.write_bytes(b"fake-wav")
    conn = Connection(id="a", name="a", api_key="secret")

    # Case 1: verbose_json returns `words` instead of `segments`
    def words_handler(_req):
        return httpx.Response(
            200,
            json={
                "text": "Hello world. Nice day.",
                "words": [
                    {"word": "Hello", "start": 0.0, "end": 0.4},
                    {"word": "world.", "start": 0.4, "end": 0.9},
                    {"word": "Nice", "start": 2.0, "end": 2.3},
                    {"word": "day.", "start": 2.3, "end": 2.7},
                ],
            },
        )

    with httpx.Client(transport=httpx.MockTransport(words_handler)) as client:
        items, ms = asr.request_chunk(client, conn, "whisper-1", audio, "auto")
    assert not ms and len(items) == 2
    assert items[0]["text"] == "Hello world." and items[0]["start"] == 0.0 and items[0]["end"] == 0.9
    assert items[1]["text"] == "Nice day." and items[1]["start"] == 2.0 and items[1]["end"] == 2.7

    # Case 2: verbose_json omits segments/words, fallback request with response_format=srt returns real SRT
    seen_formats: list[bytes] = []

    def srt_fallback_handler(request):
        seen_formats.append(request.content)
        if b"srt" in request.content:
            return httpx.Response(
                200,
                text="1\n00:00:00,500 --> 00:00:02,200\nReal SRT cue.\n",
                headers={"Content-Type": "text/plain"},
            )
        return httpx.Response(200, json={"text": "Real SRT cue."})

    with httpx.Client(transport=httpx.MockTransport(srt_fallback_handler)) as client:
        items, ms = asr.request_chunk(client, conn, "whisper-1", audio, "auto")
    assert not ms and len(seen_formats) == 2
    assert items == [{"start": 0.5, "end": 2.2, "text": "Real SRT cue."}]

    # Case 3: segments=[] alongside valid words must still salvage words
    def empty_segments_with_words(_req):
        return httpx.Response(
            200,
            json={
                "segments": [],
                "words": [{"word": "Hello.", "start": 0.1, "end": 0.5}],
            },
        )

    with httpx.Client(transport=httpx.MockTransport(empty_segments_with_words)) as client:
        items, ms = asr.request_chunk(client, conn, "whisper-1", audio, "auto")
    assert not ms and items == [{"start": 0.1, "end": 0.5, "text": "Hello."}]

    # Case 4: transient 503 on SRT fallback must propagate with http_status=503 (retryable)
    def srt_503_handler(request):
        if b"srt" in request.content:
            return httpx.Response(503, text="service unavailable")
        return httpx.Response(200, json={"text": "no segments"})

    with httpx.Client(transport=httpx.MockTransport(srt_503_handler)) as client:
        try:
            asr.request_chunk(client, conn, "whisper-1", audio, "auto")
            raise AssertionError("expected 503 CloudTranscriptionError")
        except asr.CloudTranscriptionError as exc:
            assert exc.http_status == 503 and asr._retryable(exc)


def test_step2_timeline_accepts_small_model_envelopes_aliases_and_high_precision_timestamps(tmp_path):
    extractor = TimelineExtractor(metadata_dir=tmp_path)
    raw = json.dumps(
        {
            "results": [
                {
                    "topic": "核心架构解析",
                    "time_range": "00:00:10.123456 - 00:01:05.500000",
                },
                {
                    "name": "实战演示",
                    "begin_time": "70.5s",
                    "to": "115.25s",
                },
            ]
        },
        ensure_ascii=False,
    )
    items = extractor._parse_and_validate_response(raw, "00:00:00,000", "00:03:00,000", 0)
    assert len(items) == 2
    assert items[0]["outline"] == "核心架构解析"
    assert items[0]["start_time"] == "00:00:10,123"
    assert items[1]["outline"] == "实战演示"
    assert items[1]["start_time"] == "00:01:10,500"
