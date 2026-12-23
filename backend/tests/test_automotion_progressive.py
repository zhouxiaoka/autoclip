"""Tests for AutoMotion progressive auto-enhancement (`top1` | `all` | `off`),
silent preflight, `trigger: auto | manual`, serial execution, and cancellation safety."""
from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from backend.core import project_cancellation
from backend.core.event_catalog import validate_event
from backend.services import automotion_settings
from backend.services.studio import jobs, store
from backend.services.studio.jobs_parts import automotion_beta as ab
from backend.services.studio.models import Draft, ImportOptions, Scene


def _speaking_state(start: float = 0.0, end: float = 12.0, **overrides):
    row = {
        "shot_start": start,
        "shot_end": end,
        "person_count": "solo",
        "shot_scale": "medium",
        "narrative_role": "speaking",
        "primary_subject": "face",
        "speaker_confidence": "high",
        "active_speaker": "Host",
        "protection_known": True,
        "protected_regions": [],
    }
    row.update(overrides)
    return row


def _setup_multi_variant_project(tmp_path: Path, monkeypatch, *, project_id: str = "proj-prog"):
    monkeypatch.setenv("AUTOCLIP_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setattr(ab, "_is_llm_ready", lambda: True)
    monkeypatch.setattr(ab, "_is_packaging_runtime_ready", lambda: True)
    monkeypatch.setattr(ab, "_is_framing_runtime_ready", lambda: True)

    proj_dir = store.directory(project_id)
    (proj_dir / "raw").mkdir(parents=True, exist_ok=True)
    (proj_dir / "metadata").mkdir(parents=True, exist_ok=True)
    out_dir = proj_dir / "output" / "studio"
    out_dir.mkdir(parents=True, exist_ok=True)

    (proj_dir / "raw" / "input.mp4").write_bytes(b"source-video")
    (proj_dir / "raw" / "input.srt").write_text(
        "1\n00:00:00,500 --> 00:00:05,000\n核心指标增长了十倍\n\n"
        "2\n00:00:05,000 --> 00:00:11,000\n结构化复利带来持续收益\n",
        encoding="utf-8",
    )

    # Variant 1: pure demo/screen recording (high score, but demo_slide -> deprioritized for top1)
    d1 = Draft(
        id="d1",
        title="Demo Clip",
        aspect="portrait",
        language="zh",
        subtitles=True,
        scenes=[Scene(id="s1", start=0.0, end=12.0, shot_states=[_speaking_state(narrative_role="demo_slide")])],
    )
    # Variant 2: best speaking clip (score 95 -> MUST win top1!)
    d2 = Draft(
        id="d2",
        title="Best Speaking Clip",
        aspect="portrait",
        language="zh",
        subtitles=True,
        scenes=[Scene(id="s2", start=0.0, end=12.0, shot_states=[_speaking_state()])],
    )
    # Variant 3: second speaking clip (score 80)
    d3 = Draft(
        id="d3",
        title="Second Speaking Clip",
        aspect="portrait",
        language="zh",
        subtitles=True,
        scenes=[Scene(id="s3", start=0.0, end=12.0, shot_states=[_speaking_state()])],
    )

    jobs_list = []
    variants = []
    for idx, (vid, draft, score) in enumerate(
        [("v1-demo", d1, 99.0), ("v2-best", d2, 95.0), ("v3-second", d3, 80.0)],
        start=1,
    ):
        jid = f"orig-job-{idx}"
        (out_dir / f"{jid}.mp4").write_bytes(f"original-{vid}".encode())
        jobs_list.append(
            {
                "job_id": jid,
                "draft_id": draft.id,
                "status": "completed",
                "snapshot": draft.model_dump(),
                "result": {
                    "title": draft.title,
                    "duration": 12.0,
                    "width": 1080,
                    "height": 1920,
                    "template_render": {"template": "editorial", "outcome": "completed"},
                },
            }
        )
        variants.append(
            {
                "id": vid,
                "draft_id": draft.id,
                "strategy_id": "xiaohongshu",
                "aspect": "portrait",
                "status": "completed",
                "render_job_id": jid,
                "html_template": "editorial",
                "score": score,
            }
        )

    store.write(
        project_id,
        {
            "drafts": [d1.model_dump(), d2.model_dump(), d3.model_dump()],
            "events": [],
            "jobs": jobs_list,
            "output_variants": variants,
            "analysis": {"status": "completed"},
            "generation": {"status": "completed", "features": {"pkg_templates_v1": True}},
        },
    )
    return project_id, out_dir


def test_automotion_settings_persistence_and_invalid_value_coercion(tmp_path, monkeypatch):
    monkeypatch.setenv("AUTOCLIP_DATA_DIR", str(tmp_path / "data"))
    # Default is top1
    assert automotion_settings.load_settings().auto_motion_mode == "top1"

    # Save valid modes
    assert automotion_settings.save_settings({"auto_motion_mode": "all"}).auto_motion_mode == "all"
    assert automotion_settings.load_settings().auto_motion_mode == "all"
    assert automotion_settings.save_settings({"auto_motion_mode": "off"}).auto_motion_mode == "off"
    assert automotion_settings.load_settings().auto_motion_mode == "off"

    # Invalid mode safely coerces to top1
    assert automotion_settings.save_settings({"auto_motion_mode": "invalid_xyz"}).auto_motion_mode == "top1"
    assert automotion_settings.load_settings().auto_motion_mode == "top1"

    # Corrupt file safely falls back to top1
    automotion_settings.settings_path().write_text("{corrupt-json", encoding="utf-8")
    assert automotion_settings.load_settings().auto_motion_mode == "top1"

    # ImportOptions per-project override + invalid coercion
    assert ImportOptions().auto_motion_mode is None
    assert ImportOptions(auto_motion_mode="all").auto_motion_mode == "all"
    assert ImportOptions(auto_motion_mode="off").auto_motion_mode == "off"
    assert ImportOptions(auto_motion_mode="bogus").auto_motion_mode == "top1"


def test_top1_mode_schedules_only_best_speaking_variant(tmp_path, monkeypatch):
    pid, _out = _setup_multi_variant_project(tmp_path, monkeypatch)
    automotion_settings.save_settings({"auto_motion_mode": "top1"})

    submitted = []

    class CaptureExec:
        def submit(self, fn, *args, **kwargs):
            submitted.append((fn, args, kwargs))

    monkeypatch.setattr(jobs, "automotion_auto_executor", CaptureExec())

    assert ab.schedule_progressive_automotion(pid) is True
    assert len(submitted) == 1
    _fn, args, _kw = submitted[0]
    assert args[0] == pid
    # v2-best wins over v1-demo (demo_slide) and v3-second (lower score)
    assert args[1] == ("v2-best",)
    assert args[2] == "top1"

    # Idempotent: calling again does not dispatch twice
    assert ab.schedule_progressive_automotion(pid) is False
    assert len(submitted) == 1


def test_all_mode_runs_serially_in_display_order_and_isolates_failures(tmp_path, monkeypatch):
    pid, out_dir = _setup_multi_variant_project(tmp_path, monkeypatch)
    automotion_settings.save_settings({"auto_motion_mode": "all"})

    order: list[tuple[str, str, str | None]] = []

    def fake_worker(project_id, variant_id, run_token, *, trigger="manual", auto_motion_mode=None):
        order.append((variant_id, trigger, auto_motion_mode))
        if variant_id == "v1-demo":
            ab._settle_automotion_beta(
                project_id,
                variant_id,
                run_token,
                status="kept_live",
                active_version="original",
                reason="demo_preserved",
                cutaway_count=0,
                elapsed_ms=10,
                template_id="editorial",
                prepare_receipt={},
                export_receipt={},
                trigger=trigger,
            )
            return
        if variant_id == "v2-best":
            # Simulate an unexpected error on one clip; must not abort v3-second
            raise RuntimeError("transient_clip_error")
        enh_id = f"enh-{variant_id}"
        (out_dir / f"{enh_id}.mp4").write_bytes(b"enhanced-bytes")
        ab._settle_automotion_beta(
            project_id,
            variant_id,
            run_token,
            status="enhanced",
            active_version="enhanced",
            reason="ok",
            cutaway_count=1,
            elapsed_ms=50,
            template_id="editorial",
            prepare_receipt={},
            export_receipt={"applied": True},
            enhanced_job_id=enh_id,
            trigger=trigger,
        )

    monkeypatch.setattr(jobs, "_run_automotion_beta_job", fake_worker)

    class ImmediateExec:
        def submit(self, fn, *args, **kwargs):
            fn(*args, **kwargs)

    monkeypatch.setattr(jobs, "automotion_auto_executor", ImmediateExec())

    assert ab.schedule_progressive_automotion(pid) is True
    assert order == [
        ("v1-demo", "auto", "all"),
        ("v2-best", "auto", "all"),
        ("v3-second", "auto", "all"),
    ]

    variants = {v["id"]: v for v in store.read(pid)["output_variants"]}
    # v1-demo: kept_live with trigger="auto" (frontend hides glow silently)
    assert variants["v1-demo"]["automotion_beta"]["status"] == "kept_live"
    assert variants["v1-demo"]["automotion_beta"]["trigger"] == "auto"
    assert variants["v1-demo"]["automotion_beta"]["active_version"] == "original"
    # v3-second: enhanced with trigger="auto", active_version="enhanced", original preserved
    assert variants["v3-second"]["automotion_beta"]["status"] == "enhanced"
    assert variants["v3-second"]["automotion_beta"]["trigger"] == "auto"
    assert variants["v3-second"]["automotion_beta"]["active_version"] == "enhanced"
    assert variants["v3-second"]["render_job_id"] == "orig-job-3"
    assert (out_dir / "orig-job-3.mp4").read_bytes() == b"original-v3-second"


def test_off_mode_never_triggers_or_mutates_variants(tmp_path, monkeypatch):
    pid, _out = _setup_multi_variant_project(tmp_path, monkeypatch)
    automotion_settings.save_settings({"auto_motion_mode": "off"})

    submitted = []
    monkeypatch.setattr(
        jobs,
        "automotion_auto_executor",
        SimpleNamespace(submit=lambda *a, **k: submitted.append(1)),
    )

    assert ab.schedule_progressive_automotion(pid) is False
    assert submitted == []
    for v in store.read(pid)["output_variants"]:
        assert "automotion_beta" not in v


@pytest.mark.parametrize("failing_check", ["llm", "packaging", "framing"])
def test_preflight_failure_silently_skips_without_polluting_variant_state(
    tmp_path, monkeypatch, failing_check
):
    """When any zero-cost preflight fails, progressive auto-enhancement stays 100% silent."""
    pid, _out = _setup_multi_variant_project(tmp_path, monkeypatch)
    automotion_settings.save_settings({"auto_motion_mode": "top1"})

    if failing_check == "llm":
        monkeypatch.setattr(ab, "_is_llm_ready", lambda: False)
    elif failing_check == "packaging":
        monkeypatch.setattr(ab, "_is_packaging_runtime_ready", lambda: False)
    elif failing_check == "framing":
        # Remove shot_states so framing runtime is required
        def clear_states(d):
            for j in d["jobs"]:
                for s in j["snapshot"]["scenes"]:
                    s["shot_states"] = []

        store.change(pid, clear_states)
        monkeypatch.setattr(ab, "_is_framing_runtime_ready", lambda: False)

    submitted = []
    monkeypatch.setattr(
        jobs,
        "automotion_auto_executor",
        SimpleNamespace(submit=lambda *a, **k: submitted.append(1)),
    )

    assert ab.schedule_progressive_automotion(pid) is False
    assert submitted == []
    # ZERO pollution on any variant!
    for v in store.read(pid)["output_variants"]:
        assert "automotion_beta" not in v


def test_batch_stops_safely_on_project_cancellation_or_deletion(tmp_path, monkeypatch):
    pid, _out = _setup_multi_variant_project(tmp_path, monkeypatch)
    ran: list[str] = []

    def fake_worker(project_id, variant_id, run_token, *, trigger="manual", auto_motion_mode=None):
        ran.append(variant_id)
        # Cancel after first clip
        if variant_id == "v1-demo":
            monkeypatch.setattr(
                project_cancellation,
                "checkpoint",
                lambda _pid=None: (_ for _ in ()).throw(project_cancellation.JobStopped("cancelled")),
            )

    monkeypatch.setattr(jobs, "_run_automotion_beta_job", fake_worker)
    ab._run_progressive_automotion_batch(pid, ("v1-demo", "v2-best", "v3-second"), "all")
    assert ran == ["v1-demo"]


def test_event_catalog_parity_with_trigger_and_auto_motion_mode():
    root = Path(__file__).resolve().parents[2]
    assert (root / "docs" / "analytics" / "event_catalog.json").read_bytes() == (
        root / "backend" / "core" / "event_catalog.json"
    ).read_bytes()
    assert (
        validate_event(
            "automotion_beta_requested",
            {
                "source_surface": "output_variant_card",
                "template_id": "editorial",
                "trigger": "auto",
                "auto_motion_mode": "top1",
            },
        )
        == []
    )
    assert (
        validate_event(
            "automotion_beta_finished",
            {
                "outcome": "enhanced",
                "reason": "ok",
                "cutaway_count": 1,
                "duration_ms": 3200,
                "aspect": "portrait",
                "template_id": "editorial",
                "trigger": "auto",
                "auto_motion_mode": "top1",
            },
        )
        == []
    )


def test_batch_exception_settles_running_variant_to_fallback_instead_of_leaving_stuck(tmp_path, monkeypatch):
    """If a variant worker raises unexpectedly, it must be settled to fallback (trigger=auto, stage='') so it never stays stuck in running."""
    pid, _out = _setup_multi_variant_project(tmp_path, monkeypatch)

    def boom(project_id, variant_id, run_token, *, trigger="manual", auto_motion_mode=None):
        if variant_id == "v1-demo":
            raise RuntimeError("unexpected_crash")
        ab._settle_automotion_beta(
            project_id,
            variant_id,
            run_token,
            status="kept_live",
            active_version="original",
            reason="no_cutaway_needed",
            cutaway_count=0,
            elapsed_ms=5,
            template_id="editorial",
            prepare_receipt={},
            export_receipt={},
            trigger=trigger,
        )

    monkeypatch.setattr(jobs, "_run_automotion_beta_job", boom)
    ab._run_progressive_automotion_batch(pid, ("v1-demo", "v2-best"), "all")

    variants = {v["id"]: v for v in store.read(pid)["output_variants"]}
    assert variants["v1-demo"]["automotion_beta"]["status"] == "fallback"
    assert variants["v1-demo"]["automotion_beta"]["trigger"] == "auto"
    assert variants["v1-demo"]["automotion_beta"]["stage"] == ""
    assert variants["v1-demo"]["automotion_beta"]["active_version"] == "original"
    assert variants["v2-best"]["automotion_beta"]["status"] == "kept_live"


def test_sync_variant_status_offloads_progressive_schedule_to_dedicated_executor(tmp_path, monkeypatch):
    """_sync_variant_status must submit schedule_progressive_automotion asynchronously onto automotion_auto_executor."""
    pid, _out = _setup_multi_variant_project(tmp_path, monkeypatch)
    # Mark v3 as running and generation as rendering so finishing v3 transitions generation -> completed
    def prep(d):
        d["generation"]["status"] = "rendering"
        d["output_variants"][2]["status"] = "running"

    store.change(pid, prep)

    submitted = []
    monkeypatch.setattr(
        jobs,
        "automotion_auto_executor",
        SimpleNamespace(submit=lambda fn, *args, **kw: submitted.append((fn, args))),
    )
    monkeypatch.setattr(jobs, "sync_project_completion", lambda _pid: None)

    jobs._sync_variant_status(pid, "orig-job-3", "completed")
    assert any(fn is jobs.schedule_progressive_automotion and args == (pid,) for fn, args in submitted)


def test_all_mode_queues_later_on_demand_variant_without_rerunning_previous_or_cross_generation(tmp_path, monkeypatch):
    """In `all` mode, newly completed on-demand variants enter the queue; stale created_at cannot claim a newer generation."""
    pid, out_dir = _setup_multi_variant_project(tmp_path, monkeypatch)
    automotion_settings.save_settings({"auto_motion_mode": "all"})
    store.change(pid, lambda d: d["generation"].__setitem__("created_at", "2026-12-23T10:00:00Z"))

    submitted: list[tuple] = []
    monkeypatch.setattr(
        jobs,
        "automotion_auto_executor",
        SimpleNamespace(submit=lambda fn, *args, **kw: submitted.append(args)),
    )

    assert ab.schedule_progressive_automotion(pid) is True
    assert submitted[-1][1] == ("v1-demo", "v2-best", "v3-second")

    # Add a 4th on-demand variant completed in the same generation -> only v4-extra is queued!
    (out_dir / "orig-job-4.mp4").write_bytes(b"original-v4")
    d4 = Draft(
        id="d4",
        title="On-demand clip",
        aspect="portrait",
        language="zh",
        subtitles=True,
        scenes=[Scene(id="s4", start=0.0, end=12.0, shot_states=[_speaking_state()])],
    )

    def add_v4(d):
        d["drafts"].append(d4.model_dump())
        d["jobs"].append(
            {
                "job_id": "orig-job-4",
                "draft_id": "d4",
                "status": "completed",
                "snapshot": d4.model_dump(),
                "result": {"title": "On-demand clip", "duration": 12.0, "width": 1080, "height": 1920},
            }
        )
        d["output_variants"].append(
            {
                "id": "v4-extra",
                "draft_id": "d4",
                "strategy_id": "xiaohongshu",
                "aspect": "portrait",
                "status": "completed",
                "render_job_id": "orig-job-4",
                "html_template": "editorial",
                "score": 88.0,
            }
        )

    store.change(pid, add_v4)
    assert ab.schedule_progressive_automotion(pid) is True
    assert submitted[-1][1] == ("v4-extra",)
