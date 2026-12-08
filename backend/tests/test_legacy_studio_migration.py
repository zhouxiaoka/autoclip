"""Upgrade-legacy safety tests for the Legacy Clip/Collection -> Studio migration bridge."""

from __future__ import annotations

import hashlib
import json

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient


@pytest.fixture
def isolated_env(tmp_path, monkeypatch):
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    monkeypatch.setenv("AUTOCLIP_DATA_DIR", str(data_dir))
    monkeypatch.setenv("AUTOCLIP_APP_DIR", str(data_dir))

    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from backend.core import database
    from backend.models import clip as _c  # noqa: F401
    from backend.models import collection as _col  # noqa: F401
    from backend.models import project as _p  # noqa: F401

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    database.Base.metadata.create_all(bind=engine)
    session_local = sessionmaker(bind=engine, autocommit=False, autoflush=False)
    monkeypatch.setattr(database, "engine", engine)
    monkeypatch.setattr(database, "SessionLocal", session_local)

    from backend.api.v1 import studio as studio_router

    app = FastAPI()
    app.state.mode = "desktop"

    def _override_db():
        db = session_local()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[database.get_db] = _override_db
    app.include_router(studio_router.router, prefix="/api/v1/studio")

    db = session_local()
    try:
        yield data_dir, db, TestClient(app)
    finally:
        db.close()


def test_legacy_clips_and_collections_migrate_to_playable_studio_drafts_and_jobs(
    isolated_env, monkeypatch
):
    from backend.models.clip import Clip, ClipStatus
    from backend.models.collection import Collection, CollectionStatus, clip_collection
    from backend.models.project import Project, ProjectStatus, ProjectType
    from backend.services.studio import publishing, store, terminal_outbox

    data_dir, db, client = isolated_env
    sent_terminals: list = []
    monkeypatch.setattr(
        terminal_outbox, "accept", lambda events: sent_terminals.extend(events)
    )
    monkeypatch.setattr(
        "backend.services.publish_export._probe",
        lambda _p: {"width": 1920, "height": 1080, "duration": 60.0},
    )
    monkeypatch.setattr(
        "backend.services.studio.intelligence._probe",
        lambda _p: {"width": 1920, "height": 1080, "duration": 60.0},
    )

    project = Project(
        id="leg-proj-1",
        name="Historical Legacy Project",
        status=ProjectStatus.COMPLETED,
        project_type=ProjectType.DEFAULT,
        processing_config={"creative": {"language": "zh", "aspect": "original"}},
    )
    db.add(project)
    db.flush()

    proj_dir = store.directory(project.id)
    (proj_dir / "raw").mkdir(parents=True, exist_ok=True)
    (proj_dir / "raw" / "input.mp4").write_bytes(b"fake-source-mp4")
    clips_dir = proj_dir / "output" / "clips"
    cols_dir = proj_dir / "output" / "collections"
    clips_dir.mkdir(parents=True, exist_ok=True)
    cols_dir.mkdir(parents=True, exist_ok=True)

    clip1_mp4 = clips_dir / "c1_first.mp4"
    clip2_mp4 = clips_dir / "c2_second.mp4"
    col1_mp4 = cols_dir / "col1_merged.mp4"
    clip1_mp4.write_bytes(b"legacy-clip-1-video-bytes")
    clip2_mp4.write_bytes(b"legacy-clip-2-video-bytes")
    col1_mp4.write_bytes(b"legacy-collection-video-bytes")

    c1 = Clip(
        id="clip-1",
        project_id=project.id,
        title="Opening Insight",
        description="First highlight",
        recommendation_reason="Strong hook",
        start_time=1,
        end_time=14,
        duration=13,
        score=0.82,
        video_path=str(clip1_mp4),
        tags=["ai", "hook"],
        clip_metadata={
            "id": "1",
            "generated_title": "Opening Insight",
            "start_time": "00:00:01,250",
            "end_time": "00:00:14,750",
            "final_score": 0.82,
        },
        status=ClipStatus.COMPLETED,
    )
    c2 = Clip(
        id="clip-2",
        project_id=project.id,
        title="Top Takeaway",
        description="Second highlight",
        recommendation_reason="Best conclusion",
        start_time=20,
        end_time=35,
        duration=15,
        score=0.95,
        video_path=str(clip2_mp4),
        tags=["summary"],
        clip_metadata={
            "id": "2",
            "generated_title": "Top Takeaway",
            "start_time": "00:00:20,000",
            "end_time": "00:00:35,500",
            "final_score": 0.95,
        },
        status=ClipStatus.COMPLETED,
    )
    # Invalid / failed clip must be skipped cleanly without aborting migration.
    c_failed = Clip(
        id="clip-failed",
        project_id=project.id,
        title="Broken Clip",
        start_time=40,
        end_time=40,
        duration=0,
        status=ClipStatus.FAILED,
    )
    db.add_all([c1, c2, c_failed])
    db.flush()

    col = Collection(
        id="col-1",
        project_id=project.id,
        name="Best Of Compilation",
        description="Two key moments",
        video_path=str(col1_mp4),
        export_path=str(col1_mp4),
        tags=["compilation"],
        collection_metadata={"clip_ids": ["clip-2", "clip-1"]},
        status=CollectionStatus.COMPLETED,
    )
    db.add(col)
    db.flush()
    db.execute(
        clip_collection.insert(),
        [
            {"clip_id": "clip-2", "collection_id": "col-1", "order_index": 0},
            {"clip_id": "clip-1", "collection_id": "col-1", "order_index": 1},
        ],
    )
    db.commit()

    # 1. Workspace GET migrates collection + both completed clips in score order.
    resp = client.get(f"/api/v1/studio/{project.id}")
    assert resp.status_code == 200, resp.text
    ws = resp.json()

    assert len(ws["drafts"]) == 3
    assert [d["title"] for d in ws["drafts"]] == [
        "Best Of Compilation",
        "Top Takeaway",
        "Opening Insight",
    ]
    # Sub-second SRT timestamps from clip_metadata are preserved accurately.
    opening_draft = next(d for d in ws["drafts"] if d["title"] == "Opening Insight")
    assert opening_draft["scenes"][0]["start"] == 1.25
    assert opening_draft["scenes"][0]["end"] == 14.75

    col_draft = next(d for d in ws["drafts"] if d["title"] == "Best Of Compilation")
    assert [s["label"] for s in col_draft["scenes"]] == [
        "Top Takeaway",
        "Opening Insight",
    ]

    # 2. All 3 migrated render jobs are completed, playable via /exports/<job_id>/video, and publishable.
    assert len(ws["jobs"]) == 3
    for job in ws["jobs"]:
        assert job["status"] == "completed"
        vid_resp = client.get(
            f"/api/v1/studio/{project.id}/exports/{job['job_id']}/video"
        )
        assert vid_resp.status_code == 200
        assert len(vid_resp.content) > 0
        meta = publishing.export_meta(project.id, f"studio-{job['job_id']}")
        assert meta["source_type"] == "studio"
        assert meta["draft_id"] == job["draft_id"]

    # 3. Zero synthetic telemetry receipts or events emitted.
    assert ws["attempts"] == []
    assert ws.get("generation") is None
    assert ws.get("analysis") is None
    assert sent_terminals == []

    # 4. Original legacy files and SQLite rows remain 100% intact.
    assert clip1_mp4.read_bytes() == b"legacy-clip-1-video-bytes"
    assert clip2_mp4.read_bytes() == b"legacy-clip-2-video-bytes"
    assert col1_mp4.read_bytes() == b"legacy-collection-video-bytes"
    assert db.query(Clip).filter(Clip.project_id == project.id).count() == 3
    assert db.query(Collection).filter(Collection.project_id == project.id).count() == 1

    # 5. Idempotency & user edit preservation: editing a draft and deleting another is never overwritten.
    edited = {**opening_draft, "title": "User Renamed Opening", "hook": "Custom hook"}
    put_resp = client.put(
        f"/api/v1/studio/{project.id}/drafts/{opening_draft['id']}",
        json=edited,
    )
    assert put_resp.status_code == 200
    assert put_resp.json()["revision"] == 2

    def _delete_col(state):
        state["drafts"] = [d for d in state["drafts"] if d["id"] != col_draft["id"]]

    store.change(project.id, _delete_col)

    ws_again = client.get(f"/api/v1/studio/{project.id}").json()
    assert [d["title"] for d in ws_again["drafts"]] == [
        "Top Takeaway",
        "User Renamed Opening",
    ]


def test_partial_legacy_editor_link_is_preserved_and_out_of_tree_video_is_refused(
    isolated_env, monkeypatch
):
    from backend.models.clip import Clip, ClipStatus
    from backend.models.project import Project, ProjectStatus, ProjectType
    from backend.services.studio import store
    from backend.services.studio.models import Draft, Scene

    data_dir, db, client = isolated_env
    monkeypatch.setattr(
        "backend.services.publish_export._probe",
        lambda _p: {"width": 1080, "height": 1920, "duration": 100.0},
    )

    outside_secret = data_dir.parent / "outside_secret.mp4"
    outside_secret.write_bytes(b"must-never-be-linked")

    project = Project(
        id="leg-proj-2",
        name="Partially Edited Legacy",
        status=ProjectStatus.COMPLETED,
        project_type=ProjectType.DEFAULT,
    )
    db.add(project)
    proj_dir = store.directory(project.id)
    proj_dir.mkdir(parents=True, exist_ok=True)

    c1 = Clip(
        id="c-edited",
        project_id=project.id,
        title="Original Clip 1",
        start_time=0,
        end_time=12,
        duration=12,
        score=0.9,
        status=ClipStatus.COMPLETED,
    )
    c2 = Clip(
        id="c-outside",
        project_id=project.id,
        title="Clip With Tampered Path",
        start_time=15,
        end_time=30,
        duration=15,
        score=0.8,
        video_path=str(outside_secret),
        status=ClipStatus.COMPLETED,
    )
    db.add_all([c1, c2])
    db.commit()

    # Simulate user having previously edited c-edited via open_legacy_editor before upgrade.
    skey = hashlib.sha256(json.dumps(["c-edited"]).encode("utf-8")).hexdigest()
    pre_draft = Draft(
        id="user-existing-draft",
        title="Pre-Upgrade User Cut",
        hook="Saved hook",
        scenes=[Scene(id="s1", label="Custom", start=1.0, end=11.0)],
        origin="legacy",
    )
    created = store.open_legacy_editor(project.id, pre_draft, skey, reuse_existing=True)
    store.save_draft(project.id, Draft.model_validate({**created, "hook": "Rev 2"}))

    # Default GET automatically backfills remaining completed legacy clips on partially-edited
    # legacy projects while preserving the user's saved edits on user-existing-draft!
    ws = client.get(f"/api/v1/studio/{project.id}").json()
    by_id = {d["id"]: d for d in ws["drafts"]}
    assert "user-existing-draft" in by_id
    assert by_id["user-existing-draft"]["revision"] == 2
    assert by_id["user-existing-draft"]["hook"] == "Rev 2"
    assert len(ws["drafts"]) == 2
    assert any(d["title"] == "Clip With Tampered Path" for d in ws["drafts"])
    # Out-of-tree video path must NEVER be linked into output/studio or exposed as a completed job.
    assert ws["jobs"] == []


def test_empty_studio_project_does_not_materialize_studio_json_on_read(isolated_env):
    from backend.models.project import Project, ProjectStatus, ProjectType
    from backend.services.studio import store

    _data_dir, db, client = isolated_env
    project = Project(
        id="fresh-studio",
        name="Fresh Studio Project",
        status=ProjectStatus.PENDING,
        project_type=ProjectType.DEFAULT,
    )
    db.add(project)
    db.commit()
    store.directory(project.id).mkdir(parents=True, exist_ok=True)

    resp = client.get(f"/api/v1/studio/{project.id}")
    assert resp.status_code == 200
    assert resp.json()["drafts"] == []
    assert not (store.directory(project.id) / "metadata" / "studio.json").exists()


def test_bundled_example_project_migrates_seamlessly_to_studio(isolated_env):
    from backend.services import example_project

    _data_dir, db, client = isolated_env
    if not example_project.available():
        pytest.skip("Bundled example assets unavailable")
    project = example_project.create(db)
    resp = client.get(f"/api/v1/studio/{project.id}")
    assert resp.status_code == 200
    ws = resp.json()
    manifest_clips = example_project.load_manifest()["clips"]
    assert len(ws["drafts"]) == len(manifest_clips)
    assert len(ws["jobs"]) == len(manifest_clips)
    for job in ws["jobs"]:
        vid = client.get(f"/api/v1/studio/{project.id}/exports/{job['job_id']}/video")
        assert vid.status_code == 200
        assert len(vid.content) > 1000


def test_filesystem_manifests_sanitized_collection_names_and_media_retry(
    isolated_env, monkeypatch
):
    from backend.models.project import Project, ProjectStatus, ProjectType
    from backend.services.studio import legacy_migration, store

    _data_dir, db, client = isolated_env
    monkeypatch.setattr(
        "backend.services.publish_export._probe",
        lambda _p: {"width": 1080, "height": 1920, "duration": 18.5},
    )

    project = Project(
        id="fs-manifest-proj",
        name="Filesystem Manifest Legacy",
        status=ProjectStatus.COMPLETED,
        project_type=ProjectType.DEFAULT,
    )
    db.add(project)
    db.commit()

    pdir = store.directory(project.id)
    (pdir / "metadata").mkdir(parents=True, exist_ok=True)
    (pdir / "output" / "clips").mkdir(parents=True, exist_ok=True)
    (pdir / "output" / "collections").mkdir(parents=True, exist_ok=True)
    (pdir / "output" / "clips" / "1_intro.mp4").write_bytes(b"clip1-bytes")
    # Sanitized collection filename written by VideoProcessor for "Best:Of"
    (pdir / "output" / "collections" / "Best_Of.mp4").write_bytes(b"col-bytes")

    (pdir / "metadata" / "clips_metadata.json").write_text(
        json.dumps(
            [
                {
                    "id": "1",
                    "generated_title": "Intro Clip",
                    "start_time": "00:00:02,000",
                    "end_time": "00:00:12,000",
                    "final_score": "N/A",
                }
            ]
        ),
        encoding="utf-8",
    )
    (pdir / "metadata" / "collections_metadata.json").write_text(
        json.dumps(
            [
                {
                    "id": "c1",
                    "collection_title": "Best:Of",
                    "collection_summary": "Summary",
                    "clip_ids": ["1"],
                }
            ]
        ),
        encoding="utf-8",
    )

    # Simulate transient media link failure on first GET: drafts persist, media job retries on second GET.
    calls = {"n": 0}
    real_mat = legacy_migration._materialize_studio_video

    def _flaky_mat(src, proj_dir, fname):
        calls["n"] += 1
        if calls["n"] == 1:
            return False
        return real_mat(src, proj_dir, fname)

    monkeypatch.setattr(legacy_migration, "_materialize_studio_video", _flaky_mat)

    first = client.get(f"/api/v1/studio/{project.id}").json()
    # Single-clip collection and standalone clip with same member both migrate without collision!
    assert len(first["drafts"]) == 2
    assert len(first["jobs"]) == 1

    second = client.get(f"/api/v1/studio/{project.id}").json()
    assert len(second["drafts"]) == 2
    assert len(second["jobs"]) == 2
    assert second["jobs"][0]["result"]["duration"] == 18.5


def test_shared_output_ownership_tombstone_safety_edited_export_revision_and_delete_lock(
    isolated_env, monkeypatch
):
    from backend.models.clip import Clip, ClipStatus
    from backend.models.project import Project, ProjectStatus, ProjectType
    from backend.services.project_service import ProjectService
    from backend.services.studio import legacy_migration, store
    from backend.services.studio.models import Draft, Scene

    data_dir, db, client = isolated_env
    monkeypatch.setattr(
        "backend.services.publish_export._probe",
        lambda _p: {"width": 1080, "height": 1920, "duration": 25.0},
    )
    monkeypatch.setattr(
        "backend.services.studio.intelligence._probe",
        lambda _p: {"width": 1080, "height": 1920, "duration": 100.0},
    )

    # Another project's shared collection MP4 must NEVER be claimed by filename collision.
    shared_cols = data_dir / "output" / "collections"
    shared_cols.mkdir(parents=True, exist_ok=True)
    (shared_cols / "Highlights.mp4").write_bytes(b"foreign-project-collection")

    proj = Project(
        id="strict-leg-proj",
        name="Strict Legacy",
        status=ProjectStatus.COMPLETED,
        project_type=ProjectType.DEFAULT,
    )
    db.add(proj)
    db.add(
        Clip(
            id="clip-own-1",
            project_id=proj.id,
            title="Owned Clip",
            start_time=0,
            end_time=20,
            duration=20,
            score=0.9,
            status=ClipStatus.COMPLETED,
        )
    )
    db.commit()

    pdir = store.directory(proj.id)
    (pdir / "metadata").mkdir(parents=True, exist_ok=True)
    (pdir / "output" / "clips").mkdir(parents=True, exist_ok=True)
    clip_mp4 = pdir / "output" / "clips" / "clip-own-1_Owned.mp4"
    clip_mp4.write_bytes(b"owned-clip-bytes")

    # Manifest collection named "Highlights" + unmapped DB UUID tombstone -> must NOT resurrect!
    (pdir / "metadata" / "collections_metadata.json").write_text(
        json.dumps(
            [{"id": "1", "collection_title": "Highlights", "clip_ids": ["clip-own-1"]}]
        ),
        encoding="utf-8",
    )
    (pdir / "metadata" / "deleted_collections.json").write_text(
        json.dumps({"deleted_collection_ids": ["9f8e7d6c-5b4a-3210-fedc-ba9876543210"]}),
        encoding="utf-8",
    )

    # First GET fails materialization; then source MP4 temporarily disappears on second GET;
    # user edits draft to rev 2; then source MP4 returns on third GET -> historical export gets rev 0!
    real_mat = legacy_migration._materialize_studio_video
    attempt = {"n": 0}

    def _controlled_mat(src, proj_dir, fname):
        attempt["n"] += 1
        if attempt["n"] == 1:
            return False
        return real_mat(src, proj_dir, fname)

    monkeypatch.setattr(legacy_migration, "_materialize_studio_video", _controlled_mat)

    ws1 = client.get(f"/api/v1/studio/{proj.id}").json()
    assert len(ws1["drafts"]) == 1  # deleted collection was NOT resurrected
    assert ws1["jobs"] == []

    # Temporarily move MP4 away: pending marker must survive!
    hidden_mp4 = pdir / "output" / "clips" / "clip-own-1.tmp"
    clip_mp4.rename(hidden_mp4)
    ws2 = client.get(f"/api/v1/studio/{proj.id}").json()
    assert ws2["jobs"] == []
    assert store.read(proj.id).get("legacy_media_pending") == ["clip:clip-own-1"]

    # User edits the draft scenes to revision 2 before MP4 comes back.
    d0 = ws2["drafts"][0]
    edited = Draft.model_validate(
        {
            **d0,
            "scenes": [Scene(id=d0["scenes"][0]["id"], label="Trimmed", start=2.0, end=12.0).model_dump()],
        }
    )
    saved = store.save_draft(proj.id, edited)
    assert saved["revision"] == 2

    # Restore MP4: third GET links legacy MP4 as historical revision 0 (not current revision 2!).
    hidden_mp4.rename(clip_mp4)
    ws3 = client.get(f"/api/v1/studio/{proj.id}").json()
    assert len(ws3["jobs"]) == 1
    assert ws3["jobs"][0]["revision"] == 0
    assert store.read(proj.id).get("legacy_media_pending") is None

    # Finally, verify lock acquisition failure aborts project deletion BEFORE committing DB row removal.
    class _BusyLock:
        def __enter__(self):
            raise TimeoutError("studio lock busy")

        def __exit__(self, *args):
            return False

    monkeypatch.setattr(store, "project_lock", lambda _pid: _BusyLock())
    assert ProjectService(db).delete_project_with_files(proj.id) is False
    assert db.query(Project).filter(Project.id == proj.id).count() == 1
