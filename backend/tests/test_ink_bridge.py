"""No provider, browser, host data or template installation needed."""

import copy
import json
import time
from dataclasses import replace
from pathlib import Path
from threading import Event
from unittest.mock import Mock

import pytest

from backend.core.llm_degrade import single_attempt_cap_active
from backend.services.studio.automotion import ink_render, prepare_ink_cutaways
from backend.services.studio.composition_protocol import ProtectedRegion
from backend.services.studio.framing_parts.shot_solver import ShotFramingState
from backend.services.studio.models import PackagingCue, Scene

SPEECH = ShotFramingState("solo", "medium", "speaking", "high", 0, 10)
DECISION = {
    "scenes": [
        {
            "window": "w0",
            "kind": "metric",
            "relation": "focus",
            "axis": "horizontal",
            "sweep": "inward",
            "curvature": 0.1,
            "emphasis": 0,
            "reason": "Change",
            "beats": [{"cue": "q1", "label": "最高增长30%"}],
        }
    ]
}


@pytest.fixture
def clip():
    base = json.loads(
        (Path(__file__).parent / "fixtures/automotion/cutaway.json").read_text()
    )["context"]
    base.pop("shots")
    base["frames"] = 300
    base["cues"] = [
        {"id": "q1", "start": 110, "end": 250, "text": "部分城市最高增长30%"}
    ]
    return {
        "template_id": "editorial_landscape",
        "template_digest": "a" * 64,
        "base": base,
        "shot_states": [SPEECH],
        "llm_policy": {"allow_cloud_llm": True, "max_calls": 1, "timeout_s": 60},
    }


@pytest.mark.parametrize("fmt", ["google", "deepseek", "openai", "decoded"])
def test_providers(clip, fmt):
    calls = []
    before = copy.deepcopy(clip)

    def call(prompt, data, *, timeout_s):
        assert single_attempt_cap_active() and 0 < timeout_s <= 40
        assert "template_digest" not in data and "clip_title" not in data
        calls.append(data["windows"])
        text = json.dumps(DECISION, ensure_ascii=False)
        if fmt == "decoded":
            return DECISION
        if fmt == "google":
            return {
                "candidates": [
                    {
                        "finishReason": "STOP",
                        "content": {
                            "parts": [
                                {"thought": True, "text": "skip"},
                                {"text": "```json\n" + text + "\n```"},
                            ]
                        },
                    }
                ]
            }
        if fmt == "deepseek":
            return {
                "choices": [{"message": {"content": "<think>omit</think>\n" + text}}]
            }
        return {
            "choices": [
                {
                    "finish_reason": "stop",
                    "message": {"content": [{"type": "text", "text": text}]},
                }
            ]
        }

    output = prepare_ink_cutaways(clip, None, call, 500)
    assert output.receipt.status == "enhanced" and output.windows == ((110, 260),)
    assert len(calls) == 1 and clip == before
    assert output.receipt.phase == "prepare" and output.receipt.elapsed_ms >= 0


@pytest.mark.parametrize(
    "variant",
    ["complete", "incomplete", "partial_message", "refusal", "tool", "multiple"],
)
def test_responses_single_completed_answer(clip, variant):
    text = json.dumps(DECISION)
    message = {
        "type": "message",
        "role": "assistant",
        "status": "completed",
        "content": [{"type": "output_text", "text": s} for s in (text[:20], text[20:])],
    }
    output = [{"type": "reasoning", "summary": []}, message]
    body = {"object": "response", "status": "completed", "output": output}
    if variant == "incomplete":
        body["status"] = "incomplete"
    elif variant == "partial_message":
        message["status"] = "in_progress"
    elif variant == "refusal":
        message["content"].append({"type": "refusal", "refusal": "no"})
    elif variant == "tool":
        output.append({"type": "function_call"})
    elif variant == "multiple":
        output.append(message)

    call = Mock(return_value=body)
    plan = prepare_ink_cutaways(clip, None, call)
    call.assert_called_once()
    if variant == "complete":
        assert plan.receipt.status == "enhanced" and plan.windows == ((110, 260),)
    else:
        assert not plan.windows and plan.receipt.reason == "schema_invalid"


def test_clock_and_source_scenes(clip):
    clip.pop("shot_states")
    clip["base"].update(cues=[], fps_num=30000, fps_den=1001, frames=360)
    clip["scenes"] = [
        Scene(
            id="a",
            start=16,
            end=20,
            framing_source="manual",
            shot_states=[replace(SPEECH, shot_end=4).to_dict()],
        ),
        Scene(
            id="b", start=8, end=16, shot_states=[replace(SPEECH, shot_end=8).to_dict()]
        ),
    ]
    clip["source_cues"] = [
        PackagingCue(start=9, end=13, text="今年最高增长30%"),
        PackagingCue(start=17, end=19, text="不能使用"),
    ]

    def call(prompt, data):
        assert data["windows"]["w0"]["cues"] == ("q1",)
        return DECISION

    out = prepare_ink_cutaways(clip, None, call)
    assert out.windows == ((150, 299),)


@pytest.mark.parametrize(
    "kind",
    ["slide_or_demo", "subject", "burned_caption", "nameplate_lower_third", "manual"],
)
def test_protection(clip, kind):
    region = ProtectedRegion(
        0.2,
        0.3,
        0.2,
        0.2,
        "face" if kind == "manual" else kind,
        source="manual" if kind == "manual" else "framing_evidence",
    )
    clip["shot_states"] = [replace(SPEECH, protected_regions=(region,))]
    call = Mock()
    assert prepare_ink_cutaways(clip, None, call).receipt.status == "kept_live"
    call.assert_not_called()


@pytest.mark.parametrize(
    "change",
    [
        {"narrative_role": "demo_slide"},
        {"narrative_role": "ppt"},
        {"narrative_role": "screen_recording"},
        {"narrative_role": "reaction"},
        {"person_count": "none"},
        {"speaker_confidence": "low"},
        {"speaker_confidence": "unknown"},
        {"manual": True},
        {"protection_known": False},
    ],
)
def test_live_only(clip, change):
    clip["shot_states"] = [{**SPEECH.to_dict(), **change}]
    call = Mock()
    assert prepare_ink_cutaways(clip, None, call).receipt.status == "kept_live"
    call.assert_not_called()


def test_noninteger_protected_cut_and_detector_gap(clip):
    clip["base"].update(
        frames=425,
        fps_num=25,
        cues=[
            {"id": "q1", "start": 95, "end": 196, "text": "最高增长30%"},
            {"id": "q2", "start": 201, "end": 226, "text": "演示"},
            {"id": "q3", "start": 245, "end": 255, "text": "缺失"},
            {"id": "q4", "start": 275, "end": 385, "text": "回到实拍"},
        ],
    )
    clip["shot_states"] = [
        replace(SPEECH, shot_end=8.01),
        replace(SPEECH, shot_start=8.01, shot_end=9.3, narrative_role="demo_slide"),
        replace(SPEECH, shot_start=10.99, shot_end=17),
    ]
    seen = []

    def call(prompt, data):
        seen.extend(data["windows"].values())
        return DECISION

    out = prepare_ink_cutaways(clip, None, call)
    assert out.windows == ((95, 200),)
    assert [w["cues"] for w in seen] == [("q1",), ("q4",)]


def test_policy_budget_and_explicit_drop(clip):
    call = Mock(return_value=DECISION)
    clip["budget"] = {
        "min_live_lead_frames": 10,
        "min_live_tail_frames": 60,
        "max_cutaway_frames": 105,
    }
    assert prepare_ink_cutaways(clip, None, call).windows == ((110, 215),)
    call.reset_mock()
    clip["budget"]["min_cutaway_frames"] = 106
    assert prepare_ink_cutaways(clip, None, call).receipt.reason == "no_window"
    clip.pop("budget")
    clip["llm_policy"]["allow_cloud_llm"] = False
    assert prepare_ink_cutaways(clip, None, call).receipt.reason == "disabled"
    clip["llm_policy"]["allow_cloud_llm"] = True
    clip["base"]["stage"] = "packaged"
    assert (
        prepare_ink_cutaways(clip, None, call).receipt.reason
        == "packaged_stage_preserved"
    )
    call.assert_not_called()


def test_abstain_and_no_retry(clip):
    assert (
        prepare_ink_cutaways(clip, None, lambda *_: {"scenes": []}).receipt.reason
        == "no_cutaway_needed"
    )
    call = Mock(side_effect=TypeError("private token"))
    out = prepare_ink_cutaways(clip, None, call)
    assert out.receipt.reason == "llm_error" and "private" not in repr(out)
    call.assert_called_once()


def test_timeout_does_not_wait_for_worker(clip, tmp_path):
    started, release = Event(), Event()

    def slow(*args, **kwargs):
        started.set()
        release.wait(3)
        return DECISION

    clip["llm_policy"]["timeout_s"] = 0.1
    start = time.monotonic()
    try:
        out = prepare_ink_cutaways(clip, None, slow)
        assert time.monotonic() - start < 0.7 and started.is_set()
        assert out.receipt.status == "kept_live" and out.receipt.reason == "llm_timeout"
        assert out.receipt.candidate_windows == 1
        assert not out.render(folder=tmp_path, measure=None).intervals
    finally:
        release.set()
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize(
    "raw",
    [
        '{"scenes":[],"scenes":[]}',
        "not JSON",
        "{}{}",
        {"scenes": [], "code": "x"},
        {
            "choices": [
                {
                    "finish_reason": "length",
                    "message": {"content": json.dumps(DECISION)},
                }
            ]
        },
        {
            "candidates": [
                {
                    "finishReason": "SAFETY",
                    "content": {"parts": [{"text": json.dumps(DECISION)}]},
                }
            ]
        },
    ],
)
def test_malformed_and_refused(clip, raw):
    out = prepare_ink_cutaways(clip, None, lambda *_: raw)
    assert not out.windows and out.receipt.reason == "schema_invalid"


@pytest.mark.parametrize(
    "template",
    [
        "editorial",
        "editorial_landscape",
        "podcast_dark",
        "dialogue_turns",
        "the_record",
        "magazine_issue",
        "street",
        "cinema",
    ],
)
def test_default_tokens_and_sidecar(clip, template):
    if template != "editorial_landscape":
        clip["base"].update(width=1080, height=1920, aspect="portrait")
    clip["template_id"] = template
    a = prepare_ink_cutaways(clip, None, lambda *_: DECISION)
    tokens = ink_render.default_design_tokens(template)
    b = prepare_ink_cutaways(clip, {"design_tokens": tokens}, lambda *_: DECISION)
    assert (
        a.windows
        and a.windows == b.windows
        and a.receipt.revision == b.receipt.revision
    )
    assert a.receipt.tokens_digest == tokens["tokens_digest"]
    tokens["palette"]["accent"] = "#444444"
    call = Mock()
    assert (
        prepare_ink_cutaways(clip, tokens, call).receipt.reason
        == "invalid_design_tokens"
    )
    call.assert_not_called()


def test_render_requires_real_measurement(clip, tmp_path, monkeypatch):
    call = Mock(return_value=DECISION)
    render = Mock()
    monkeypatch.setattr(ink_render, "render", render)
    clip["caption_safe_rect"] = {"x": 0.0, "y": 0.70, "w": 1.0, "h": 0.3}
    out = prepare_ink_cutaways(clip, None, call)
    assert (
        out.render(folder=tmp_path, measure=lambda _: []).status == "unsafe_composition"
    )
    render.assert_not_called()
    row = {
        "start": 110,
        "end": 260,
        "occupied": {
            "status": "reported",
            "has_rendered_layers": True,
            "rects": [
                {
                    "kind": "caption",
                    "slot": "cap",
                    "x": 0.1,
                    "y": 0.71,
                    "w": 0.7,
                    "h": 0.1,
                }
            ],
        },
    }
    prepared = out.render(folder=tmp_path, measure=lambda _: [row])
    assert prepared.status == "prepared" and prepared.exchange.receipt is None
    assert render.call_args.args[3]["limit"] == 0.70
    call.assert_called_once()


def test_automatic_safety_skips_unknown_gaps_and_preserves_frozen_inputs(clip):
    clip["shot_states"] = [replace(SPEECH, shot_start=1, shot_end=3)]
    call = Mock()
    assert prepare_ink_cutaways(clip, None, call).receipt.reason == "no_window"
    clip["shot_states"] = [SPEECH, SPEECH]
    assert prepare_ink_cutaways(clip, None, call).receipt.reason == "invalid_context"
    clip["shot_states"] = [SPEECH]
    clip["protected_regions"] = [ProtectedRegion(0, 0, 1, 1, "slide_or_demo")]
    assert not prepare_ink_cutaways(clip, None, call).windows
    call.assert_not_called()


def test_v02_context(clip):
    raw = json.loads(
        (Path(__file__).parent / "fixtures/automotion/cutaway.json").read_text()
    )
    clip.pop("shot_states")
    clip["base"]["shots"] = raw["context"]["shots"]
    clip["base"]["shots"][0].update(
        speaker_confidence="high", end=300, source_end_us=20200000
    )
    result = prepare_ink_cutaways(clip, None, lambda *_: DECISION)
    assert result.windows == ((110, 260),)
    clip["base"]["shots"][0]["protection_known"] = False
    assert not prepare_ink_cutaways(clip, None, lambda *_: DECISION).windows


def test_no_spoiler_before_cited_cue(clip):
    clip["base"]["cues"][0].update(start=240, end=285)
    call = Mock()
    assert prepare_ink_cutaways(clip, None, call).receipt.reason == "no_window"
    call.assert_not_called()


def test_provider_sdk_timeout_and_quota(clip):
    class ReadTimeout(Exception):
        pass

    timeout = prepare_ink_cutaways(clip, None, Mock(side_effect=ReadTimeout()))
    assert (
        timeout.receipt.status == "kept_live"
        and timeout.receipt.reason == "llm_timeout"
    )
    quota = prepare_ink_cutaways(
        clip, None, Mock(side_effect=RuntimeError("insufficient_quota"))
    )
    assert quota.receipt.reason == "llm_quota_exceeded"
    assert "insufficient_quota" not in json.dumps(quota.receipt.to_dict())


def test_budget_zero_and_bounded_wait(clip):
    call = Mock()
    assert prepare_ink_cutaways(clip, None, call, 0).receipt.reason == "llm_timeout"
    clip["llm_policy"]["max_calls"] = 0
    assert prepare_ink_cutaways(clip, None, call).receipt.reason == "disabled"
    call.assert_not_called()


@pytest.mark.parametrize(
    ("template", "caption_top"),
    [
        ("street", 1318),
        ("podcast_dark", 1282),
        ("dialogue_turns", 1300),
        ("the_record", 1300),
        ("magazine_issue", 1350),
    ],
)
def test_native_caption_band_does_not_authorize_a_hook(
    clip, template, caption_top, tmp_path, monkeypatch
):
    clip["base"].update(width=1080, height=1920, aspect="portrait")
    clip["template_id"] = template
    out = prepare_ink_cutaways(clip, None, lambda *_: DECISION)
    paint = Mock()
    monkeypatch.setattr(ink_render, "render", paint)
    rects = [
        {
            "kind": "caption",
            "slot": "caption",
            "x": 0.03,
            "y": caption_top / 1920,
            "w": 0.94,
            "h": 0.1,
        }
    ]

    def measure(_):
        yield {
            "start": 110,
            "end": 260,
            "occupied": {
                "status": "reported",
                "has_rendered_layers": True,
                "rects": rects,
            },
        }

    assert out.render(folder=tmp_path, measure=measure).status == "prepared"
    rects.append(
        {"kind": "title", "slot": "hook", "x": 0.06, "y": 0.1, "w": 0.88, "h": 0.1}
    )
    assert out.render(folder=tmp_path, measure=measure).status == "unsafe_composition"
    paint.assert_called_once()


@pytest.mark.parametrize("suffix", ["percent", "years", "million"])
def test_metric_unit_just_outside_window(clip, suffix):
    clip["base"]["cues"] = [
        {"id": "q1", "start": 110, "end": 260, "text": "ten"},
        {"id": "q2", "start": 260, "end": 285, "text": suffix},
    ]
    decision = copy.deepcopy(DECISION)
    beat = decision["scenes"][0]["beats"][0]
    for label in ("ten", "ten " + suffix):
        beat["label"] = label
        assert not prepare_ink_cutaways(clip, None, Mock(return_value=decision)).windows

    clip["base"]["cues"][0]["end"] = 259
    clip["base"]["cues"][1]["start"] = 259
    assert prepare_ink_cutaways(clip, None, Mock(return_value=decision)).windows


@pytest.mark.parametrize("inside", [True, False])
def test_negation_shorter_than_one_frame(clip, inside):
    clip["base"]["cues"] = []
    start = 4 if inside else 10
    clip["source_cues"] = [
        {"start": start, "end": start + 0.02, "text": "not"},
        {"start": 4.02, "end": 8.5, "text": "grew 50%"},
    ]
    decision = copy.deepcopy(DECISION)
    decision["scenes"][0]["beats"] = [{"cue": "q0", "label": "grew 50%"}]
    provider = Mock(return_value=decision)
    plan = prepare_ink_cutaways(clip, None, provider)
    if inside:
        assert plan.receipt.status == "kept_live" and not plan.windows
        provider.assert_not_called()
    else:
        assert plan.receipt.status == "enhanced" and plan.windows


def test_subframe_fragment_spares_unrelated_speech(clip):
    clip["base"]["cues"] = []
    clip["source_cues"] = [
        {"start": 0, "end": 0.02, "text": "not"},
        {"start": 0.02, "end": 1, "text": "a forecast"},
        {"start": 5, "end": 8, "text": "部分城市最高增长30%"},
    ]

    def call(prompt, data):
        assert list(data["windows"]) == ["w0"]
        assert data["windows"]["w0"]["cues"] == ("q1",)
        assert set(data["transcript"]) == {"q1"}
        return DECISION

    plan = prepare_ink_cutaways(clip, None, call)
    assert plan.windows == ((150, 270),)


def test_solo_reveal_after_duo_intro(clip):
    # Camera cuts to the guest at 2.8 s. Don't immediately cover the new face.
    clip["shot_states"] = [
        replace(SPEECH, person_count="duo", shot_end=2.8),
        replace(SPEECH, shot_start=2.8),
    ]
    clip["base"]["cues"] = [
        {"id": "q0", "start": 90, "end": 114, "text": "欢迎大家"},
        {"id": "q1", "start": 114, "end": 220, "text": "部分城市最高增长30%"},
    ]
    call = Mock(return_value=DECISION)
    plan = prepare_ink_cutaways(clip, None, call)
    assert plan.windows == ((114, 264),)
    data = call.call_args.args[1]
    assert data["opening_windows"] == ["w0"]
    assert data["windows"]["w0"]["people_count"] == "solo"
    assert data["windows"]["w0"]["cues"] == ("q1",)


def test_empty_director_output_is_not_a_window_failure(clip):
    call = Mock(return_value='{"opening":null,"scenes":[]}')
    receipt = prepare_ink_cutaways(clip, None, call).receipt.to_dict()
    assert receipt["status"] == "kept_live"
    assert receipt["reason"] == "no_cutaway_needed"
    assert receipt["detail_reason"] == "model_kept_live"
    assert receipt["candidate_windows"] == 1
    clip["base"]["cues"][0].update(start=240, end=280)
    no_window = prepare_ink_cutaways(clip, None, call).receipt
    assert no_window.reason == "no_window" and no_window.candidate_windows == 0
    call.assert_called_once()


def test_director_gets_identical_evidence_across_canvases(clip):
    requests = []

    def call(prompt, data):
        requests.append((prompt, data))
        return {"scenes": []}

    prepare_ink_cutaways(clip, None, call)
    clip["base"].update(width=1080, height=1920, aspect="portrait")
    clip["template_id"] = "editorial"
    prepare_ink_cutaways(clip, None, call)
    assert len(requests) == 2 and requests[0] == requests[1]
    prompt, data = requests[0]
    assert 'Return only JSON {"opening":null,"scenes":[]}' not in prompt
    assert data["windows"]["w0"]["label_cues"] == ("q1",)
