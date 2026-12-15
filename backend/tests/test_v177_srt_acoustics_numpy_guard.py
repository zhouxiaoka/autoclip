"""Regression tests for PYTHON-FASTAPI-CQ: broken numpy guard in srt_acoustics & clip_finder v2 fallback."""
from __future__ import annotations

import builtins
import importlib
import sys
import types
from pathlib import Path

import pytest

from backend.pipeline import clip_finder


def _load_srt_acoustics_fresh(monkeypatch, *, fake_numpy=None, import_error: Exception | None = None):
    mod_name = 'backend.pipeline.editorial_v2.discourse_index_parts.srt_acoustics'
    di_name = 'backend.pipeline.editorial_v2.discourse_index'
    saved_srt = sys.modules.pop(mod_name, None)
    saved_di = sys.modules.pop(di_name, None)
    saved_np = sys.modules.get('numpy')

    real_import = builtins.__import__

    def _guarded_import(name, globals=None, locals=None, fromlist=(), level=0):
        if name == 'numpy' and import_error is not None:
            raise import_error
        return real_import(name, globals, locals, fromlist, level)

    try:
        if fake_numpy is not None:
            monkeypatch.setitem(sys.modules, 'numpy', fake_numpy)
        elif import_error is not None:
            monkeypatch.delitem(sys.modules, 'numpy', raising=False)
            monkeypatch.setattr(builtins, '__import__', _guarded_import)

        loaded = importlib.import_module(mod_name)
        return loaded
    finally:
        # Restore original modules cleanly so subsequent tests keep real numpy
        sys.modules.pop(mod_name, None)
        sys.modules.pop(di_name, None)
        if saved_np is not None:
            sys.modules['numpy'] = saved_np
        else:
            sys.modules.pop('numpy', None)
        if saved_srt is not None:
            sys.modules[mod_name] = saved_srt
        if saved_di is not None:
            sys.modules[di_name] = saved_di


def test_srt_acoustics_survives_broken_numpy_missing_fft_attribute(monkeypatch, tmp_path: Path):
    """Exact PYTHON-FASTAPI-CQ reproduction: numpy exists as a broken stub without .fft."""

    class _BrokenArray:
        def astype(self, _dtype):
            return self

    broken_np = types.ModuleType('numpy')
    broken_np.float32 = float
    broken_np.hanning = lambda _n: _BrokenArray()
    # Deliberately omit `fft` so `np.fft.rfftfreq(...)` raises AttributeError

    mod = _load_srt_acoustics_fresh(monkeypatch, fake_numpy=broken_np)

    assert mod.np is None
    assert mod._F0_WINDOW is None
    assert mod._F0_FREQS is None
    assert mod._F0_LOW_MASK is None
    assert mod._F0_MID_MASK is None
    assert mod._F0_HIGH_MASK is None

    # Ensure acoustic helpers degrade cleanly to non-acoustic defaults
    fake_di = types.SimpleNamespace(np=None)
    monkeypatch.setattr(mod, '_di', lambda: fake_di)
    dummy_media = tmp_path / 'sample.mp4'
    dummy_media.write_bytes(b'fake')
    assert mod.build_voice_valley_index(dummy_media) == ([], 0.0, None)
    assert mod._extract_6d_acoustic_features([], 0.0, 2.0) is None
    assert mod._cluster_acoustic_speakers([[0.0] * 6] * 5) == ([''] * 5, 0.0)


def test_srt_acoustics_survives_numpy_oserror_on_import(monkeypatch):
    """Corrupt native DLL in portable Windows numpy raises OSError during import."""
    mod = _load_srt_acoustics_fresh(monkeypatch, import_error=OSError('DLL load failed while importing _multiarray_umath'))

    assert mod.np is None
    assert mod._F0_WINDOW is None
    assert mod._F0_FREQS is None


@pytest.mark.parametrize(
    'exc',
    [
        AttributeError("module 'numpy' has no attribute 'fft'"),
        ImportError('DLL load failed while importing _multiarray_umath'),
    ],
)
def test_clip_finder_falls_back_to_v1_on_optional_dependency_errors(monkeypatch, exc: Exception):
    monkeypatch.delenv(clip_finder.CLIP_ENGINE_ENV, raising=False)
    expected_v1 = [{'start': 0.0, 'end': 30.0, 'title': 'fallback clip'}]

    def _boom(*_args, **_kwargs):
        raise exc

    monkeypatch.setattr(clip_finder, 'find_editorial_clips', _boom)
    monkeypatch.setattr(clip_finder, 'find_clips', lambda *_a, **_kw: expected_v1)

    clips, meta = clip_finder.find_clips_with_fallback([{'start': 0.0, 'end': 5.0, 'text': 'hello'}], lambda *_a: None)
    assert clips == expected_v1
    assert meta == {'clip_engine': 'v1', 'fallback_to_v1': True}


def test_clip_finder_does_not_swallow_transport_runtime_errors(monkeypatch):
    monkeypatch.delenv(clip_finder.CLIP_ENGINE_ENV, raising=False)

    def _transport_fail(*_args, **_kwargs):
        raise RuntimeError('upstream timeout')

    monkeypatch.setattr(clip_finder, 'find_editorial_clips', _transport_fail)

    with pytest.raises(RuntimeError, match='upstream timeout'):
        clip_finder.find_clips_with_fallback([{'start': 0.0, 'end': 5.0, 'text': 'hello'}], lambda *_a: None)
