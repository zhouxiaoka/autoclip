"""Regression tests for turnkey MCP Agent ecosystem: list_recordings, gaming/window params, MCP prompts, Cursor rule & recipes."""
import asyncio
import os
from pathlib import Path

import pytest

from backend import mcp_server
from backend.services import mcp_telemetry
from backend.services.studio.models import ImportOptions

ROOT = Path(__file__).resolve().parents[2]


def test_list_recordings_discovers_sorted_recent_videos_and_filters_by_age(tmp_path):
    old_vid = tmp_path / "old_stream.mkv"
    new_vid = tmp_path / "last_night_obs.mp4"
    ignored = tmp_path / "notes.txt"
    old_vid.write_bytes(b"0" * 2048)
    new_vid.write_bytes(b"1" * 4096)
    ignored.write_text("not a video", encoding="utf-8")

    # Set old_vid mtime to 72 hours ago
    now = new_vid.stat().st_mtime
    os.utime(old_vid, (now - 72 * 3600, now - 72 * 3600))

    res_all = mcp_server.list_recordings(directory=str(tmp_path), limit=10)
    assert res_all["ok"] is True
    assert [r["name"] for r in res_all["recordings"]] == ["last_night_obs.mp4", "old_stream.mkv"]
    assert res_all["recordings"][0]["path"] == str(new_vid.resolve())

    res_recent = mcp_server.list_recordings(directory=str(tmp_path), limit=10, since_hours=24)
    assert res_recent["ok"] is True
    assert [r["name"] for r in res_recent["recordings"]] == ["last_night_obs.mp4"]


def test_list_recordings_registered_in_mcp_telemetry_and_tool_list():
    assert "list_recordings" in mcp_telemetry.TOOLS
    tools = asyncio.run(mcp_server.server.list_tools())
    names = {t.name for t in tools}
    assert "list_recordings" in names


def test_import_options_accepts_max_clips_and_portrait_layout():
    opts = ImportOptions(
        platforms=["youtube_shorts"],
        goal="highlight",
        replay_source="obs",
        max_clips=5,
        portrait_layout="crop",
    )
    assert opts.goal == "highlight"
    assert opts.replay_source == "obs"
    assert opts.max_clips == 5
    assert opts.portrait_layout == "crop"


def test_start_quick_output_forwards_gaming_highlight_window_and_max_clips(tmp_path, monkeypatch):
    video = tmp_path / "obs_3h.mkv"
    video.write_bytes(b"fake")
    captured = {}

    def fake_start(source, platforms, **kwargs):
        captured["source"] = source
        captured["platforms"] = platforms
        captured["kwargs"] = kwargs
        return "proj-obs-1"

    monkeypatch.setattr("backend.services.quick_output_runner.start", fake_start)
    monkeypatch.setattr("backend.services.mcp_jobs.write_job", lambda *a, **kw: None)
    monkeypatch.setattr("backend.services.mcp_jobs.read_job", lambda *a, **kw: {"started_at": "2026-12-01T00:00:00Z"})

    res = mcp_server.start_quick_output(
        source=str(video),
        platforms=["youtube_shorts"],
        instruction="找出所有团灭和尖叫的片段",
        template="street",
        goal="highlight",
        replay_source="obs",
        max_clips=5,
        start_sec=3600.0,
        end_sec=7200.0,
        portrait_layout="crop",
    )
    assert res["ok"] is True
    assert res["project_id"] == "proj-obs-1"
    assert captured["kwargs"]["goal"] == "highlight"
    assert captured["kwargs"]["replay_source"] == "obs"
    assert captured["kwargs"]["max_clips"] == 5
    assert captured["kwargs"]["start_sec"] == 3600.0
    assert captured["kwargs"]["end_sec"] == 7200.0
    assert captured["kwargs"]["portrait_layout"] == "crop"


def test_mcp_server_exposes_turnkey_prompt_recipes():
    prompts = asyncio.run(mcp_server.server.list_prompts())
    names = {p.name for p in prompts}
    expected = {
        "clip_obs_gaming_highlights",
        "clip_podcast_to_shorts",
        "clip_zero_api_key",
        "clone_viral_style",
        "batch_repurpose_folder",
    }
    assert expected <= names


@pytest.mark.stdlib_only
def test_cursor_rule_and_prompt_recipes_exist():
    cursor_rule = ROOT / ".cursor/rules/autoclip.mdc"
    recipes = ROOT / "skills/autoclip/references/recipes.md"
    assert cursor_rule.is_file()
    assert recipes.is_file()
    rule_text = cursor_rule.read_text(encoding="utf-8")
    assert "list_recordings" in rule_text and "start_quick_output" in rule_text
    recipes_text = recipes.read_text(encoding="utf-8")
    assert "OBS" in recipes_text and "prepare_media" in recipes_text
