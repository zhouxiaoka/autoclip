"""Regression tests for v1.8.5 Batch 1 reliability fixes:

1. PYTHON-FASTAPI-F9: KeyError on variant['branding'] in _dispatch_pending_variants.
2. PYTHON-FASTAPI-FB: ValidationError in _local_speaker_framing on rescreen extra draft keys.
3. PYTHON-FASTAPI-FG: AttributeError in workspace.correct_plan when smart_import is non-dict.
4. PYTHON-FASTAPI-FE: OSError in failure_attribution._api_types when ssl/openai import fails.
5. Issue #1470: stdin=subprocess.DEVNULL in whisper_runtime._probe_runtime_import & whisper_clock._spawn_whisper_worker.
6. Proxy IPv6 Fake-IP allowlist (fc00::/18, 2001:db8::/32) while keeping real loopback/ULA/link-local blocked.
"""

from __future__ import annotations

import builtins
import socket
import subprocess
import sys
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace

import pytest

from backend.api.v1.studio_routes import editor_export, workspace
from backend.core import failure_attribution
from backend.core.failure_codes import UserFacingError
from backend.services import whisper_runtime
from backend.services.studio import jobs as studio_jobs
from backend.services.studio.jobs_parts import framing_packaging, variants
from backend.services.studio.models import ImportOptions
from backend.services.studio.templates.cloner_parts.media_and_vision import (
    validate_public_reference_url,
)
from backend.utils.speech_parts import whisper_clock


# ---------------------------------------------------------------------------
# 1. PYTHON-FASTAPI-F9: missing 'branding' key on legacy variant
# ---------------------------------------------------------------------------


def test_dispatch_pending_variants_handles_missing_or_none_branding(monkeypatch: pytest.MonkeyPatch):
    state = {
        'output_variants': [
            {'id': 'v_missing', 'draft_id': 'd1', 'status': 'queued'},
            {'id': 'v_none', 'draft_id': 'd1', 'status': 'queued', 'branding': None},
        ],
        'drafts': [
            {
                'id': 'd1',
                'title': 'Legacy Draft',
                'scenes': [{'id': 's1', 'start': 0.0, 'end': 10.0, 'label': 'intro'}],
                'score': 0.88,  # rescreen extra key should also be tolerated
            }
        ],
        'generation': {'status': 'rendering'},
    }
    exported: list[dict] = []

    fake_store = SimpleNamespace(
        read=lambda _pid: state,
        change=lambda _pid, fn: fn(state),
        variant_identity=lambda v: (v['id'], 1),
        claim_render=lambda _d, ident: ident,
        remember_render_link=lambda *_a, **_kw: None,
        bind_render=lambda *_a, **_kw: None,
        settle_attempt=lambda *_a, **_kw: None,
        raise_owned_read_error=lambda _e: None,
    )

    def _fake_export(project_id, draft, *, brand_outro=False, _variant_identity=None, **_kw):
        exported.append({'draft_id': draft.id, 'brand_outro': brand_outro})
        return {'job_id': f'job-{_variant_identity[0]}'}

    fake_facade = SimpleNamespace(
        store=fake_store,
        export=_fake_export,
        template_export_kwargs=lambda _v: {},
        capture_studio_exception=lambda *_a, **_kw: None,
        _finish_generation=lambda _d: None,
        sync_project_completion=lambda _pid: None,
    )
    monkeypatch.setattr(variants, 'jobs_facade', lambda: fake_facade)

    variants._dispatch_pending_variants('proj_f9')
    assert len(exported) == 2
    assert all(row['brand_outro'] is True for row in exported)


# ---------------------------------------------------------------------------
# 2. PYTHON-FASTAPI-FB: extra rescreen keys in _local_speaker_framing & editor
# ---------------------------------------------------------------------------


def test_local_speaker_framing_tolerates_rescreen_extra_keys(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    from backend.services import publish_export
    from backend.services.studio import framing

    monkeypatch.setattr(framing, 'is_installed', lambda: True)
    monkeypatch.setattr(publish_export, '_probe', lambda _v: {'width': 1920, 'height': 1080})
    monkeypatch.setattr(framing, 'scan_speakers', lambda _v, _s: {})
    monkeypatch.setattr(
        framing,
        'auto_frame',
        lambda _v, draft, _w, _h, **_kw: {
            'scenes': [{'id': draft.scenes[0].id, 'faces': [], 'framing_source': None}]
        },
    )
    monkeypatch.setattr(framing_packaging, 'jobs_facade', lambda: SimpleNamespace(monotonic=lambda: 0.0, sleep=lambda _s: None))

    rescreen_draft = {
        'id': 'rescreen-1-deadbeef',
        'title': 'Rescreened Clip',
        'scenes': [{'id': 's1', 'start': 0.0, 'end': 10.0, 'label': 'seg'}],
        'score': 0.91,
        'rescreen_round': 1,
        'reason': 'strong hook',
    }
    scenes, mode = framing_packaging._local_speaker_framing(
        rescreen_draft, tmp_path / 'src.mp4', window=None, wait_sec=1, scans={}, cues=[]
    )
    assert scenes is None
    assert mode == 'full_frame'

    # Persisted draft loader in editor_export also tolerates rescreen extra keys
    validated = editor_export._validate_stored_draft(rescreen_draft)
    assert validated.id == 'rescreen-1-deadbeef'


# ---------------------------------------------------------------------------
# 3. PYTHON-FASTAPI-FG: non-dict smart_import in workspace.correct_plan
# ---------------------------------------------------------------------------


def test_correct_plan_handles_non_dict_smart_import(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    src_video = tmp_path / 'video.mp4'
    src_video.write_bytes(b'mp4')

    project = SimpleNamespace(
        id='proj_fg',
        processing_config={'smart_import': 'corrupted-legacy-string'},
        project_metadata={},
    )
    fake_db = SimpleNamespace(commit=lambda: None)
    fake_studio = SimpleNamespace(
        project_or_404=lambda _pid, _db: project,
        store=SimpleNamespace(lock=nullcontext(), recover=lambda _pid: {'analysis': {'status': 'completed'}}),
        jobs=SimpleNamespace(
            source=lambda _pid: src_video,
            cancel_project=lambda _pid: None,
            inspect_project=lambda _pid, _body, _url, _browser: 'run-fg-1',
        ),
        call=lambda fn, *args, **kwargs: fn(*args, **kwargs),
    )

    from backend.services.studio import preflight

    monkeypatch.setattr(workspace, '_studio', lambda: fake_studio)
    monkeypatch.setattr(preflight, 'check', lambda _inp: None)

    body = ImportOptions(platforms=['douyin'])
    res = workspace.correct_plan('proj_fg', body, db=fake_db)
    assert res == {'ok': True, 'analysis_run_id': 'run-fg-1'}
    assert isinstance(project.processing_config['smart_import'], dict)


# ---------------------------------------------------------------------------
# 4. PYTHON-FASTAPI-FE: OSError during openai/ssl import in failure_attribution
# ---------------------------------------------------------------------------


def test_failure_attribution_api_types_survives_windows_ssl_oserror(monkeypatch: pytest.MonkeyPatch):
    real_import = builtins.__import__

    def _broken_openai_import(name, *args, **kwargs):
        if name == 'openai' or name.startswith('openai.'):
            raise OSError('ssl._load_windows_store_certs failed')
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, '__import__', _broken_openai_import)
    monkeypatch.delitem(sys.modules, 'openai', raising=False)

    assert failure_attribution._api_types() == ()
    cls = failure_attribution.classify_failure(RuntimeError('local boom'))
    assert cls.kind == failure_attribution.FailureKind.LOCAL


# ---------------------------------------------------------------------------
# 5. Issue #1470: stdin=subprocess.DEVNULL for Whisper subprocesses
# ---------------------------------------------------------------------------


def test_whisper_probe_and_worker_pass_stdin_devnull(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    # A. whisper_runtime._probe_runtime_import
    monkeypatch.delenv('AUTOCLIP_WHISPER_IN_PROCESS', raising=False)
    monkeypatch.delitem(sys.modules, whisper_runtime.WHISPER_IMPORT_NAME, raising=False)
    monkeypatch.setattr(whisper_runtime, '_probe_cache', None)
    monkeypatch.setattr(whisper_runtime, 'get_install_dir', lambda: tmp_path)

    import importlib.util

    monkeypatch.setattr(importlib.util, 'find_spec', lambda name: object() if name == whisper_runtime.WHISPER_IMPORT_NAME else None)

    probe_kwargs: dict = {}

    def _fake_run(cmd, **kwargs):
        probe_kwargs.update(kwargs)
        return subprocess.CompletedProcess(cmd, 0, '', '')

    monkeypatch.setattr(whisper_runtime.subprocess, 'run', _fake_run)
    whisper_runtime._probe_runtime_import()
    assert probe_kwargs.get('stdin') is subprocess.DEVNULL

    # B. whisper_clock._spawn_whisper_worker
    popen_kwargs: dict = {}

    class _FakeProc:
        pid = 12345

    def _fake_popen(cmd, **kwargs):
        popen_kwargs.update(kwargs)
        return _FakeProc()

    from backend.services import child_guard

    monkeypatch.setattr(whisper_clock.subprocess, 'Popen', _fake_popen)
    monkeypatch.setattr(child_guard, 'track', lambda proc, _kind: proc)
    monkeypatch.setattr(child_guard, 'popen_kwargs', lambda: {})

    whisper_clock._spawn_whisper_worker(['python', 'whisper_worker.py'], env={'A': '1'})
    assert popen_kwargs.get('stdin') is subprocess.DEVNULL


# ---------------------------------------------------------------------------
# 6. Proxy IPv6 Fake-IP allowlist (symmetry with IPv4 198.18.0.0/15)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize('fake_ip6', ['2001:2::1', 'fc00::1', 'fc00:1234::abcd', '2001:db8::1'])
def test_validate_public_reference_url_allows_proxy_ipv6_fake_ip_dns(
    fake_ip6: str, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setattr(
        socket,
        'getaddrinfo',
        lambda host, port, type=0: [(socket.AF_INET6, socket.SOCK_STREAM, 6, '', (fake_ip6, 443, 0, 0))],
    )
    url = 'https://www.youtube.com/watch?v=dQw4w9WgXcQ'
    assert validate_public_reference_url(url) == url


@pytest.mark.parametrize(
    'blocked_ip6',
    [
        '::1',                     # IPv6 loopback
        'fe80::1',                 # IPv6 link-local
        'fd12:3456:789a::1',       # Real ULA private LAN (fd00::/8)
        '::ffff:127.0.0.1',        # IPv4-mapped loopback
        '::ffff:169.254.169.254',  # IPv4-mapped cloud metadata
    ],
)
def test_validate_public_reference_url_still_blocks_real_private_ipv6(
    blocked_ip6: str, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setattr(
        socket,
        'getaddrinfo',
        lambda host, port, type=0: [(socket.AF_INET6, socket.SOCK_STREAM, 6, '', (blocked_ip6, 443, 0, 0))],
    )
    with pytest.raises(UserFacingError):
        validate_public_reference_url('https://rebind.attacker.example/v.mp4')


@pytest.mark.parametrize('literal_url', ['https://[fc00::1]/v.mp4', 'https://[2001:2::1]/v.mp4'])
def test_validate_public_reference_url_blocks_literal_fake_ip6_url(literal_url: str):
    with pytest.raises(UserFacingError):
        validate_public_reference_url(literal_url)
