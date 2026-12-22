"""TDD regression suite for v1.8.2 Phase 1C PR 2B: SelectionBudget & max_clips enforcement.

Tests 9 valid candidates across max_clips = 1, 3, and None covering:
- Single platform & dual platform (including 10 short + 11th long tiktok + youtube_long)
- Unscored candidates (visual highlights without SCORE_KEY)
- Timeout rescue path (_build_budget_rescue_outputs)
- Generation persistence of max_clips
- Exact zero-call verification for _apply_framing, _prefetch_packaging, and _posts_for on on_demand backups
"""
from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from backend.services.studio import jobs, store
from backend.services.studio.models import ImportOptions
from backend.tests.test_on_demand_variants import _base, _long, _patch_store, queued_export_record


def _unscored(n: int) -> dict:
    return {
        "id": f"u{n}",
        "title": f"Visual {n}",
        "origin": "visual-highlight",
        "scenes": [{"id": f"su{n}", "label": f"u{n}", "start": n * 35.0, "end": n * 35.0 + 25.0}],
    }


def _instrumented_auto_fixture(monkeypatch, base_drafts, platforms, *, max_clips=None, features=None):
    state = {
        "drafts": [],
        "jobs": [],
        "output_variants": [],
        "analysis": {"status": "completed", "run_id": "run1"},
        "generation": {
            "status": "screening",
            "attempt_id": "att1",
            "requested_platforms": list(platforms),
            "features": dict(features or {}),
            **({"max_clips": max_clips} if max_clips is not None else {}),
        },
        "attempts": [{"id": "att1", "kind": "generation", "status": "running", "plan_id": "plan1"}],
        "plan": {"id": "plan1", "version": 1, "status": "confirmed", "route": "content"},
    }
    _patch_store(monkeypatch, state)
    monkeypatch.setattr(jobs, "source", lambda _pid: Path("/tmp/fake.mp4"))
    monkeypatch.setattr(jobs, "_known_source_duration", lambda _v: 1200.0)
    monkeypatch.setattr(jobs, "_content_drafts", lambda *_a, **_kw: ([dict(d) for d in base_drafts], [], {}))
    monkeypatch.setattr(jobs, "_source_has_burned_subtitles", lambda *_: False)
    monkeypatch.setattr(jobs, "_apply_packaging", lambda _p, value, *_: value)
    monkeypatch.setattr(jobs, "mark_project", lambda *_a, **_k: None)
    monkeypatch.setattr(jobs, "capture_studio_exception", lambda *_: None)

    calls = {"framing": 0, "packaging_items": 0, "posts_items": 0}

    def spy_framing(_p, value, *_a):
        calls["framing"] += 1
        return value, "full_frame"

    def spy_prefetch(_p, items, *_a):
        calls["packaging_items"] += len(items)

    def spy_posts(_p, items, *_a):
        calls["posts_items"] += len(items)
        return {}

    monkeypatch.setattr(jobs, "_apply_framing", spy_framing)
    monkeypatch.setattr(jobs, "_prefetch_packaging", spy_prefetch)
    monkeypatch.setattr(jobs, "_posts_for", spy_posts)

    exports = []

    def export(_pid, draft, *, _variant_identity, **kwargs):
        job = queued_export_record(state, draft, f"job{len(exports)}", _variant_identity)
        exports.append(draft)
        return job

    monkeypatch.setattr(jobs, "export", export)
    return state, exports, calls


@pytest.mark.parametrize("max_clips,expected_queued", [(1, 1), (3, 3), (None, 9)])
def test_single_platform_9_scored_candidates_enforces_max_clips_before_expensive_steps(
    monkeypatch, max_clips, expected_queued
):
    drafts = [_base(i, (i + 1) / 10.0) for i in range(9)]
    state, exports, calls = _instrumented_auto_fixture(monkeypatch, drafts, ["douyin"], max_clips=max_clips)
    jobs._auto_generate("p1", {})

    queued = [v for v in state["output_variants"] if v["status"] == "queued"]
    on_demand = [v for v in state["output_variants"] if v["status"] == "on_demand"]
    assert len(queued) == expected_queued
    assert len(on_demand) == 9 - expected_queued
    assert len(exports) == expected_queued
    # Expensive framing / packaging / post-copy must ONLY run for queued clips (0 calls for on_demand!)
    assert calls["framing"] == expected_queued
    assert calls["packaging_items"] == expected_queued
    assert calls["posts_items"] == expected_queued


def test_unscored_visual_highlights_respect_explicit_max_clips_1(monkeypatch):
    """9 unscored candidates with explicit max_clips=1 must queue ONLY 1, never all 9."""
    drafts = [_unscored(i) for i in range(9)]
    state, exports, calls = _instrumented_auto_fixture(monkeypatch, drafts, ["douyin"], max_clips=1)
    jobs._auto_generate("p1", {})

    queued = [v for v in state["output_variants"] if v["status"] == "queued"]
    on_demand = [v for v in state["output_variants"] if v["status"] == "on_demand"]
    assert len(queued) == 1
    assert len(on_demand) == 8
    assert len(exports) == 1
    assert calls["framing"] == 1
    assert calls["packaging_items"] == 1
    assert calls["posts_items"] == 1


def test_multi_platform_mixed_short_and_long_preserves_long_eligibility_under_budget(monkeypatch):
    """10 short high-score + 11th long low-score on tiktok + youtube_long: youtube_long must NOT be starved."""
    drafts = [_base(i, 1.0 - i * 0.01) for i in range(10)] + [_long(10, 0.1)]
    state, exports, calls = _instrumented_auto_fixture(
        monkeypatch, drafts, ["tiktok", "youtube_long"], max_clips=2
    )
    jobs._auto_generate("p1", {})

    queued = [v for v in state["output_variants"] if v["status"] == "queued"]
    queued_by_platform = {}
    for v in queued:
        queued_by_platform.setdefault(v["strategy_id"], []).append(v)

    # youtube_long MUST get its 1 eligible long clip!
    assert len(queued_by_platform.get("youtube_long", [])) == 1
    # tiktok gets at most 2 queued variants (from the <=2 selected independent clips)
    assert 1 <= len(queued_by_platform.get("tiktok", [])) <= 2
    # Total unique source clips selected must be <= max_clips (2)
    draft_by_id = {d["id"]: d for d in state["drafts"]}
    unique_starts = {round(draft_by_id[v["draft_id"]]["scenes"][0]["start"], 2) for v in queued}
    assert len(unique_starts) <= 2


def test_budget_rescue_outputs_respects_explicit_max_clips(monkeypatch):
    """Timeout rescue path (_build_budget_rescue_outputs) must also enforce generation['max_clips']."""
    from backend.services.studio import production_checkpoint

    rescue_drafts = [_base(i, 0.5) for i in range(6)]
    monkeypatch.setattr(
        production_checkpoint,
        "build_budget_rescue_drafts",
        lambda *_a, **_kw: (rescue_drafts, [], {}, "local_fallback"),
    )
    monkeypatch.setattr(jobs, "_fit_platform_limit", lambda _p, v, _s: (v, None))
    monkeypatch.setattr(store, "now", lambda: "2026-12-21T00:00:00Z")

    generation = {"features": {}, "max_clips": 1}
    derived, variants, *_ = jobs._build_budget_rescue_outputs(
        "p1", {}, Path("/tmp/fake.mp4"), generation, ["douyin"], {"outro_enabled": True}
    )
    assert len(derived) == 6
    assert sum(1 for v in variants if v["status"] == "queued") == 1
    assert sum(1 for v in variants if v["status"] == "on_demand") == 5


def test_render_limit_reads_explicit_max_clips_and_preserves_legacy_defaults():
    assert jobs._render_limit({}) == jobs.AUTO_RENDER_LIMIT
    assert jobs._render_limit({"render_top_first": "top3"}) == 3
    assert jobs._render_limit({}, {"max_clips": 1}) == 1
    assert jobs._render_limit({"render_top_first": "top3"}, {"max_clips": 2}) == 2
    assert jobs._render_limit({"render_top_first": "top3"}, {"max_clips": None}) == 3


def test_inspect_project_persists_max_clips_into_generation(monkeypatch, tmp_path):
    """ImportOptions(max_clips=1) must persist generation['max_clips'] = 1 so _auto_generate enforces it."""
    from backend.services.studio import readiness

    monkeypatch.setenv("AUTOCLIP_DATA_DIR", str(tmp_path))
    saved: dict = {}

    def fake_write(_pid, state):
        saved.clear()
        saved.update(state)

    monkeypatch.setattr(readiness, "ensure_analysis_usable", lambda: None)
    monkeypatch.setattr(store, "recover", lambda _pid: {})
    monkeypatch.setattr(store, "write", fake_write)
    monkeypatch.setattr(jobs, "_prepare_speaker_framing", lambda *_a, **_kw: None)
    monkeypatch.setattr(jobs.executor, "submit", lambda *_a, **_kw: None)

    options = ImportOptions(auto_start=True, platforms=["douyin"], max_clips=1)
    jobs.inspect_project("p-persist", options, features={})
    assert saved["generation"].get("max_clips") == 1
