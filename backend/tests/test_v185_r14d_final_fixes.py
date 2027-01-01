"""Regression and real-subprocess tests for v1.8.5 Round 14d final fixes.

Covers:
1. C1 (`clean_head.mp4` `visual-promo` + speech SRT + `interview_zh` classic packaging):
   sets `packaging.tags_enabled = False` on untouched speech-backed `visual-promo` drafts
   so `packaging_render.scene_ass` burns zero mid-frame blue/purple italic tags, while
   preserving normal interview drafts, user-edited drafts (`revision > 1`), silent
   `visual-promo`, and Round 8c `full_frame_captions` hard-sub clips.
2. B1 (CLI `cmd_produce` interpreter-shutdown race with `automotion_auto_executor`):
   `wait_for_project_automotion` returns immediately when idle and blocks until
   progressive/running AutoMotion finishes; verified end-to-end in a real Python
   subprocess executing `cmd_produce` with an async background `automotion_auto_executor`
   task that schedules nested futures before process exit.
"""
from __future__ import annotations

import json
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

# Initialize studio jobs facade before importing jobs_parts submodules.
import backend.services.studio.jobs as _studio_jobs
from backend.services.studio import packaging_render
from backend.services.studio.jobs_parts.automotion_beta import (
    _register_active_run,
    _unregister_active_run,
    wait_for_project_automotion,
)
from backend.services.studio.jobs_parts.content_analysis import _apply_strategy


# ── Fix 1: visual-promo + speech SRT disables classic packaging floating tags ─

def _interview_zh_packaging() -> dict:
    return {
        'version': 2,
        'template': 'interview_zh',
        'style': 'classic',
        'audience_language': 'zh',
        'source_language': 'zh',
        'burned_captions': False,
        'captions_enabled': False,
        'tags_enabled': True,
        'title_lines': ['提问版'],
        'cues': [
            {'start': 0.5, 'end': 3.5, 'text': '其实我们正处在十年的起点。', 'original': ''},
            {'start': 4.5, 'end': 8.0, 'text': '真正的难点是持续学习和执行。', 'original': ''},
        ],
        'tags': [
            {'at': 0.7, 'text': '十年才刚起步'},
            {'at': 4.7, 'text': '难在持续学习和执行'},
        ],
    }


def test_r14d_1_visual_promo_speech_disables_packaging_tags_and_emits_zero_tag_ass():
    raw_draft = {
        'id': 'vp-clean-head',
        'title': '提问版',
        'hook': '十年才刚起步',
        'scenes': [{'id': 's1', 'start': 0.0, 'end': 10.0, 'label': 'intro'}],
        'aspect': 'portrait',
        'layout': 'crop',
        'title_style': 'comic',
        'title_template_version': 6,
        'subtitles': False,
        'origin': 'visual-promo',
        'revision': 1,
        'packaging': _interview_zh_packaging(),
    }
    adapted = _apply_strategy(
        raw_draft,
        'xiaohongshu',
        source_lang='zh',
        framing='speaker',
        burned_subtitles=False,
        output_captions=True,
        has_speech_subtitles=True,
    )
    assert adapted.subtitles is True
    assert adapted.hook == ''
    assert adapted.packaging is not None
    assert adapted.packaging.captions_enabled is True
    assert adapted.packaging.tags_enabled is False

    # Verify packaging_render emits speech captions and ZERO floating emphasis tags.
    ass_text = packaging_render.scene_ass(
        adapted.packaging,
        adapted.scenes,
        0,
        layout=adapted.layout,
        width=1080,
        height=1920,
    )
    assert '其实我们正处在十年的起点' in ass_text
    assert '十年才刚起步' not in ass_text
    assert '难在持续学习和执行' not in ass_text


def test_r14d_1_preserves_normal_interview_user_edited_silent_and_r8c():
    # Normal interview draft (non-visual-promo) keeps tags_enabled=True
    normal = {
        'id': 'normal-interview',
        'title': '访谈片段',
        'hook': '',
        'scenes': [{'id': 's1', 'start': 0.0, 'end': 10.0, 'label': 'intro'}],
        'aspect': 'portrait',
        'layout': 'crop',
        'subtitles': True,
        'origin': 'content',
        'revision': 1,
        'packaging': _interview_zh_packaging(),
    }
    adapted_normal = _apply_strategy(
        normal,
        'xiaohongshu',
        source_lang='zh',
        framing='speaker',
        burned_subtitles=False,
        output_captions=True,
        has_speech_subtitles=True,
    )
    assert adapted_normal.packaging is not None
    assert adapted_normal.packaging.tags_enabled is True

    # User-edited visual-promo (revision > 1) keeps explicit tags_enabled=True
    edited = {
        **normal,
        'id': 'vp-edited',
        'origin': 'visual-promo',
        'revision': 2,
        'subtitles': True,
        'packaging': {**_interview_zh_packaging(), 'captions_enabled': True, 'tags_enabled': True},
    }
    adapted_edited = _apply_strategy(
        edited,
        'xiaohongshu',
        source_lang='zh',
        framing='speaker',
        burned_subtitles=False,
        output_captions=True,
        has_speech_subtitles=True,
    )
    assert adapted_edited.packaging is not None
    assert adapted_edited.packaging.tags_enabled is True

    # Silent visual-promo (no speech SRT) keeps subtitles=False and tags_enabled=True
    silent = {
        **normal,
        'id': 'vp-silent',
        'origin': 'visual-promo',
        'hook': '十年才刚起步',
        'subtitles': False,
        'packaging': {**_interview_zh_packaging(), 'cues': []},
    }
    adapted_silent = _apply_strategy(
        silent,
        'xiaohongshu',
        source_lang='zh',
        framing='speaker',
        burned_subtitles=False,
        output_captions=True,
        has_speech_subtitles=False,
    )
    assert adapted_silent.subtitles is False
    assert adapted_silent.hook == '十年才刚起步'
    assert adapted_silent.packaging is not None
    assert adapted_silent.packaging.tags_enabled is True

    # Round 8c burned-in hard-sub keeps subtitles=False (zero double subtitles)
    r8c = {
        **normal,
        'id': 'vp-r8c',
        'origin': 'visual-promo',
        'subtitles': False,
        'packaging': {**_interview_zh_packaging(), 'burned_captions': True},
    }
    adapted_r8c = _apply_strategy(
        r8c,
        'xiaohongshu',
        source_lang='zh',
        framing='full_frame_captions',
        burned_subtitles=True,
        output_captions=True,
        has_speech_subtitles=True,
    )
    assert adapted_r8c.subtitles is False


# ── Fix 2: wait_for_project_automotion + real subprocess cmd_produce drain ───

def test_r14d_2_wait_for_project_automotion_returns_immediately_when_idle(monkeypatch):
    monkeypatch.setattr(_studio_jobs.store, 'read', lambda _pid: {'generation': {}, 'output_variants': []})
    t0 = time.monotonic()
    assert wait_for_project_automotion('proj-idle', timeout_sec=5.0, poll_interval=0.05) is True
    assert time.monotonic() - t0 < 0.2


def test_r14d_2_wait_for_project_automotion_waits_for_running_only_without_pending_flags(monkeypatch):
    token = 'tok-r14d-running-only'
    _register_active_run(token)
    state = {
        'generation': {},
        'output_variants': [
            {
                'id': 'v1',
                'automotion_beta': {
                    'status': 'running',
                    'instance': _studio_jobs.store.INSTANCE,
                    '_run_token': token,
                },
            }
        ],
    }
    calls = {'n': 0}

    def flaky_read(_pid):
        calls['n'] += 1
        if calls['n'] == 2:
            raise PermissionError('transient lock')
        return state

    monkeypatch.setattr(_studio_jobs.store, 'read', flaky_read)

    def settle():
        time.sleep(0.15)
        state['output_variants'][0]['automotion_beta']['status'] = 'enhanced'
        _unregister_active_run(token)

    t = threading.Thread(target=settle, daemon=True)
    t.start()
    try:
        t0 = time.monotonic()
        assert wait_for_project_automotion('proj-running-only', timeout_sec=5.0, poll_interval=0.03) is True
        assert time.monotonic() - t0 >= 0.12
    finally:
        _unregister_active_run(token)
        t.join(timeout=2.0)


def test_r14d_2_wait_for_project_automotion_waits_for_pending_and_running(monkeypatch):
    token = 'tok-r14d-wait'
    _register_active_run(token)
    state = {
        'generation': {
            'automotion_auto_pending': True,
            'automotion_auto_pending_ids': ['v1'],
            'automotion_auto_instance': _studio_jobs.store.INSTANCE,
        },
        'output_variants': [
            {
                'id': 'v1',
                'automotion_beta': {
                    'status': 'running',
                    'instance': _studio_jobs.store.INSTANCE,
                    '_run_token': token,
                },
            }
        ],
    }
    monkeypatch.setattr(_studio_jobs.store, 'read', lambda _pid: state)

    def settle():
        time.sleep(0.15)
        state['generation']['automotion_auto_pending'] = False
        state['generation']['automotion_auto_pending_ids'] = []
        state['output_variants'][0]['automotion_beta']['status'] = 'enhanced'
        _unregister_active_run(token)

    t = threading.Thread(target=settle, daemon=True)
    t.start()
    try:
        t0 = time.monotonic()
        assert wait_for_project_automotion('proj-busy', timeout_sec=5.0, poll_interval=0.03) is True
        assert time.monotonic() - t0 >= 0.12
    finally:
        _unregister_active_run(token)
        t.join(timeout=2.0)


def test_r14d_2_real_subprocess_cmd_produce_drains_automotion_before_interpreter_shutdown(tmp_path: Path):
    """Real subprocess executing `cmd_produce` must wait for `automotion_auto_executor` before exit."""
    marker = tmp_path / 'automotion_result.json'
    script = f"""
import argparse, asyncio, concurrent.futures, json, time
from pathlib import Path
from backend.cli_parts.run_commands import cmd_produce
from backend.services import mcp_telemetry, quick_output_runner as quick
from backend.services.studio import jobs as studio_jobs
from backend.services.studio.jobs_parts.automotion_beta import _register_active_run, _unregister_active_run

marker = Path({str(marker)!r})
token = "subproc-am-tok"
state = {{
    "generation": {{
        "status": "completed",
        "automotion_auto_pending": True,
        "automotion_auto_pending_ids": ["v1"],
        "automotion_auto_instance": studio_jobs.store.INSTANCE,
    }},
    "output_variants": [{{
        "id": "v1",
        "automotion_beta": {{
            "status": "running",
            "trigger": "auto",
            "instance": studio_jobs.store.INSTANCE,
            "_run_token": token,
        }},
    }}],
}}

studio_jobs.store.read = lambda _pid: state
mcp_telemetry.record = lambda *a, **kw: None

def _bg_automotion():
    _register_active_run(token)
    try:
        time.sleep(0.35)
        # Exercise nested asyncio + ThreadPoolExecutor scheduling (the exact path that
        # raises `RuntimeError: cannot schedule new futures after interpreter shutdown`
        # if cmd_produce exits before AutoMotion settles).
        async def _inner():
            loop = asyncio.get_running_loop()
            with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
                return await loop.run_in_executor(pool, lambda: "enhanced")
        res = asyncio.run(_inner())
        state["generation"]["automotion_auto_pending"] = False
        state["generation"]["automotion_auto_pending_ids"] = []
        state["output_variants"][0]["automotion_beta"]["status"] = res
        marker.write_text(json.dumps({{"status": res}}), encoding="utf-8")
    finally:
        _unregister_active_run(token)

quick.start = lambda *a, **kw: "proj-subproc"
def _fake_wait(pid, timeout=None):
    studio_jobs.automotion_auto_executor.submit(_bg_automotion)
    return {{"status": "completed", "project_id": pid, "timed_out": False}}
quick.wait = _fake_wait

args = argparse.Namespace(
    source="dummy.mp4",
    platform=["douyin"],
    name="test",
    srt=None,
    instruction="",
    browser=None,
    portrait_style=None,
    template=None,
    timeout=60,
    json=True,
)
raise SystemExit(cmd_produce(args))
"""
    proc = subprocess.run(
        [sys.executable, '-c', script],
        capture_output=True,
        text=True,
        encoding='utf-8',
        errors='replace',
        stdin=subprocess.DEVNULL,
        timeout=30,
    )
    assert proc.returncode == 0, f'stderr={proc.stderr}\nstdout={proc.stdout}'
    assert 'cannot schedule new futures after interpreter shutdown' not in proc.stderr
    assert marker.is_file(), f'Background automotion task did not finish before exit! stderr={proc.stderr}'
    assert json.loads(marker.read_text(encoding='utf-8')) == {'status': 'enhanced'}
