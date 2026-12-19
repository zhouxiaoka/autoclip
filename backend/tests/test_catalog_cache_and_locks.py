"""Tests for 10k-scale catalog/registry mtime caches and per-template write locks (PR B)."""
from __future__ import annotations

import json
import os
import shutil
from pathlib import Path

from backend.services.studio.templates import catalog, registry


def test_read_cached_catalog_uses_mtime_memory_cache_and_invalidates_on_change(tmp_path: Path, monkeypatch):
    catalog.clear_catalog_memory_cache()
    cache_file = tmp_path / '.catalog-cache.json'
    payload_v1 = {
        'etag': '"v1"',
        'fetched_at': 1000.0,
        'manifest': {'schema_version': 1, 'updated_at': '2026-01-01', 'templates': []},
    }
    cache_file.write_text(json.dumps(payload_v1), encoding='utf-8')

    validate_calls = 0
    orig_validate = catalog.CatalogManifest.model_validate

    def _counting_validate(data, *args, **kwargs):
        nonlocal validate_calls
        validate_calls += 1
        return orig_validate(data, *args, **kwargs)

    monkeypatch.setattr(catalog.CatalogManifest, 'model_validate', _counting_validate)

    m1, meta1 = catalog.read_cached_catalog(user_root=tmp_path)
    m2, meta2 = catalog.read_cached_catalog(user_root=tmp_path)
    assert m1 is not None and m2 is m1
    assert meta1['etag'] == '"v1"' and meta2['etag'] == '"v1"'
    assert validate_calls == 1, 'Second read with unchanged mtime/size must hit in-memory cache'

    # Mutate file content & bump mtime -> cache must invalidate immediately
    payload_v2 = {
        'etag': '"v2-longer"',
        'fetched_at': 2000.0,
        'manifest': {'schema_version': 1, 'updated_at': '2026-02-01', 'templates': []},
    }
    cache_file.write_text(json.dumps(payload_v2), encoding='utf-8')
    st = cache_file.stat()
    os.utime(cache_file, ns=(st.st_atime_ns, st.st_mtime_ns + 1_000_000))

    m3, meta3 = catalog.read_cached_catalog(user_root=tmp_path)
    assert m3 is not None and meta3['etag'] == '"v2-longer"'
    assert validate_calls == 2


def test_load_user_templates_caches_by_folder_fingerprint_and_invalidates(tmp_path: Path, monkeypatch):
    registry.clear_user_templates_cache()
    # Copy a real built-in template into tmp_path as a user template
    src = registry.ASSET_ROOT / 'editorial'
    dst = tmp_path / 'editorial'
    shutil.copytree(src, dst)

    load_calls = 0
    orig_load_folder = registry.load_folder

    def _counting_load(folder: Path):
        nonlocal load_calls
        load_calls += 1
        return orig_load_folder(folder)

    monkeypatch.setattr(registry, 'load_folder', _counting_load)

    first = registry.load_user_templates(tmp_path)
    second = registry.load_user_templates(tmp_path)
    assert 'editorial' in first and 'editorial' in second
    assert load_calls == 1, 'Repeated scan with unchanged mtimes must hit memory cache'

    # Touch template.yaml mtime -> must re-scan
    yaml_path = dst / 'template.yaml'
    st = yaml_path.stat()
    os.utime(yaml_path, ns=(st.st_atime_ns, st.st_mtime_ns + 2_000_000))

    third = registry.load_user_templates(tmp_path)
    assert 'editorial' in third
    assert load_calls == 2


def test_template_write_lock_is_per_slug_and_reentrant():
    lock_a1 = catalog.template_write_lock('depth_billboard')
    lock_a2 = catalog.template_write_lock('DEPTH_BILLBOARD')
    lock_b = catalog.template_write_lock('editorial')
    assert lock_a1 is lock_a2
    assert lock_a1 is not lock_b
    with lock_a1:
        with lock_a2:
            assert True
