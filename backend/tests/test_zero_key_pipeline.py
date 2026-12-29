"""Tests for Track 2: zero-LLM split MCP / CLI pipeline (prepare_media + render_from_plan)."""
from __future__ import annotations

import json
import zipfile
from pathlib import Path
from unittest.mock import Mock

import pytest

from backend import cli, mcp_server
from backend.services import zero_key_pipeline


def test_parse_srt_cues(tmp_path):
    srt = tmp_path / "sample.srt"
    srt.write_text(
        "1\n00:00:01,500 --> 00:00:04,250\n第一句字幕\n\n"
        "2\n00:00:05,000 --> 00:00:09,000\nSecond line\ncontinued\n",
        encoding="utf-8",
    )
    cues = zero_key_pipeline.parse_srt_cues(srt)
    assert cues == [
        {"index": 1, "start": 1.5, "end": 4.25, "text": "第一句字幕"},
        {"index": 2, "start": 5.0, "end": 9.0, "text": "Second line continued"},
    ]


def test_prepare_media_rejects_non_https_and_unknown_hosts():
    with pytest.raises(ValueError, match="HTTPS"):
        zero_key_pipeline.prepare_media("http://www.youtube.com/watch?v=abc")
    with pytest.raises(ValueError, match="HTTPS"):
        zero_key_pipeline.prepare_media("https://example.com/video.mp4")


def test_prepare_media_and_render_from_plan_zero_llm(tmp_path, monkeypatch):
    monkeypatch.setenv("AUTOCLIP_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("AUTOCLIP_APP_DIR", str(tmp_path / "data"))

    # Make sure no LLM provider can ever be touched during zero-key pipeline.
    from backend.core import llm_manager

    def _forbid_llm(*args, **kwargs):
        raise AssertionError("Zero-key pipeline must never invoke LLMManager!")

    monkeypatch.setattr(llm_manager, "get_llm_manager", _forbid_llm)

    video = tmp_path / "talk.mp4"
    video.write_bytes(b"fake-mp4-bytes")
    srt = tmp_path / "talk.srt"
    srt.write_text(
        "1\n00:00:00,000 --> 00:00:12,000\nWelcome to AutoClip zero-key mode.\n\n"
        "2\n00:00:12,500 --> 00:00:30,000\nThis clip needs zero API keys.\n",
        encoding="utf-8",
    )

    from backend.services.studio import render as studio_render, store

    monkeypatch.setattr(studio_render, "_probe", lambda _p: {"duration": 60.0, "width": 1920, "height": 1080, "fps": 30})

    prepared = zero_key_pipeline.prepare_media(str(video), srt_path=str(srt), transcribe=False)
    assert prepared["ok"] is True
    assert prepared["llm_calls"] == 0
    assert prepared["cue_count"] == 2
    assert prepared["duration_sec"] == 60.0
    assert prepared["transcript_preview"][0]["text"] == "Welcome to AutoClip zero-key mode."

    project_id = prepared["project_id"]

    # Stub render_draft + local cover so test runs fast without requiring ffmpeg binary.
    captured_drafts = []

    def _fake_render_draft(pid, vid, draft, job_id, progress, **kwargs):
        captured_drafts.append(draft)
        out = store.directory(pid) / "output" / "studio" / f"{job_id}.mp4"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(b"rendered-mp4")
        return {"job_id": job_id, "duration": 10.0}

    def _fake_local_cover(vid, at_sec, title, strategy_id, dst):
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_bytes(b"fake-jpg")
        return dst

    monkeypatch.setattr(studio_render, "render_draft", _fake_render_draft)
    monkeypatch.setattr(zero_key_pipeline, "_render_local_cover", _fake_local_cover)

    rendered = zero_key_pipeline.render_from_plan(
        project_id,
        {
            "platforms": ["douyin", "shorts"],
            "clips": [
                {
                    "id": "hook1",
                    "title": "Zero API Key Clipping",
                    "start": 1.0,
                    "end": 12.0,
                    "hook": "No API Key Needed",
                    "caption": "Generated via host subscription",
                    "tags": ["AutoClip", "MCP"],
                }
            ],
        },
        export_kits=True,
    )
    assert rendered["ok"] is True
    assert rendered["llm_calls"] == 0
    assert rendered["clip_count"] == 2
    assert len(captured_drafts) == 2
    assert all(d.language == "source" for d in captured_drafts)
    for item in rendered["outputs"]:
        assert Path(item["video_path"]).is_file()
        assert Path(item["cover_path"]).is_file()
        assert Path(item["kit_path"]).is_file()
        with zipfile.ZipFile(item["kit_path"]) as zf:
            assert len(zf.namelist()) >= 2


def test_render_from_plan_rejects_out_of_bounds_clip(tmp_path, monkeypatch):
    monkeypatch.setenv("AUTOCLIP_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("AUTOCLIP_APP_DIR", str(tmp_path / "data"))
    video = tmp_path / "short.mp4"
    video.write_bytes(b"fake")
    from backend.services.studio import render as studio_render

    monkeypatch.setattr(studio_render, "_probe", lambda _p: {"duration": 15.0, "width": 1280, "height": 720, "fps": 30})
    prepared = zero_key_pipeline.prepare_media(str(video), transcribe=False)

    with pytest.raises(ValueError, match="超出视频时长"):
        zero_key_pipeline.render_from_plan(
            prepared["project_id"],
            {"clips": [{"title": "Too late", "start": 20.0, "end": 25.0}]},
        )


@pytest.fixture
def render_plan_project(tmp_path, monkeypatch):
    from backend.services.studio import render as studio_render, store

    monkeypatch.setenv("AUTOCLIP_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("AUTOCLIP_APP_DIR", str(tmp_path / "data"))
    project_id = "render-preflight"
    project_dir = store.directory(project_id)
    video = project_dir / "raw" / "input.mp4"
    video.parent.mkdir(parents=True)
    video.write_bytes(b"fake-mp4-bytes")
    monkeypatch.setattr(zero_key_pipeline, "_render_local_cover", Mock(return_value=None))
    monkeypatch.setattr(studio_render.audio, "has_audio", lambda _p: False)
    monkeypatch.setattr(studio_render, "resolve_cjk_font", lambda: None)
    encode = Mock(return_value={})
    monkeypatch.setattr(studio_render, "_encode_draft", encode)
    return project_id, project_dir, encode


@pytest.mark.parametrize(
    ("extra_clips", "platforms", "duration", "error"),
    [
        pytest.param(
            [{"id": "late", "title": "Too late", "start": 20.0, "end": 25.0}],
            ["douyin"],
            15.0,
            "切片 late 起点.*超出视频时长",
            id="later-clip-out-of-bounds",
        ),
        pytest.param(
            [],
            ["douyin", "unknown-platform"],
            15.0,
            "未知平台策略: unknown-platform",
            id="later-platform-unknown",
        ),
        pytest.param(
            [{"title": "Unclampable tail", "start": 14.95, "end": 15.45}],
            ["douyin"],
            15.0,
            "镜头超出原视频时长",
            id="later-clip-cannot-be-clamped",
        ),
        pytest.param(
            [
                {
                    "title": "Scenes exceed the duration limit",
                    "scenes": [{"start": 1, "end": 901}, {"start": 1000, "end": 1901}],
                },
            ],
            ["douyin"],
            2000.0,
            "单条成片不能超过 30 分钟",
            id="later-clip-over-duration-limit",
        ),
    ],
)
def test_render_from_plan_rejects_invalid_plan_before_rendering(
    render_plan_project, monkeypatch, extra_clips, platforms, duration, error
):
    from backend.services.studio import render as studio_render

    project_id, project_dir, _ = render_plan_project
    monkeypatch.setattr(
        studio_render, "_probe", lambda _p: {"duration": duration, "video_duration": duration}
    )
    render_draft = Mock(wraps=studio_render.render_draft)
    monkeypatch.setattr(studio_render, "render_draft", render_draft)

    with pytest.raises(ValueError, match=error):
        zero_key_pipeline.render_from_plan(
            project_id,
            {
                "clips": [{"title": "First clip", "start": 1.0, "end": 5.0}, *extra_clips],
                "platforms": platforms,
                "subtitles": False,
            },
        )

    render_draft.assert_not_called()
    assert not (project_dir / "output").exists()


def test_render_from_plan_keeps_tail_that_studio_can_clamp(render_plan_project, monkeypatch):
    from backend.services.studio import render as studio_render

    project_id, _, encode = render_plan_project
    monkeypatch.setattr(
        studio_render, "_probe", lambda _p: {"duration": 15.0, "video_duration": 15.0}
    )

    result = zero_key_pipeline.render_from_plan(
        project_id,
        {
            "clips": [{"title": "Clamped tail", "start": 14.0, "end": 15.4}],
            "subtitles": False,
        },
        export_kits=False,
    )

    assert result["clip_count"] == 1
    encode.assert_called_once()
    scene, = encode.call_args.args[2].scenes
    assert (scene.start, scene.end) == (14.0, 15.0)


def test_mcp_and_cli_expose_zero_key_tools():
    res = mcp_server.prepare_media_tool("/nonexistent/video.mp4")
    assert res["ok"] is False
    assert res["error_code"] == "invalid_input"
    assert res["llm_calls"] == 0

    parser = cli.build_parser()
    args_ingest = parser.parse_args(["ingest", "/tmp/a.mp4", "--no-transcribe"])
    assert args_ingest.func is cli.cmd_ingest
    args_render = parser.parse_args(["render", "proj-1", "--plan", "/tmp/plan.json", "--platform", "shorts"])
    assert args_render.func is cli.cmd_render


def test_mcp_env_api_key_ignores_unexpanded_placeholders(monkeypatch):
    from backend import mcp_server

    monkeypatch.setenv("AUTOCLIP_API_KEY", "${AUTOCLIP_API_KEY}")
    assert mcp_server._env_api_key() is None
    monkeypatch.setenv("AUTOCLIP_API_KEY", "   ")
    assert mcp_server._env_api_key() is None
    monkeypatch.setenv("AUTOCLIP_API_KEY", "sk-real-key")
    assert mcp_server._env_api_key() == "sk-real-key"


def test_render_from_plan_exports_kit_when_tempdir_is_on_another_filesystem(tmp_path, monkeypatch):
    import errno
    import os
    from backend.services.studio import publish_kit, render as studio_render, store

    monkeypatch.setenv("AUTOCLIP_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("AUTOCLIP_APP_DIR", str(tmp_path / "data"))

    other_fs_tmp = tmp_path / "container-tmp"
    other_fs_tmp.mkdir()
    monkeypatch.setattr(publish_kit.tempfile, "tempdir", str(other_fs_tmp))

    video = tmp_path / "talk.mp4"
    video.write_bytes(b"fake-mp4-bytes")
    monkeypatch.setattr(studio_render, "_probe", lambda _p: {"duration": 60.0, "width": 1920, "height": 1080, "fps": 30})
    prepared = zero_key_pipeline.prepare_media(str(video), transcribe=False)

    def _fake_render_draft(pid, vid, draft, job_id, progress, **kwargs):
        out = store.directory(pid) / "output" / "studio" / f"{job_id}.mp4"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(b"rendered-mp4")
        return {"job_id": job_id, "duration": 10.0}

    monkeypatch.setattr(studio_render, "render_draft", _fake_render_draft)
    monkeypatch.setattr(zero_key_pipeline, "_render_local_cover", lambda *a, **kw: None)

    real_replace = os.replace

    def _cross_fs_replace(src, dst):
        if Path(src).resolve().parent != Path(dst).resolve().parent:
            raise OSError(errno.EXDEV, "Invalid cross-device link", str(src), None, str(dst))
        return real_replace(src, dst)

    monkeypatch.setattr(os, "replace", _cross_fs_replace)

    rendered = zero_key_pipeline.render_from_plan(
        prepared["project_id"],
        {
            "platforms": ["shorts"],
            "clips": [{"id": "c1", "title": "Docker Clip", "start": 1.0, "end": 12.0}],
        },
        export_kits=True,
    )
    kit_path = Path(rendered["outputs"][0]["kit_path"])
    assert kit_path.is_file()
    with zipfile.ZipFile(kit_path) as zf:
        assert zf.read("Docker Clip.mp4") == b"rendered-mp4"
    assert list(other_fs_tmp.iterdir()) == []
    assert [p.name for p in kit_path.parent.iterdir()] == [kit_path.name]


@pytest.mark.parametrize(("portrait_layout", "expected"), [(None, "crop"), ("crop", "crop"), ("blur", "blur")])
def test_render_from_plan_portrait_layout(tmp_path, monkeypatch, portrait_layout, expected):
    from backend.services.studio import render as studio_render
    from backend.services.studio import store

    monkeypatch.setenv("AUTOCLIP_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("AUTOCLIP_APP_DIR", str(tmp_path / "data"))
    video = tmp_path / "slides.mp4"
    video.write_bytes(b"fake")
    monkeypatch.setattr(studio_render, "_probe", lambda _p: {"duration": 60.0, "width": 1920, "height": 1080, "fps": 30})
    prepared = zero_key_pipeline.prepare_media(str(video), transcribe=False)

    layouts: dict[str, str] = {}

    def _fake_render_draft(pid, vid, draft, job_id, progress, **kwargs):
        layouts[draft.aspect] = draft.layout
        out = store.directory(pid) / "output" / "studio" / f"{job_id}.mp4"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(b"rendered")
        return {"job_id": job_id}

    monkeypatch.setattr(studio_render, "render_draft", _fake_render_draft)
    monkeypatch.setattr(zero_key_pipeline, "_render_local_cover", lambda *a, **kw: None)
    plan = {"platforms": ["shorts", "youtube_long"], "clips": [{"title": "Chart", "start": 1.0, "end": 9.0}]}
    if portrait_layout:
        plan["portrait_layout"] = portrait_layout

    zero_key_pipeline.render_from_plan(prepared["project_id"], plan, export_kits=False)

    assert layouts["portrait"] == expected
    assert layouts["landscape"] == "fit"


def test_render_from_plan_rejects_unknown_portrait_layout(tmp_path, monkeypatch):
    with pytest.raises(ValueError):
        zero_key_pipeline.ExternalRenderPlan.model_validate(
            {"clips": [{"title": "x", "start": 0.0, "end": 5.0}], "portrait_layout": "stretch"}
        )


def test_cli_render_forwards_portrait_layout(tmp_path, monkeypatch, capsys):
    plan = tmp_path / "plan.json"
    plan.write_text(json.dumps({"clips": [{"title": "x", "start": 0.0, "end": 5.0}]}), encoding="utf-8")
    seen = {}
    monkeypatch.setattr(
        zero_key_pipeline, "render_from_plan", lambda pid, data, export_kits=True: seen.update(data) or {"ok": True}
    )
    args = cli.build_parser().parse_args(["render", "proj-1", "--plan", str(plan), "--portrait-layout", "blur"])
    assert args.func(args) == 0
    assert seen["portrait_layout"] == "blur"


def test_mcp_render_from_plan_forwards_portrait_layout(monkeypatch):
    seen = {}
    monkeypatch.setattr(
        zero_key_pipeline, "render_from_plan", lambda pid, data, export_kits=True: seen.update(data) or {"ok": True}
    )
    mcp_server.render_from_plan_tool("proj-1", [{"title": "x", "start": 0.0, "end": 5.0}], portrait_layout="blur")
    assert seen["portrait_layout"] == "blur"


@pytest.mark.parametrize(
    ("payload", "enabled", "template", "mode"),
    [
        ("One short line\n一句话", True, "editorial", "bilingual"),
        ("One short line\ncontinued here", True, "editorial", "single"),
        ("One short line\n一句话", False, "editorial", "single"),
        ("One short line\n一句话", True, "classic", "single"),
    ],
)
def test_imported_subtitle_mode(render_plan_project, monkeypatch, payload, enabled, template, mode):
    from backend.services.studio import render as studio_render

    project_id, root, encode = render_plan_project
    monkeypatch.setattr(studio_render, "_probe", lambda _p: {"duration": 15., "video_duration": 15.})
    (root / "raw" / "input.srt").write_text(
        f"1\n00:00:00,000 --> 00:00:03,000\n{payload}\n", encoding="utf-8"
    )
    zero_key_pipeline.render_from_plan(
        project_id,
        {
            "clips": [{"title": "Imported", "start": 0., "end": 3.}],
            "subtitles": enabled,
            "template": template,
            "platforms": ["douyin"],
        },
        export_kits=False,
    )
    draft = encode.call_args.args[2]
    assert draft.subtitle_mode == mode
    assert draft.subtitles == enabled
