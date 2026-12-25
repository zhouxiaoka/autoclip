"""Regression tests for AutoMotion Beta User Journey P0 fixes:

1. Polling gap closure:
   - `_sync_variant_status` atomically marks `generation.automotion_auto_pending = True`
     while settling `generation.status` to `completed`/`partial`, and clears on submit error.
   - `schedule_progressive_automotion` clears `automotion_auto_pending = False` on every
     silent preflight skip (`off`, missing LLM/runtime, no candidates, submit error).
   - `all` mode serial batch populates `automotion_auto_pending_ids` and decrements one-by-one
     as each clip finishes, with `finally` cleanup on cancellation/exception.
   - `store.recover()` clears stale `automotion_auto_pending` / `automotion_auto_pending_ids`
     from dead instances on restart.
2. WYSIWYG Publishing & Kit:
   - `publishing.active_variant_job_id` + `output_variant_meta` return the active enhanced MP4
     when `status=='enhanced' and active_version=='enhanced'`, preserve `cover_job_id`, and
     fall back cleanly to `render_job_id` when `active_version=='original'` or file missing.
   - `output_variant_kit` bundles the active enhanced MP4 together with the cover bound to
     `render_job_id`.
"""
from __future__ import annotations

import zipfile
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.api.v1.studio_routes import workspace as workspace_routes
from backend.services.studio import jobs, publish_kit, publishing, store
from backend.services.studio.jobs_parts import automotion_beta as ab
from backend.services.studio.models import Draft, Scene


ORIG_JOB_ID = "a" * 32
ENH_JOB_ID = "b" * 32


def _make_speaking_draft(draft_id: str = "d1") -> dict:
    return Draft(
        id=draft_id,
        title="Test Clip",
        aspect="portrait",
        layout="crop",
        subtitles=True,
        language="zh",
        scenes=[
            Scene(
                id="s1",
                label="s1",
                start=0.0,
                end=12.0,
                shot_states=[
                    {
                        "shot_start": 0.0,
                        "shot_end": 12.0,
                        "narrative_role": "speaking",
                        "person_count": "solo",
                        "shot_scale": "medium",
                        "primary_subject": "face",
                        "speaker_confidence": "high",
                        "protected_regions": [],
                    }
                ],
            )
        ],
    ).model_dump()


# ---------------------------------------------------------------------------
# P0 #1: Polling gap closure (`automotion_auto_pending` & `pending_ids`)
# ---------------------------------------------------------------------------


def test_sync_variant_status_sets_automotion_auto_pending_atomically(tmp_path, monkeypatch):
    monkeypatch.setenv("AUTOCLIP_DATA_DIR", str(tmp_path / "data"))
    pid = "proj_p0_pending_sync"
    pdir = store.directory(pid)
    (pdir / "metadata").mkdir(parents=True, exist_ok=True)
    studio_out = pdir / "output" / "studio"
    studio_out.mkdir(parents=True, exist_ok=True)
    (studio_out / f"{ORIG_JOB_ID}.mp4").write_bytes(b"orig-mp4")

    store.write(
        pid,
        {
            "jobs": [{"job_id": ORIG_JOB_ID, "status": "running"}],
            "output_variants": [{"id": "v1", "status": "rendering", "render_job_id": ORIG_JOB_ID}],
            "generation": {"status": "rendering", "created_at": "2026-12-25T00:00:00Z"},
        },
    )

    observed_during_submit: list[bool] = []

    class _SpyExec:
        def submit(self, fn, arg_pid):
            gen = store.read(arg_pid)["generation"]
            observed_during_submit.append(bool(gen.get("automotion_auto_pending")))

    monkeypatch.setattr(jobs, "automotion_auto_executor", _SpyExec())
    monkeypatch.setattr(jobs, "sync_project_completion", lambda _pid: None)

    jobs._sync_variant_status(pid, ORIG_JOB_ID, "completed")
    assert observed_during_submit == [True]
    gen = store.read(pid)["generation"]
    assert gen["status"] == "completed"
    assert gen["automotion_auto_pending"] is True
    assert gen["automotion_auto_instance"] == store.INSTANCE


def test_sync_variant_status_clears_pending_when_submit_raises(tmp_path, monkeypatch):
    monkeypatch.setenv("AUTOCLIP_DATA_DIR", str(tmp_path / "data"))
    pid = "proj_p0_submit_err"
    pdir = store.directory(pid)
    (pdir / "metadata").mkdir(parents=True, exist_ok=True)
    studio_out = pdir / "output" / "studio"
    studio_out.mkdir(parents=True, exist_ok=True)
    (studio_out / f"{ORIG_JOB_ID}.mp4").write_bytes(b"orig-mp4")

    store.write(
        pid,
        {
            "jobs": [{"job_id": ORIG_JOB_ID, "status": "running"}],
            "output_variants": [{"id": "v1", "status": "rendering", "render_job_id": ORIG_JOB_ID}],
            "generation": {"status": "rendering", "created_at": "2026-12-25T00:00:00Z"},
        },
    )

    class _BoomExec:
        def submit(self, *_a, **_kw):
            raise RuntimeError("executor shutdown")

    monkeypatch.setattr(jobs, "automotion_auto_executor", _BoomExec())
    monkeypatch.setattr(jobs, "sync_project_completion", lambda _pid: None)

    jobs._sync_variant_status(pid, ORIG_JOB_ID, "completed")
    assert store.read(pid)["generation"]["automotion_auto_pending"] is False


def test_schedule_progressive_clears_pending_on_preflight_skip(tmp_path, monkeypatch):
    monkeypatch.setenv("AUTOCLIP_DATA_DIR", str(tmp_path / "data"))
    pid = "proj_p0_preflight_skip"
    pdir = store.directory(pid)
    (pdir / "metadata").mkdir(parents=True, exist_ok=True)
    studio_out = pdir / "output" / "studio"
    studio_out.mkdir(parents=True, exist_ok=True)
    src = pdir / "raw" / "input.mp4"
    src.parent.mkdir(parents=True, exist_ok=True)
    src.write_bytes(b"src")
    (studio_out / f"{ORIG_JOB_ID}.mp4").write_bytes(b"orig")

    store.write(
        pid,
        {
            "jobs": [{"job_id": ORIG_JOB_ID, "status": "completed", "snapshot": _make_speaking_draft()}],
            "output_variants": [{"id": "v1", "status": "completed", "render_job_id": ORIG_JOB_ID}],
            "generation": {"status": "completed", "automotion_auto_pending": True},
        },
    )
    monkeypatch.setattr(jobs, "source", lambda _pid: src)
    monkeypatch.setattr(ab, "_is_llm_ready", lambda: False)

    assert ab.schedule_progressive_automotion(pid, mode_override="top1") is False
    assert store.read(pid)["generation"]["automotion_auto_pending"] is False


def test_all_mode_pending_ids_decrement_serially_and_clear_on_exception(tmp_path, monkeypatch):
    monkeypatch.setenv("AUTOCLIP_DATA_DIR", str(tmp_path / "data"))
    pid = "proj_p0_all_serial"
    pdir = store.directory(pid)
    (pdir / "metadata").mkdir(parents=True, exist_ok=True)
    studio_out = pdir / "output" / "studio"
    studio_out.mkdir(parents=True, exist_ok=True)
    src = pdir / "raw" / "input.mp4"
    src.parent.mkdir(parents=True, exist_ok=True)
    src.write_bytes(b"src")
    j1, j2 = "1" * 32, "2" * 32
    (studio_out / f"{j1}.mp4").write_bytes(b"mp4-1")
    (studio_out / f"{j2}.mp4").write_bytes(b"mp4-2")
    d1, d2 = _make_speaking_draft("d1"), _make_speaking_draft("d2")

    store.write(
        pid,
        {
            "drafts": [d1, d2],
            "jobs": [
                {"job_id": j1, "draft_id": "d1", "status": "completed", "snapshot": d1},
                {"job_id": j2, "draft_id": "d2", "status": "completed", "snapshot": d2},
            ],
            "output_variants": [
                {"id": "v1", "draft_id": "d1", "status": "completed", "render_job_id": j1, "score": 0.9},
                {"id": "v2", "draft_id": "d2", "status": "completed", "render_job_id": j2, "score": 0.8},
            ],
            "generation": {
                "status": "completed",
                "created_at": "2026-12-25T00:00:00Z",
                "automotion_auto_pending": True,
            },
        },
    )
    monkeypatch.setattr(jobs, "source", lambda _pid: src)
    monkeypatch.setattr(ab, "_is_llm_ready", lambda: True)
    monkeypatch.setattr(ab, "_is_packaging_runtime_ready", lambda: True)
    monkeypatch.setattr(ab, "_is_framing_runtime_ready", lambda: True)
    monkeypatch.setattr(ab, "_extract_source_cues", lambda *_a, **_kw: [{"start": 0.0, "end": 5.0, "text": "hello"}])

    queued_batches: list[tuple] = []

    class _CaptureExec:
        def submit(self, fn, arg_pid, vids, mode):
            queued_batches.append((fn, arg_pid, vids, mode))

    monkeypatch.setattr(jobs, "automotion_auto_executor", _CaptureExec())

    assert ab.schedule_progressive_automotion(pid, mode_override="all") is True
    gen_after_claim = store.read(pid)["generation"]
    assert gen_after_claim["automotion_auto_pending"] is False
    assert gen_after_claim["automotion_auto_pending_ids"] == ["v1", "v2"]
    assert len(queued_batches) == 1

    # Now execute the batch serially and observe pending_ids shrinking step-by-step.
    snapshots_during_run: list[tuple[str, list[str]]] = []

    def fake_run_beta(arg_pid, vid, run_token, **kw):
        snapshots_during_run.append((vid, list(store.read(arg_pid)["generation"]["automotion_auto_pending_ids"])))
        if vid == "v2":
            raise RuntimeError("boom on v2")

    monkeypatch.setattr(jobs, "_run_automotion_beta_job", fake_run_beta)
    ab._run_progressive_automotion_batch(pid, ("v1", "v2"), "all")

    assert snapshots_during_run == [("v1", ["v1", "v2"]), ("v2", ["v2"])]
    gen_final = store.read(pid)["generation"]
    assert gen_final["automotion_auto_pending"] is False
    assert gen_final["automotion_auto_pending_ids"] == []


def test_store_recover_clears_stale_automotion_auto_pending_from_dead_instance(tmp_path, monkeypatch):
    monkeypatch.setenv("AUTOCLIP_DATA_DIR", str(tmp_path / "data"))
    pid = "proj_p0_recover_stale"
    pdir = store.directory(pid)
    (pdir / "metadata").mkdir(parents=True, exist_ok=True)
    store.write(
        pid,
        {
            "jobs": [],
            "output_variants": [],
            "generation": {
                "status": "completed",
                "automotion_auto_pending": True,
                "automotion_auto_pending_ids": ["v1", "v2"],
                "automotion_auto_instance": "dead-instance-0000",
            },
        },
    )

    recovered = store.recover(pid)
    assert recovered["generation"]["automotion_auto_pending"] is False
    assert recovered["generation"]["automotion_auto_pending_ids"] == []


# ---------------------------------------------------------------------------
# P0 #2: WYSIWYG Publishing & Kit (`active_variant_job_id`)
# ---------------------------------------------------------------------------


def _setup_enhanced_publish_project(tmp_path: Path, monkeypatch, *, active_version: str = "enhanced") -> tuple[str, str, Path]:
    monkeypatch.setenv("AUTOCLIP_DATA_DIR", str(tmp_path / "data"))
    pid = f"proj_p0_pub_{active_version}"
    vid = "var_pub_1"
    pdir = store.directory(pid)
    (pdir / "metadata").mkdir(parents=True, exist_ok=True)
    studio_out = pdir / "output" / "studio"
    studio_out.mkdir(parents=True, exist_ok=True)
    (studio_out / f"{ORIG_JOB_ID}.mp4").write_bytes(b"ORIGINAL_MP4_BYTES")
    (studio_out / f"{ENH_JOB_ID}.mp4").write_bytes(b"ENHANCED_MP4_BYTES")

    draft = _make_speaking_draft("d_pub")
    store.write(
        pid,
        {
            "drafts": [draft],
            "jobs": [
                {
                    "job_id": ORIG_JOB_ID,
                    "draft_id": "d_pub",
                    "title": "原片标题",
                    "revision": 1,
                    "status": "completed",
                    "snapshot": draft,
                    "result": {"title": "原片标题", "width": 1080, "height": 1920, "duration": 12.0},
                },
                {
                    "job_id": ENH_JOB_ID,
                    "draft_id": "d_pub",
                    "title": "增强版标题",
                    "revision": 1,
                    "status": "completed",
                    "automotion_beta": True,
                    "snapshot": {},  # intentionally slim to verify fallback to orig snapshot
                    "result": {"title": "增强版标题", "width": 1080, "height": 1920, "duration": 12.0},
                },
            ],
            "output_variants": [
                {
                    "id": vid,
                    "draft_id": "d_pub",
                    "strategy_id": "douyin",
                    "status": "completed",
                    "render_job_id": ORIG_JOB_ID,
                    "post": {"title": "发片文案", "description": "描述", "tags": ["AI"]},
                    "automotion_beta": {
                        "status": "enhanced",
                        "active_version": active_version,
                        "enhanced_job_id": ENH_JOB_ID,
                    },
                }
            ],
        },
    )
    monkeypatch.setattr(
        "backend.services.publish_export._probe",
        lambda _p: {"width": 1080, "height": 1920, "duration": 12.0},
    )
    return pid, vid, studio_out


def test_output_variant_meta_uses_enhanced_mp4_when_active_and_falls_back_when_original(tmp_path, monkeypatch):
    pid_enh, vid_enh, studio_out_enh = _setup_enhanced_publish_project(tmp_path, monkeypatch, active_version="enhanced")
    meta_enh = publishing.output_variant_meta(pid_enh, vid_enh)
    assert meta_enh["studio_job_id"] == ENH_JOB_ID
    assert meta_enh["cover_job_id"] == ORIG_JOB_ID
    assert Path(meta_enh["video_path"]) == studio_out_enh / f"{ENH_JOB_ID}.mp4"
    assert meta_enh["language"] == "zh"

    # Switching to original returns the original render_job_id MP4.
    pid_orig, vid_orig, studio_out_orig = _setup_enhanced_publish_project(tmp_path, monkeypatch, active_version="original")
    meta_orig = publishing.output_variant_meta(pid_orig, vid_orig)
    assert meta_orig["studio_job_id"] == ORIG_JOB_ID
    assert Path(meta_orig["video_path"]) == studio_out_orig / f"{ORIG_JOB_ID}.mp4"

    # If enhanced MP4 was deleted from disk, safely fall back to original MP4.
    (studio_out_enh / f"{ENH_JOB_ID}.mp4").unlink()
    meta_fallback = publishing.output_variant_meta(pid_enh, vid_enh)
    assert meta_fallback["studio_job_id"] == ORIG_JOB_ID
    assert Path(meta_fallback["video_path"]) == studio_out_enh / f"{ORIG_JOB_ID}.mp4"


def test_output_variant_kit_bundles_enhanced_mp4_and_preserves_original_cover(tmp_path, monkeypatch):
    pid, vid, _studio_out = _setup_enhanced_publish_project(tmp_path, monkeypatch, active_version="enhanced")
    cover_jpg = tmp_path / "orig_cover.jpg"
    cover_jpg.write_bytes(b"\xff\xd8\xffFAKE_COVER_BYTES")

    cover_calls: list[str] = []

    def fake_cover_file(_pid, job_id, _strategy_id, _variant_id=None):
        cover_calls.append(job_id)
        return (cover_jpg if job_id == ORIG_JOB_ID else None), None

    monkeypatch.setattr(publish_kit, "cover_file", fake_cover_file)
    monkeypatch.setattr("backend.api.v1.studio.project_or_404", lambda _pid, _db: None)

    app = FastAPI()
    app.include_router(workspace_routes.router, prefix="/api/v1/studio")
    client = TestClient(app)

    resp = client.get(f"/api/v1/studio/{pid}/output-variants/{vid}/kit")
    assert resp.status_code == 200
    assert cover_calls == [ORIG_JOB_ID]

    zip_path = tmp_path / "kit.zip"
    zip_path.write_bytes(resp.content)
    with zipfile.ZipFile(zip_path, "r") as zf:
        names = zf.namelist()
        mp4_names = [n for n in names if n.endswith(".mp4")]
        jpg_names = [n for n in names if n.endswith(".jpg")]
        assert len(mp4_names) == 1
        assert len(jpg_names) == 1
        assert zf.read(mp4_names[0]) == b"ENHANCED_MP4_BYTES"
        assert zf.read(jpg_names[0]) == b"\xff\xd8\xffFAKE_COVER_BYTES"
