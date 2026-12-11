"""Backend unit tests for Smart Range Picker (chapters metadata + start_sec/end_sec range options)."""
from __future__ import annotations

import pytest
from fastapi import HTTPException

from backend.api.v1.studio_routes.intake import _build_import_options
from backend.services.studio.jobs_parts import ingest


def test_extract_chapters_filters_invalid_clamps_and_sorts():
    info = {
        "chapters": [
            {"title": "Part B", "start_time": 600, "end_time": 1200},
            {"title": "Part A", "start_time": 0, "end_time": 600},
            {"title": "  ", "start_time": 1200, "end_time": 1500},  # empty title ignored
            {"title": "Zero", "start_time": 500, "end_time": 500},  # zero length ignored
            {"title": "Out of bounds", "start_time": 1200, "end_time": 9999},  # clamped to duration
        ]
    }
    chapters = ingest._extract_chapters(info, duration=1500)
    assert chapters == [
        {"title": "Part A", "start_sec": 0.0, "end_sec": 600.0},
        {"title": "Part B", "start_sec": 600.0, "end_sec": 1200.0},
        {"title": "Out of bounds", "start_sec": 1200.0, "end_sec": 1500.0},
    ]


def test_inspect_url_returns_chapters_and_duration_sec(monkeypatch):
    fake_info = {
        "title": "Karpathy Agents 2026",
        "duration": 8060,
        "chapters": [
            {"title": "Intro", "start_time": 0, "end_time": 860},
            {"title": "Why AI Products Fail Early", "start_time": 860, "end_time": 2890},
        ],
        "language": "en",
        "formats": [{"height": 1080, "acodec": "mp4a.40.2"}],
        "thumbnail": "https://img.youtube.com/vi/abc/hqdefault.jpg",
    }
    monkeypatch.setattr(
        "backend.utils.download_recovery.extract_info_with_recovery",
        lambda _url, _opts: fake_info,
    )
    meta = ingest.inspect_url("https://www.youtube.com/watch?v=abc123")
    assert meta["duration"] == 8060.0
    assert meta["duration_sec"] == 8060.0
    assert len(meta["chapters"]) == 2
    assert meta["chapters"][1] == {
        "title": "Why AI Products Fail Early",
        "start_sec": 860.0,
        "end_sec": 2890.0,
    }


def test_build_import_options_maps_source_window_and_rejects_inverted_range():
    opts = _build_import_options(
        source_window_start=860,
        source_window_end=4920,
        goal="auto",
        language="source",
    )
    assert opts.source_window is not None
    assert opts.source_window.start == 860.0
    assert opts.source_window.end == 4920.0

    full = _build_import_options(
        source_window_start=None,
        source_window_end=None,
        goal="auto",
        language="source",
    )
    assert full.source_window is None

    with pytest.raises(HTTPException) as exc:
        _build_import_options(
            source_window_start=2000,
            source_window_end=1000,
            goal="auto",
            language="source",
        )
    assert exc.value.status_code == 422
