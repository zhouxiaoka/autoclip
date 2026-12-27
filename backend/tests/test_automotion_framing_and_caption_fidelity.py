"""AutoMotion Beta must preserve draft framing (crop_track/crop_x/blur) and caption settings.

Regression coverage for:
- `_render_clean_layered_plate` ignoring `crop_track`, `crop_x`, and `blur` foreground bounds
  because `publish_export._build_filter` only emits a static center crop.
- Multi-scene `plate_concat.txt` failing when the temp directory path contains an apostrophe.
- `_run_automotion_beta_job` omitting `strip_caption_punctuation`, `subtitle_mode`, and
  `caption_appearance` when building occupancy fill and capturing the final HTML overlay.
"""
from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

from backend.services.studio import jobs, overlay_fill, packaging_html, store
from backend.services.studio.automotion import ink_bridge, ink_render
from backend.services.studio.jobs_parts import automotion_beta as ab
from backend.services.studio.models import CaptionAppearance, CropPoint, Draft, Packaging, Scene


def test_clean_layered_plate_applies_speaker_crop_track_and_manual_crop_x(tmp_path, monkeypatch):
    video = tmp_path / "src.mp4"
    video.write_bytes(b"video")
    dest = tmp_path / "plate.mp4"
    draft = Draft(
        id="d-crop",
        title="Tracked Interview",
        aspect="portrait",
        layout="crop",
        crop_x=0.35,
        language="zh",
        subtitles=True,
        original_audio=True,
        scenes=[
            Scene(
                id="s1",
                start=0.0,
                end=5.0,
                crop_track=[
                    CropPoint(start=0.0, crop_x=0.22, mode="crop"),
                    CropPoint(start=2.5, crop_x=0.78, mode="crop"),
                ],
            ),
            Scene(id="s2", start=6.0, end=9.0, crop_x=0.81),
        ],
    )
    monkeypatch.setattr("backend.services.publish_export._probe", lambda _v: {"width": 1920, "height": 1080, "audio": True})
    monkeypatch.setattr("backend.services.studio.audio.has_audio", lambda _v: True)

    seen_cmds: list[list[str]] = []

    def fake_run(cmd, **kwargs):
        seen_cmds.append(list(cmd))
        Path(cmd[-1]).write_bytes(b"fake-mp4")
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr("backend.core.project_cancellation.run", fake_run)
    monkeypatch.setattr("backend.core.project_cancellation.checkpoint", lambda *_a, **_k: None)

    ab._render_clean_layered_plate(
        "proj-crop",
        video,
        draft,
        dest,
        width=1080,
        height=1920,
        fps=30,
        total_frames=240,
    )

    scene1_fc = seen_cmds[0][seen_cmds[0].index("-filter_complex") + 1]
    scene2_fc = seen_cmds[1][seen_cmds[1].index("-filter_complex") + 1]
    assert "0.22" in scene1_fc and "0.78" in scene1_fc and "if(lt(t," in scene1_fc
    assert "0.81" in scene2_fc


def test_clean_layered_plate_normalizes_blur_foreground_scale(tmp_path, monkeypatch):
    video = tmp_path / "src.mp4"
    video.write_bytes(b"video")
    dest = tmp_path / "plate.mp4"
    draft = Draft(
        id="d-blur",
        title="Blur Demo",
        aspect="portrait",
        layout="blur",
        language="zh",
        subtitles=True,
        original_audio=True,
        scenes=[Scene(id="s1", start=0.0, end=4.0)],
    )
    monkeypatch.setattr("backend.services.publish_export._probe", lambda _v: {"width": 1080, "height": 1920, "audio": True})
    monkeypatch.setattr("backend.services.studio.audio.has_audio", lambda _v: True)

    seen_cmds: list[list[str]] = []

    def fake_run(cmd, **kwargs):
        seen_cmds.append(list(cmd))
        Path(cmd[-1]).write_bytes(b"fake-mp4")
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr("backend.core.project_cancellation.run", fake_run)
    monkeypatch.setattr("backend.core.project_cancellation.checkpoint", lambda *_a, **_k: None)

    ab._render_clean_layered_plate(
        "proj-blur",
        video,
        draft,
        dest,
        width=1080,
        height=1920,
        fps=30,
        total_frames=120,
    )

    fc = seen_cmds[0][seen_cmds[0].index("-filter_complex") + 1]
    assert "[fg]scale=1080:1920:force_original_aspect_ratio=decrease" in fc
    assert "[fg]scale=1080:-2[" not in fc


def test_clean_layered_plate_quotes_apostrophe_paths_in_concat_list(tmp_path, monkeypatch):
    video = tmp_path / "src.mp4"
    video.write_bytes(b"video")
    work_dir = tmp_path / "O'Brien's Temp"
    work_dir.mkdir(parents=True)
    dest = work_dir / "plate.mp4"
    draft = Draft(
        id="d-quote",
        title="Apostrophe Path",
        aspect="portrait",
        layout="fit",
        language="zh",
        subtitles=True,
        original_audio=False,
        scenes=[
            Scene(id="s1", start=0.0, end=2.0),
            Scene(id="s2", start=3.0, end=5.0),
        ],
    )
    monkeypatch.setattr("backend.services.publish_export._probe", lambda _v: {"width": 1920, "height": 1080, "audio": False})
    monkeypatch.setattr("backend.services.studio.audio.has_audio", lambda _v: False)

    def fake_run(cmd, **kwargs):
        Path(cmd[-1]).write_bytes(b"fake-mp4")
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr("backend.core.project_cancellation.run", fake_run)
    monkeypatch.setattr("backend.core.project_cancellation.checkpoint", lambda *_a, **_k: None)

    ab._render_clean_layered_plate(
        "proj-quote",
        video,
        draft,
        dest,
        width=1080,
        height=1920,
        fps=30,
        total_frames=120,
    )

    concat_text = (work_dir / "plate_concat.txt").read_text(encoding="utf-8")
    expected_first = f"file {packaging_html.concat_quote(work_dir / 'plate_scene_000.mp4')}"
    assert expected_first in concat_text
    assert f"file '{(work_dir / 'plate_scene_000.mp4').as_posix()}'" not in concat_text


def test_automotion_beta_forwards_caption_appearance_subtitle_mode_and_punctuation_to_overlay(tmp_path, monkeypatch):
    pid = "proj_am_captions"
    vid = "var_am_captions"
    orig_job_id = "orig_job_captions"

    project_dir = tmp_path / "projects" / pid
    (project_dir / "raw").mkdir(parents=True, exist_ok=True)
    (project_dir / "output" / "studio").mkdir(parents=True, exist_ok=True)
    video = project_dir / "raw" / "input.mp4"
    video.write_bytes(b"fake-src")
    (project_dir / "output" / "studio" / f"{orig_job_id}.mp4").write_bytes(b"orig-mp4")

    appearance = CaptionAppearance(
        font_preset="serif",
        size_preset="large",
        color_preset="warm_gold",
        position_preset="upper",
    )
    draft = Draft(
        id="draft_am_cap",
        title="Caption Fidelity",
        aspect="portrait",
        layout="crop",
        language="zh",
        subtitles=True,
        strip_caption_punctuation=True,
        subtitle_mode="single",
        caption_appearance=appearance,
        html_template="editorial",
        scenes=[
            Scene(
                id="sc1",
                start=0.0,
                end=8.0,
                shot_states=[
                    {
                        "start": 0.0,
                        "end": 8.0,
                        "shot_type": "closeup",
                        "narrative_role": "speaking",
                        "protected": False,
                        "confidence": 0.9,
                    }
                ],
            )
        ],
        packaging=Packaging(
            template="interview_zh",
            audience_language="zh",
            source_language="en",
            title_lines=["标题"],
            captions_enabled=True,
            cues=[
                {"start": 0.5, "end": 4.0, "text": "核心增长达到三倍。", "source_text": "Growth reached 3x."},
                {"start": 4.2, "end": 7.5, "text": "效率提升百分之八十。", "source_text": "Efficiency rose 80%."},
            ],
        ),
    )

    monkeypatch.setattr(store, "directory", lambda p: tmp_path / "projects" / p)
    monkeypatch.setattr(jobs, "source", lambda p: video)
    store.write(
        pid,
        {
            "schema_version": 2,
            "drafts": [draft.model_dump()],
            "jobs": [
                {
                    "job_id": orig_job_id,
                    "draft_id": draft.id,
                    "revision": 1,
                    "status": "completed",
                    "snapshot": draft.model_dump(),
                    "result": {"width": 1080, "height": 1920, "duration": 8.0, "outro_applied": False},
                }
            ],
            "output_variants": [
                {
                    "id": vid,
                    "draft_id": draft.id,
                    "draft_revision": 1,
                    "strategy_id": "douyin",
                    "html_template": "editorial",
                    "status": "completed",
                    "render_job_id": orig_job_id,
                    "automotion_beta": {"status": "running", "_run_token": "tok-cap"},
                }
            ],
            "generation": {"status": "completed", "features": {"pkg_templates_v1": True}},
        },
    )

    monkeypatch.setattr(ab, "_is_llm_ready", lambda: True)
    monkeypatch.setattr(ab, "_is_packaging_runtime_ready", lambda: True)
    monkeypatch.setattr(ab, "_is_framing_runtime_ready", lambda: True)
    monkeypatch.setattr(ab, "_make_single_shot_llm_call", lambda: (lambda _p, _d, **_kw: {}))
    monkeypatch.setattr(ab, "_render_clean_layered_plate", lambda _pid, _vid, _d, dest, **_kw: (dest.write_bytes(b"plate"), dest)[1])
    monkeypatch.setattr(packaging_html, "load_project_word_timing", lambda _pid: None)
    monkeypatch.setattr(packaging_html, "load_project_transcript", lambda _pid: None)
    monkeypatch.setattr(packaging_html, "measure_template_occupancy", lambda *a, **kw: {"windows": []})
    monkeypatch.setattr("backend.services.studio.audio.has_audio", lambda _v: True)
    monkeypatch.setattr(ink_render, "render", lambda _cut, _dir, target, _theme: target.write_bytes(b"cut"))

    fake_interval = SimpleNamespace(start_frame=30, end_frame=120, video_path=tmp_path / "cut.mp4", shot_id="sc1", asset_ref="a1", action_id="act1")
    fake_plan = SimpleNamespace(
        receipt=SimpleNamespace(status="enhanced", reason="ok", to_dict=lambda: {"status": "enhanced"}),
        render=lambda measure, folder: (
            measure(SimpleNamespace(plan=SimpleNamespace(actions=[]))),
            SimpleNamespace(status="prepared", intervals=[fake_interval]),
        )[1],
    )
    monkeypatch.setattr("backend.services.studio.automotion.prepare_ink_cutaways", lambda *a, **kw: fake_plan)

    seen_build_fill_kwargs: list[dict] = []
    real_build_fill = overlay_fill.build_fill

    def spy_build_fill(*args, **kwargs):
        seen_build_fill_kwargs.append(dict(kwargs))
        return real_build_fill(*args, **kwargs)

    monkeypatch.setattr(overlay_fill, "build_fill", spy_build_fill)

    fake_overlay = tmp_path / "overlay.mkv"
    fake_overlay.write_bytes(b"overlay")
    seen_prepare_overlay_kwargs: list[dict] = []

    def fake_prepare_overlay(*args, **kwargs):
        seen_prepare_overlay_kwargs.append(dict(kwargs))
        return packaging_html.OverlayJob(fake_overlay, "editorial", False, "none", "none", "completed", requested_template="editorial")

    monkeypatch.setattr(packaging_html, "prepare_overlay", fake_prepare_overlay)
    monkeypatch.setattr(
        ab,
        "_composite_single_caption_pass",
        lambda plate_in, out_mp4, **_kw: (
            out_mp4.write_bytes(b"enhanced"),
            {"status": "enhanced", "width": 1080, "height": 1920, "duration": 8.0, "frames": 240, "audio": True},
        )[1],
    )

    def fake_hook(*, live_plate_path, output_path, final_output_path, caption_pass_fn, **_kw):
        output_path.write_bytes(b"sub-plate")
        caption_pass_fn(output_path, final_output_path)
        return SimpleNamespace(outcome="applied", reason="ok")

    monkeypatch.setattr(jobs, "apply_layered_cutaway_hook", fake_hook)
    _ = ink_bridge

    ab._run_automotion_beta_job(pid, vid, "tok-cap")

    assert len(seen_build_fill_kwargs) == 1
    assert seen_build_fill_kwargs[0].get("strip_caption_punctuation") is True
    assert seen_build_fill_kwargs[0].get("subtitle_mode") == "single"
    assert seen_build_fill_kwargs[0].get("caption_appearance") == appearance

    assert len(seen_prepare_overlay_kwargs) == 1
    assert seen_prepare_overlay_kwargs[0].get("strip_caption_punctuation") is True
    assert seen_prepare_overlay_kwargs[0].get("subtitle_mode") == "single"
    assert seen_prepare_overlay_kwargs[0].get("caption_appearance") == appearance
