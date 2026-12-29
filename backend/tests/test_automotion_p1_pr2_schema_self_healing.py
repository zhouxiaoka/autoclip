"""Regression tests for AutoMotion Phase 1 PR 2:
Two-tier schema_invalid self-healing (Tier 1 deterministic + Tier 2 budget-gated single retry)
and repair_attempted / repair_succeeded telemetry.
"""
from __future__ import annotations

import copy
import json
from pathlib import Path
from unittest.mock import Mock

from backend.core import event_catalog
from backend.services.studio.automotion import prepare_ink_cutaways


def _make_clip(*, cues=None, max_calls: int = 2, timeout_s: float = 25.0):
    return {
        "base": {
            "revision": "rev-pr2",
            "aspect": "portrait",
            "width": 1080,
            "height": 1920,
            "fps_num": 30,
            "fps_den": 1,
            "frames": 600,
            "stage": "layered",
            "capabilities": ["live", "cutaway"],
            "plate_ref": "plate_1",
            "matte_ref": None,
            "caption_owner": "html_template",
            "caption_enabled": True,
            "motion_allowed": True,
            "locked_template": "editorial",
            "timing": "cue",
            "cues": cues
            or [
                {"id": "q0", "start": 10, "end": 90, "text": "旧架构非常慢"},
                {"id": "q1", "start": 100, "end": 180, "text": "AI时代成本下降了约50%"},
                {"id": "q2", "start": 185, "end": 250, "text": "新架构提速五倍"},
                {"id": "q3", "start": 380, "end": 460, "text": "第二段真实口播内容"},
            ],
            "shots": [
                {
                    "id": "s0",
                    "start": 0,
                    "end": 600,
                    "source_start_us": 0,
                    "source_end_us": 20_000_000,
                    "track_ref": "scene0",
                    "manual": False,
                    "people_count": "solo",
                    "shot_scale": "medium",
                    "narrative_role": "speaking",
                    "primary_subject": "face",
                    "speaker_confidence": "high",
                    "speaker_id": None,
                    "protection_known": True,
                    "protected_regions": [],
                }
            ],
        },
        "template_id": "editorial",
        "template_digest": "a" * 64,
        "llm_policy": {
            "allow_cloud_llm": True,
            "max_calls": max_calls,
            "timeout_s": timeout_s,
        },
    }


def test_tier1_prose_leadin_extra_chatter_keys_and_relation_emphasis_repair():
    clip = _make_clip(max_calls=1)
    dirty_json = {
        "notes": "I picked the main contrast.",
        "opening": {},
        "scenes": [
            {
                "window": "w0",
                "title": "Speedup",
                "kind": "contrast",
                "relation": "sequence",  # illegal for contrast -> auto-repaired to pair
                "emphasis": "9",  # string + out of bounds -> auto-clamped to 1
                "beats": [
                    {"cue": "q0", "label": "“旧架构”", "detail": "extra detail", "notes": "ok"},
                    {"cue": "q1", "label": "AI时代", "index": 2},
                ],
                "reason": "对比旧架构与新架构。" * 30,  # >240 chars -> clamped
            }
        ],
    }
    raw_text = "Here is the visual plan:\n```json\n" + json.dumps(dirty_json, ensure_ascii=False) + "\n```"
    call = Mock(return_value=raw_text)
    out = prepare_ink_cutaways(clip, None, call, budget_sec=25.0)
    assert out.receipt.status == "enhanced"
    assert out.receipt.reason == "ok"
    assert out.receipt.repair_attempted is True
    assert out.receipt.repair_succeeded is True
    assert call.call_count == 1
    assert len(out.windows) == 1


def test_tier1_rejects_security_sensitive_extra_keys():
    clip = _make_clip(max_calls=1)
    out = prepare_ink_cutaways(clip, None, Mock(return_value={"scenes": [], "code": "alert(1)"}))
    assert out.receipt.status == "fallback"
    assert out.receipt.reason == "schema_invalid"


def test_tier1_verbatim_quote_snap_wrong_cue_and_numeric_qualifier_expansion():
    clip = _make_clip(max_calls=1)
    # 1) "AI 时代" has an extra space vs cue "AI时代" -> snapped verbatim
    # 2) "50" drops adjacent verbatim "约" and "%" -> expanded verbatim to "约50%"
    # 3) "新架构" cited against wrong cue q1 instead of q2 (same window) -> snapped to q2
    raw = {
        "scenes": [
            {
                "window": "w0",
                "kind": "metric",
                "relation": "focus",
                "emphasis": 0,  # wrong for metric/focus with 2 beats -> auto-aligned to 1
                "beats": [
                    {"cue": "q1", "label": "AI 时代"},
                    {"cue": "q1", "label": "50"},
                ],
                "reason": "Highlight cost drop.",
            }
        ]
    }
    call = Mock(return_value=raw)
    out = prepare_ink_cutaways(clip, None, call, budget_sec=25.0)
    assert out.receipt.status == "enhanced"
    assert call.call_count == 1
    assert out._plan is not None
    labels = [b.label for b in out._plan.cuts[0].scene.beats]
    assert labels == ["AI时代", "约50%"]


def test_tier1_two_scene_partial_survival_keeps_valid_scene():
    clip = _make_clip(max_calls=1)
    raw = {
        "scenes": [
            {
                "window": "w0",
                "kind": "metric",
                "relation": "focus",
                "beats": [{"cue": "q1", "label": "约50%"}],
                "reason": "Valid metric scene.",
            },
            {
                "window": "w_nonexistent",
                "kind": "process",
                "relation": "parts",
                "beats": [{"cue": "q3", "label": "不存在的引用"}],
                "reason": "Broken second scene.",
            },
        ]
    }
    call = Mock(return_value=raw)
    out = prepare_ink_cutaways(clip, None, call, budget_sec=25.0)
    assert out.receipt.status == "enhanced"
    assert len(out.windows) == 1
    assert out.receipt.repair_attempted is True
    assert out.receipt.repair_succeeded is True
    assert call.call_count == 1


def test_tier2_budget_gated_single_retry_recovers_and_respects_guardrails():
    valid = {
        "scenes": [
            {
                "window": "w0",
                "kind": "metric",
                "relation": "focus",
                "beats": [{"cue": "q1", "label": "约50%"}],
                "reason": "Fixed grounded metric.",
            }
        ]
    }

    # Case A: first call returns invalid JSON, second call succeeds -> recovered in 2 calls!
    clip = _make_clip(max_calls=2, timeout_s=25.0)
    prompts_seen: list[str] = []

    def flaky_llm(prompt, data, *, timeout_s=25.0):
        prompts_seen.append(prompt)
        if len(prompts_seen) == 1:
            return "not valid json at all"
        return valid

    out = prepare_ink_cutaways(clip, None, flaky_llm, budget_sec=25.0)
    assert out.receipt.status == "enhanced"
    assert out.receipt.repair_attempted is True
    assert out.receipt.repair_succeeded is True
    assert len(prompts_seen) == 2
    assert "REPAIR REQUIRED" in prompts_seen[1]
    assert "invalid_json" in prompts_seen[1]

    # Case B: remaining budget < 12s -> NEVER retries!
    clip_tight = _make_clip(max_calls=2, timeout_s=8.0)
    tight_call = Mock(return_value="not valid json")
    out_tight = prepare_ink_cutaways(clip_tight, None, tight_call, budget_sec=8.0)
    assert out_tight.receipt.reason == "schema_invalid"
    assert tight_call.call_count == 1

    # Case C: model_kept_live ({"scenes": []}) -> NEVER retries!
    abstain_call = Mock(return_value={"scenes": []})
    out_abstain = prepare_ink_cutaways(copy.deepcopy(clip), None, abstain_call, budget_sec=25.0)
    assert out_abstain.receipt.reason == "no_cutaway_needed"
    assert abstain_call.call_count == 1

    # Case D: safety refusal / truncated length -> NEVER retries!
    truncated_call = Mock(
        return_value={"choices": [{"finish_reason": "length", "message": {"content": json.dumps(valid)}}]}
    )
    out_trunc = prepare_ink_cutaways(copy.deepcopy(clip), None, truncated_call, budget_sec=25.0)
    assert out_trunc.receipt.reason == "schema_invalid"
    assert truncated_call.call_count == 1


def test_event_catalog_byte_identical_with_repair_fields():
    repo_root = Path(__file__).resolve().parents[2]
    docs_bytes = (repo_root / "docs" / "analytics" / "event_catalog.json").read_bytes()
    pkg_bytes = (repo_root / "backend" / "core" / "event_catalog.json").read_bytes()
    assert docs_bytes == pkg_bytes
    assert not event_catalog.validate_event(
        "automotion_beta_finished",
        {
            "outcome": "enhanced",
            "reason": "ok",
            "cutaway_count": 1,
            "duration_ms": 14000,
            "repair_attempted": True,
            "repair_succeeded": True,
        },
    )


def test_coderabbit_edge_cases_casefold_relocation_extra_fence_and_dropped_code():
    # 1) Casefold expansion (ß -> ss) must not raise IndexError
    clip_de = _make_clip(
        cues=[{"id": "q0", "start": 100, "end": 220, "text": "Neue Welt Straße"}],
        max_calls=1,
    )
    out_de = prepare_ink_cutaways(
        clip_de,
        None,
        Mock(
            return_value={
                "scenes": [
                    {
                        "window": "w0",
                        "kind": "contrast",
                        "relation": "pair",
                        "beats": [
                            {"cue": "q0", "label": "Neue Welt"},
                            {"cue": "q0", "label": "Stra sse"},
                        ],
                        "reason": "German street contrast.",
                    }
                ]
            }
        ),
    )
    assert out_de.receipt.status == "enhanced"
    assert out_de.receipt.repair_attempted is True
    assert out_de.receipt.repair_succeeded is True

    # 2) First match starting in next cue q2 inside same window relocates beat.cue from q1 -> q2
    clip_reloc = _make_clip(
        cues=[
            {"id": "q1", "start": 100, "end": 150, "text": "initial costs were high"},
            {"id": "q2", "start": 151, "end": 210, "text": "rising costs fell"},
        ],
        max_calls=1,
    )
    out_reloc = prepare_ink_cutaways(
        clip_reloc,
        None,
        Mock(
            return_value={
                "scenes": [
                    {
                        "window": "w0",
                        "kind": "contrast",
                        "relation": "pair",
                        "beats": [
                            {"cue": "q1", "label": "costs were high"},
                            {"cue": "q1", "label": "rising costs"},
                        ],
                        "reason": "Relocate second beat to q2.",
                    }
                ]
            }
        ),
    )
    assert out_reloc.receipt.status == "enhanced"
    assert out_reloc._plan is not None
    assert out_reloc._plan.cuts[0].scene.beats[1].cue == "q2"
    assert out_reloc.receipt.repair_attempted is True
    assert out_reloc.receipt.repair_succeeded is True

    # 3) Extra/unclosed fence delimiter must be rejected
    clip = _make_clip(max_calls=1)
    bad_fences = 'Lead-in:\n```json\n{"scenes":[]}\n```\n```json\n[]\n```'
    assert prepare_ink_cutaways(clip, None, Mock(return_value=bad_fences)).receipt.reason == "schema_invalid"

    # 4) Dropped 3rd scene containing security-sensitive key must still be rejected,
    #    while the exact same 3-scene payload without "code" truncates cleanly to enhanced.
    three_scenes_ok = {
        "scenes": [
            {"window": "w0", "kind": "metric", "relation": "focus", "beats": [{"cue": "q1", "label": "约50%"}], "reason": "ok1"},
            {"window": "w2", "kind": "process", "relation": "parts", "beats": [{"cue": "q3", "label": "真实口播"}, {"cue": "q3", "label": "口播内容"}], "reason": "ok2"},
            {"window": "w0", "kind": "metric", "relation": "focus", "beats": [{"cue": "q1", "label": "约50%"}], "reason": "extra"},
        ]
    }
    assert prepare_ink_cutaways(clip, None, Mock(return_value=three_scenes_ok)).receipt.status == "enhanced"

    three_scenes_bad = copy.deepcopy(three_scenes_ok)
    three_scenes_bad["scenes"][2]["code"] = "alert(1)"
    assert prepare_ink_cutaways(clip, None, Mock(return_value=three_scenes_bad)).receipt.reason == "schema_invalid"

    # 5) Full Chinese currency unit ("30亿元") must NOT truncate to "30亿"
    clip_cny = _make_clip(
        cues=[{"id": "q0", "start": 100, "end": 220, "text": "总投资达到30亿元"}],
        max_calls=1,
    )
    out_cny = prepare_ink_cutaways(
        clip_cny,
        None,
        Mock(
            return_value={
                "scenes": [
                    {
                        "window": "w0",
                        "kind": "metric",
                        "relation": "focus",
                        "beats": [{"cue": "q0", "label": "30"}],
                        "reason": "Investment scale.",
                    }
                ]
            }
        ),
    )
    assert out_cny.receipt.status == "enhanced"
    assert out_cny._plan is not None
    assert out_cny._plan.cuts[0].scene.beats[0].label == "30亿元"

    # 6) Text-only adapter truncated by provider finish_reason="length" must NOT trigger Tier 2 retry
    from backend.core import llm_usage

    calls_trunc: list[int] = []

    def truncated_text_llm(prompt, data, *, timeout_s=25.0):
        calls_trunc.append(1)
        llm_usage.set_last_finish_reason("length")
        return '{"scenes": [{"window": "w0"'

    out_trunc_text = prepare_ink_cutaways(_make_clip(max_calls=2), None, truncated_text_llm, budget_sec=25.0)
    assert out_trunc_text.receipt.reason == "schema_invalid"
    assert out_trunc_text.receipt.detail_reason == "incomplete"
    assert len(calls_trunc) == 1

    # 7) Negated limit ("成本不超过30%") + "30%" must NEVER invert to "超过30%"
    clip_neg_limit = _make_clip(
        cues=[{"id": "q0", "start": 100, "end": 220, "text": "成本不超过30%"}],
        max_calls=1,
    )
    out_neg = prepare_ink_cutaways(
        clip_neg_limit,
        None,
        Mock(
            return_value={
                "scenes": [
                    {
                        "window": "w0",
                        "kind": "metric",
                        "relation": "focus",
                        "beats": [{"cue": "q0", "label": "30%"}],
                        "reason": "Cost cap.",
                    }
                ]
            }
        ),
    )
    assert out_neg.receipt.reason == "schema_invalid"
