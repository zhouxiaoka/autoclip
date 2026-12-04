"""v1.6.9 Nuke #2 (PR-3, #801): Progress-heartbeat keep-alive budget, long-video scaling, and vision timeout step-down."""
from __future__ import annotations

import json
import pytest

from backend.core import job_budget
from backend.services.studio import intelligence


def test_progress_heartbeat_extends_active_budget_up_to_hard_ceiling(monkeypatch):
    clock = [1000.0]
    monkeypatch.setattr(job_budget.time, 'monotonic', lambda: clock[0])
    monkeypatch.setattr(job_budget, '_is_local_analysis_provider', lambda: False)

    with job_budget.bound_clip_job():
        # Advance 15 minutes into the 20m default cloud budget
        clock[0] += 15 * 60
        assert job_budget.clip_job_read_timeout(600) == pytest.approx(5 * 60)

        # Forward progress refreshes the idle window (+15m -> 30m total, bounded by 60m hard ceiling)
        job_budget.touch_clip_job_progress()
        assert job_budget.clip_job_read_timeout(600) == pytest.approx(600.0)

        # Keep making progress every 10m past original 20m wall-clock (e.g. 35m total) -> still alive
        clock[0] += 10 * 60  # 25m elapsed
        job_budget.touch_clip_job_progress()
        clock[0] += 10 * 60  # 35m elapsed
        job_budget.touch_clip_job_progress()
        assert job_budget.budget_expired() is False

        # Hard ceiling (60m for cloud) is still strictly enforced even with repeated heartbeats
        clock[0] += 30 * 60  # 65m total elapsed
        job_budget.touch_clip_job_progress()
        assert job_budget.budget_expired() is True


def test_explicit_tight_and_step_budgets_are_never_extended_by_heartbeat(monkeypatch):
    clock = [500.0]
    monkeypatch.setattr(job_budget.time, 'monotonic', lambda: clock[0])

    with job_budget.bound_clip_job(seconds=10.0):
        clock[0] += 8.0
        job_budget.touch_clip_job_progress()
        assert job_budget.clip_job_read_timeout(600) == pytest.approx(2.0)

        with job_budget.clip_step_budget(1.0):
            clock[0] += 0.5
            job_budget.touch_clip_job_progress()
            assert job_budget.clip_job_read_timeout(600) == pytest.approx(0.5)


def test_adapt_clip_job_for_duration_scales_long_videos_and_keeps_short_default(monkeypatch):
    clock = [2000.0]
    monkeypatch.setattr(job_budget.time, 'monotonic', lambda: clock[0])
    monkeypatch.setattr(job_budget, '_is_local_analysis_provider', lambda: False)

    # Normal <1h video keeps 20m default
    assert job_budget.clip_job_budget_seconds(local=False, source_duration_sec=1800) == 20 * 60
    # 2.5h video (#801) scales above 20m without exceeding 60m ceiling
    scaled = job_budget.clip_job_budget_seconds(local=False, source_duration_sec=9000)
    assert 20 * 60 < scaled <= 60 * 60

    with job_budget.bound_clip_job():
        job_budget.adapt_clip_job_for_duration(9000)
        clock[0] += 22 * 60  # would have tripped fixed 20m cap
        assert job_budget.budget_expired() is False

    # Adapting an already-expired budget must NOT revive it
    with job_budget.bound_clip_job():
        clock[0] += 20 * 60 + 1
        assert job_budget.budget_expired() is True
        job_budget.adapt_clip_job_for_duration(9000)
        assert job_budget.budget_expired() is True


def test_vision_call_steps_down_heavy_frames_once_on_timeout(monkeypatch):
    monkeypatch.setattr('backend.core.model_recovery.remember_model', lambda *a, **k: None)
    monkeypatch.setattr('backend.core.model_recovery.remembered_model', lambda *a, **k: None)

    seen_image_counts: list[int] = []

    class FakeResp:
        headers = {'Content-Type': 'application/json'}
        status = 200
        _buf = json.dumps({
            'choices': [{'message': {'content': '{"events":[]}'}, 'finish_reason': 'stop'}],
            'usage': {'prompt_tokens': 10, 'completion_tokens': 5},
        }).encode('utf-8')
        _pos = 0

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self, n=-1):
            if n is None or n < 0:
                chunk, self._pos = self._buf[self._pos:], len(self._buf)
                return chunk
            chunk = self._buf[self._pos:self._pos + n]
            self._pos += len(chunk)
            return chunk

    def fake_urlopen(req, timeout=0):
        payload = json.loads(req.data.decode('utf-8'))
        parts = payload['messages'][0]['content']
        imgs = [p for p in parts if isinstance(p, dict) and p.get('type') == 'image_url']
        seen_image_counts.append(len(imgs))
        if len(seen_image_counts) == 1:
            raise TimeoutError('read timed out')
        return FakeResp()

    monkeypatch.setattr(intelligence.urllib.request, 'urlopen', fake_urlopen)

    content = [{'type': 'text', 'text': 'Find highlights'}]
    for i in range(24):
        content.append({'type': 'text', 'text': f't={i * 5}s'})
        content.append({'type': 'image_url', 'image_url': {'url': f'data:image/jpeg;base64,img{i}'}})

    cfg = {'base_url': 'https://example.invalid/v1', 'api_key': 'sk-test', 'model': 'gemini-3.8-flash', 'timeout': 60}
    result = intelligence.vision_call(content, config=cfg)
    assert result == {'events': []}
    assert len(seen_image_counts) == 2
    assert seen_image_counts[0] == 24
    assert 10 <= seen_image_counts[1] <= 14


def test_vision_call_at_preserves_legacy_callable_compatibility_and_indexed_phase_stepdown(monkeypatch):
    from backend.services.studio import intelligence

    # Legacy single-arg monkeypatch (e.g. promo test) must not fail with unexpected keyword arg
    monkeypatch.setattr(intelligence, "vision_call", lambda content: {"ok": len(content)})
    assert intelligence.vision_call_at("promo", [{"type": "text", "text": "hi"}]) == {"ok": 1}

    # Kwargs-aware callable receives allow_frame_stepdown=True for scan/refine and False for indexed phases
    seen: list[tuple[str, dict]] = []

    def spy_vision(content, *, allow_event_list=False, allow_frame_stepdown=True):
        seen.append(("call", {"allow_event_list": allow_event_list, "allow_frame_stepdown": allow_frame_stepdown}))
        return {"events": []}

    monkeypatch.setattr(intelligence, "vision_call", spy_vision)
    intelligence.vision_call_at("scan", [])
    intelligence.vision_call_at("game_outcomes", [])
    assert seen == [
        ("call", {"allow_event_list": True, "allow_frame_stepdown": True}),
        ("call", {"allow_event_list": False, "allow_frame_stepdown": False}),
    ]
