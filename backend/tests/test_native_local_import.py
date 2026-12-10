"""Desktop in-place imports, sibling SRT matching, and linked-source recovery."""
from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.api import internal_imports
from backend.core import launch_token
from backend.services import simple_pipeline_adapter
from backend.services.publish_export import find_source_srt, find_source_video
from backend.services.project_service import ProjectService
from backend.services.studio import import_queue, jobs, pipeline_resume, preflight, source_resolver, store
from backend.tests.test_studio import root
from backend.core.database import SessionLocal, engine
from backend.models.base import Base
from backend.models.project import Project, ProjectStatus  # noqa: F401 - register metadata before create_all


def _all_strings(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for key, item in value.items():
            yield from _all_strings(key)
            yield from _all_strings(item)
    elif isinstance(value, (list, tuple)):
        for item in value:
            yield from _all_strings(item)


def assert_public_response_hides_linked_source(response, video: Path):
    """Check raw JSON and parsed strings without missing JSON-escaped backslashes."""
    assert response.status_code < 500, response.text
    payload = response.json()
    candidates = [response.text, *list(_all_strings(payload))]
    private = {
        str(video),
        str(video.parent),
        "测试 视频",
        "autoclip-evidence",
    }
    for candidate in candidates:
        normalized = candidate.replace("\\\\", "\\").replace("/", "\\").casefold()
        for marker in private:
            assert marker.replace("/", "\\").casefold() not in normalized, (
                f"{response.request.method} {response.request.url} leaked {marker!r}: {response.text}"
            )
        assert not re.search(r"(?<![a-z0-9])[a-z]:[\\/]", normalized, re.I), (
            f"{response.request.method} {response.request.url} leaked a drive path: {response.text}"
        )


def queue_payload(path: Path, item_id: str = "native-item"):
    return {
        "batch_key": f"native-batch-{item_id}",
        "name": "Native batch",
        "options": {
            "goal": "auto",
            "language": "source",
            "platforms": ["douyin"],
            "auto_start": True,
            "source_window": None,
        },
        "items": [{
            "id": item_id,
            "name": path.name,
            "extension": path.suffix.lower(),
            "size": path.stat().st_size,
            "duration": 30,
            "source_window": "full",
        }],
        "start_immediately": False,
    }


def test_chinese_case_insensitive_srt(tmp_path):
    folder = tmp_path / "中文 目录"
    folder.mkdir()
    video = folder / "访谈 片段.FLV"
    subtitle = folder / "访谈 片段.SRT"
    video.write_bytes(b"flv")
    subtitle.write_text("1\n00:00:00,000 --> 00:00:01,000\n你好\n", encoding="utf-8")

    assert source_resolver.canonical_media_file(video) == video.resolve()
    assert source_resolver.sibling_subtitle(video) == subtitle


def test_windows_verbatim_prefix_branch_with_scoped_platform(monkeypatch):
    monkeypatch.setattr(source_resolver.sys, "platform", "win32")
    assert source_resolver.strip_windows_verbatim_prefix(r"\\?\C:\媒体\片段.flv") == r"C:\媒体\片段.flv"
    assert source_resolver.strip_windows_verbatim_prefix(r"\\?\UNC\server\share\片段.flv") == r"\\server\share\片段.flv"


def test_linked_source_requires_a_readable_open(monkeypatch, tmp_path):
    video = tmp_path / "readable.flv"
    video.write_bytes(b"video")
    original_open = Path.open

    def denied(path, *args, **kwargs):
        if path == video.resolve() and args and args[0] == "rb":
            raise PermissionError("denied")
        return original_open(path, *args, **kwargs)

    monkeypatch.setattr(Path, "open", denied)
    with pytest.raises(source_resolver.LinkedSourceMissing):
        source_resolver.canonical_media_file(video)


def test_linked_flv_does_not_copy_video_and_records_sibling_origin(root, tmp_path):
    folder = tmp_path / "外部 素材"
    folder.mkdir()
    video = folder / "直播 回放.FLV"
    subtitle = folder / "直播 回放.SRT"
    video.write_bytes(b"x" * 4096)
    subtitle.write_text("1\n00:00:00,000 --> 00:00:01,000\n字幕\n", encoding="utf-8")

    payload = queue_payload(video)
    import_queue.create_batch(**payload)
    item = import_queue.link_source("native-item", video)

    assert item["status"] == "ready"
    assert item["source_rel"] is None
    item_dir = import_queue.item_directory("native-item")
    assert not any(path.suffix.lower() == ".flv" for path in item_dir.iterdir())
    link = json.loads((item_dir / "source-link.json").read_text(encoding="utf-8"))
    assert link["path"] == str(video.resolve())
    assert link["subtitle_origin"] == "attached_sibling"

    public = import_queue.public_item(item)
    assert public["source_kind"] == "linked"
    assert public["source_available"] is True
    assert public["has_subtitle"] is True
    assert public["subtitle_origin"] == "attached_sibling"


def test_missing_linked_source_is_recovered_as_missing_source(root, tmp_path):
    video = tmp_path / "move-me.mp4"
    video.write_bytes(b"video")
    import_queue.create_batch(**queue_payload(video))
    import_queue.link_source("native-item", video)
    video.unlink()

    import_queue.reconcile_startup(cleanup_uploads=False)
    assert import_queue.get_item("native-item")["status"] == "missing_source"
    public = import_queue.public_item(import_queue.get_item("native-item"))
    assert public["source_kind"] == "linked"
    assert public["source_available"] is False


def test_linked_source_handoff_creates_project_pointer_without_raw_video_copy(root, tmp_path):
    Base.metadata.create_all(bind=engine)
    video = tmp_path / "大文件 空格.FLV"
    subtitle = tmp_path / "大文件 空格.SRT"
    video.write_bytes(b"x" * 8192)
    subtitle.write_text("1\n00:00:00,000 --> 00:00:01,000\n字幕\n", encoding="utf-8")
    import_queue.create_batch(**queue_payload(video))
    import_queue.link_source("native-item", video)
    item = import_queue.get_item("native-item")

    project_id, target = import_queue._ensure_project(item, import_queue._preferences(item))

    assert target == video.resolve()
    assert (store.directory(project_id) / "raw" / "input.srt").is_file()
    assert not any(
        path.suffix.lower() in source_resolver.VIDEO_SUFFIXES
        for path in (store.directory(project_id) / "raw").iterdir()
    )
    link = source_resolver.read_source_link(project_id)
    assert link and link["path"] == str(video.resolve())
    assert link["subtitle_origin"] == "attached_sibling"
    with SessionLocal() as db:
        assert (db.get(Project, project_id).processing_config or {}).get("source_kind") == "linked"


def test_public_project_and_studio_apis_hide_linked_source_path(root, tmp_path):
    Base.metadata.create_all(bind=engine)
    folder = tmp_path / "测试 视频" / "autoclip-evidence"
    folder.mkdir(parents=True)
    video = folder / "验收长片.FLV"
    subtitle = folder / "验收长片.SRT"
    video.write_bytes(b"x" * 8192)
    subtitle.write_text("1\n00:00:00,000 --> 00:00:02,000\n字幕\n", encoding="utf-8")
    item_id = "privacy-linked-item"
    project_id = import_queue._project_id(item_id)
    with SessionLocal() as db:
        existing = db.get(Project, project_id)
        if existing is not None:
            db.delete(existing)
            db.commit()
    if store.directory(project_id).exists():
        import shutil
        shutil.rmtree(store.directory(project_id))

    import_queue.create_batch(**queue_payload(video, item_id=item_id))
    import_queue.link_source(item_id, video, subtitle.read_bytes(), subtitle_origin="attached_sibling")
    item = import_queue.get_item(item_id)
    project_id, target = import_queue._ensure_project(item, import_queue._preferences(item))
    store.write(project_id, {
        "drafts": [],
        "events": [],
        "jobs": [],
        "output_variants": [],
        "analysis": {"status": "awaiting_confirmation", "phase": "screening"},
        "plan": {},
    })

    from backend.api.v1.projects import router as projects_router
    from backend.api.v1.studio import router as studio_router

    app = FastAPI()
    app.include_router(projects_router, prefix="/api/v1/projects")
    app.include_router(studio_router, prefix="/api/v1/studio")
    client = TestClient(app, raise_server_exceptions=False)

    responses = {
        "project list": client.get("/api/v1/projects/", params={"search": "验收长片"}),
        "project detail": client.get(f"/api/v1/projects/{project_id}"),
        "studio workspace": client.get(f"/api/v1/studio/{project_id}"),
        "studio preview status": client.get(f"/api/v1/studio/{project_id}/source-preview"),
        "studio queue": client.get("/api/v1/studio/import-queue"),
    }
    for label, response in responses.items():
        assert response.status_code == 200, f"{label}: {response.text}"
        assert_public_response_hides_linked_source(response, video)

    detail = responses["project detail"].json()
    assert detail["source_file"] == video.name
    assert detail["video_path"] == video.name
    source_resolver.source_link_path(project_id).unlink()
    detail_without_sidecar = client.get(f"/api/v1/projects/{project_id}")
    assert detail_without_sidecar.status_code == 200
    assert detail_without_sidecar.json()["source_file"] == video.name
    assert_public_response_hides_linked_source(detail_without_sidecar, video)
    source_resolver.write_source_link(project_id, video, subtitle_origin="attached_sibling")

    moved = video.with_name("验收长片_moved.FLV")
    video.replace(moved)
    try:
        with SessionLocal() as db:
            project = db.get(Project, project_id)
            project.status = ProjectStatus.FAILED
            db.commit()
        missing = client.post(f"/api/v1/projects/{project_id}/process")
        assert missing.status_code == 400
        assert_public_response_hides_linked_source(missing, video)
        assert_public_response_hides_linked_source(
            client.get(f"/api/v1/projects/{project_id}"),
            video,
        )
    finally:
        moved.replace(video)

    with SessionLocal() as db:
        project = db.get(Project, "managed-public-path")
        if project is not None:
            db.delete(project)
            db.commit()
        managed_path = store.directory("managed-public-path") / "raw" / "input.mp4"
        managed_path.parent.mkdir(parents=True)
        managed_path.write_bytes(b"managed")
        db.add(Project(
            id="managed-public-path",
            name="Managed path compatibility",
            video_path=str(managed_path),
            processing_config={},
            project_metadata={},
        ))
        db.commit()
        managed = ProjectService(db).get_project_with_stats("managed-public-path")
        assert managed.source_file == str(managed_path)
        assert managed.video_path == str(managed_path)

    assert target == video.resolve()


def test_process_and_retry_dispatch_the_verified_linked_video_and_subtitle_pair(
    root, tmp_path, monkeypatch
):
    Base.metadata.create_all(bind=engine)
    video = tmp_path / "retry-linked.FLV"
    subtitle = tmp_path / "retry-linked.SRT"
    video.write_bytes(b"x" * 4096)
    subtitle.write_text("1\n00:00:00,000 --> 00:00:02,000\n字幕\n", encoding="utf-8")
    item_id = "retry-linked-item"
    import_queue.create_batch(**queue_payload(video, item_id=item_id))
    import_queue.link_source(item_id, video)
    item = import_queue.get_item(item_id)
    project_id, _target = import_queue._ensure_project(item, import_queue._preferences(item))

    import backend.api.v1.projects as projects_api
    from backend.api.v1 import transcription_gate as transcription_gate_module
    from backend.pipeline import runner

    async def gate_for_project(_project_id):
        return None

    async def gate_for_paths(_video, _subtitle):
        return None

    dispatched = []
    monkeypatch.setattr(transcription_gate_module, "for_project", gate_for_project)
    monkeypatch.setattr(projects_api, "_transcription_gate", gate_for_paths)
    monkeypatch.setattr(
        runner,
        "submit_video_pipeline_task",
        lambda **kwargs: dispatched.append(kwargs) or {
            "success": True,
            "task_id": f"task-{len(dispatched)}",
            "celery_task_id": f"celery-{len(dispatched)}",
        },
    )
    app = FastAPI()
    app.include_router(projects_api.router, prefix="/api/v1/projects")
    client = TestClient(app, raise_server_exceptions=False)

    for endpoint in ("process", "retry"):
        with SessionLocal() as db:
            project = db.get(Project, project_id)
            project.status = ProjectStatus.FAILED
            db.commit()
        response = client.post(f"/api/v1/projects/{project_id}/{endpoint}")
        assert response.status_code == 200, response.text

    assert len(dispatched) == 2
    expected_subtitle = str(store.directory(project_id) / "raw" / "input.srt")
    for kwargs in dispatched:
        assert kwargs["input_video_path"] == str(video.resolve())
        assert kwargs["input_srt_path"] == expected_subtitle
        assert "linked video" not in str(kwargs).lower()


def test_legacy_source_file_project_keeps_absolute_path_contract(root):
    Base.metadata.create_all(bind=engine)
    project_id = "legacy-source-file"
    legacy_path = root.parent / "legacy-media" / "lesson.mp4"
    with SessionLocal() as db:
        project = db.get(Project, project_id)
        if project is not None:
            db.delete(project)
            db.commit()
        db.add(Project(
            id=project_id,
            name="Legacy source_file",
            video_path=str(legacy_path),
            processing_config={},
            project_metadata={},
        ))
        db.commit()
        response = ProjectService(db).get_project_with_stats(project_id)
        assert response.source_file == str(legacy_path)
        assert response.video_path == str(legacy_path)


def test_source_resolver_reads_linked_project_and_preserves_attached_sibling_on_fresh(root, tmp_path):
    external = tmp_path / "external with space.flv"
    external.write_bytes(b"video")
    project_id = "linked-project"
    metadata = store.directory(project_id) / "metadata"
    raw = store.directory(project_id) / "raw"
    raw.mkdir(parents=True)
    (raw / "input.srt").write_text("1\n00:00:00,000 --> 00:00:01,000\nx\n", encoding="utf-8")
    source_resolver.write_source_link(project_id, external)
    pipeline_resume.record_srt_origin(metadata, "attached_sibling", video=external)

    source, subtitle = source_resolver.project_inputs(project_id)
    assert source == external.resolve()
    assert subtitle == raw / "input.srt"
    assert find_source_video(project_id) == external.resolve()
    assert find_source_srt(project_id) == subtitle
    assert jobs.source(project_id) == external.resolve()
    resolved = preflight.project_inputs(project_id)
    assert resolved is not None and resolved.video == external.resolve() and resolved.subtitle == subtitle

    pipeline_resume.clear_pipeline_cache(metadata, raw_dir=raw)
    assert subtitle.is_file()


def test_fresh_redo_restores_attached_sibling_origin_from_source_link(root, tmp_path):
    external = tmp_path / "external.flv"
    external.write_bytes(b"video")
    project_id = "fresh-linked-project"
    raw = store.directory(project_id) / "raw"
    raw.mkdir(parents=True)
    subtitle = raw / "input.srt"
    subtitle.write_text("1\n00:00:00,000 --> 00:00:01,000\nx\n", encoding="utf-8")
    store.write(project_id, {
        "drafts": [],
        "events": [],
        "jobs": [],
        "analysis": {"status": "failed", "phase": "production"},
    })
    source_resolver.write_source_link(project_id, external, subtitle_origin="attached_sibling")
    pipeline_resume.record_srt_origin(root.parent / project_id / "metadata", "attached_sibling", video=external)

    pipeline_resume.clear_pipeline_cache(root.parent / project_id / "metadata", raw_dir=raw)
    assert subtitle.is_file()
    assert not (root.parent / project_id / "metadata" / "pipeline_stamp.json").exists()

    simple_pipeline_adapter.mark_transcription_skipped(project_id, root.parent / project_id / "metadata")
    transcription = store.read(project_id)["analysis"]["transcription"]
    assert transcription["state"] == "skipped"
    assert transcription["origin"] == "attached_sibling"


def test_transcription_skip_is_explicit_and_origin_is_persisted(root):
    project_id = "p1"
    metadata = store.directory(project_id) / "metadata"
    store.write(project_id, {
        "drafts": [],
        "events": [],
        "jobs": [],
        "analysis": {"status": "running", "phase": "production", "message": "制作中"},
    })
    pipeline_resume.record_srt_origin(metadata, "attached_sibling")

    simple_pipeline_adapter.mark_transcription_skipped(project_id, metadata)

    analysis = store.read(project_id)["analysis"]
    assert analysis["transcription"] == {
        "state": "skipped",
        "origin": "attached_sibling",
        "source": "existing_srt",
    }
    assert "已跳过语音转字幕" in analysis["progress_message"]


def test_internal_link_endpoint_requires_the_per_launch_token(root, tmp_path, monkeypatch):
    video = tmp_path / "token 视频.FLV"
    subtitle = tmp_path / "token 视频.SRT"
    video.write_bytes(b"video")
    subtitle.write_text("1\n00:00:00,000 --> 00:00:01,000\nx\n", encoding="utf-8")
    import_queue.create_batch(**queue_payload(video))

    app = FastAPI()
    app.include_router(internal_imports.router)
    client = TestClient(app)
    body = {
        "items": [{
            "item_id": "native-item",
            "video_path": str(video),
            "subtitle_path": str(subtitle),
        }]
    }
    monkeypatch.setattr(internal_imports, "_loopback", lambda _request: True)
    monkeypatch.setattr(launch_token, "_token", "desktop-secret")

    assert client.post("/internal/import/link-sources", json=body).status_code == 403
    response = client.post(
        "/internal/import/link-sources",
        json=body,
        headers={"X-Autoclip-Local-Token": "desktop-secret"},
    )
    assert response.status_code == 200, response.text
    assert response.json()["items"][0]["source_kind"] == "linked"
    assert response.json()["items"][0]["subtitle_origin"] == "attached_sibling"


def test_internal_link_endpoint_backend_casefold_keeps_attached_sibling_origin(
    root, tmp_path, monkeypatch
):
    video = tmp_path / "访谈É.FLV"
    subtitle = tmp_path / "访谈é.SRT"
    video.write_bytes(b"video")
    subtitle.write_text("1\n00:00:00,000 --> 00:00:01,000\nx\n", encoding="utf-8")
    import_queue.create_batch(**queue_payload(video))

    app = FastAPI()
    app.include_router(internal_imports.router)
    client = TestClient(app)
    monkeypatch.setattr(internal_imports, "_loopback", lambda _request: True)
    monkeypatch.setattr(launch_token, "_token", "desktop-secret")

    response = client.post(
        "/internal/import/link-sources",
        json={"items": [{"item_id": "native-item", "video_path": str(video)}]},
        headers={"X-Autoclip-Local-Token": "desktop-secret"},
    )

    assert response.status_code == 200, response.text
    item = response.json()["items"][0]
    assert item["subtitle_origin"] == "attached_sibling"
    assert item["has_subtitle"] is True


def test_internal_link_endpoint_rejects_oversized_srt_without_accepting_item(
    root, tmp_path, monkeypatch
):
    video = tmp_path / "bounded.FLV"
    subtitle = tmp_path / "bounded.SRT"
    video.write_bytes(b"video")
    subtitle.write_bytes(b"x" * (source_resolver.SUBTITLE_MAX_BYTES + 1))
    import_queue.create_batch(**queue_payload(video))

    app = FastAPI()
    app.include_router(internal_imports.router)
    client = TestClient(app)
    monkeypatch.setattr(internal_imports, "_loopback", lambda _request: True)
    monkeypatch.setattr(launch_token, "_token", "desktop-secret")
    response = client.post(
        "/internal/import/link-sources",
        json={
            "items": [{
                "item_id": "native-item",
                "video_path": str(video),
                "subtitle_path": str(subtitle),
            }]
        },
        headers={"X-Autoclip-Local-Token": "desktop-secret"},
    )

    assert response.status_code == 422
    assert import_queue.get_item("native-item")["status"] == "needs_source"
    assert_public_response_hides_linked_source(response, video)


def test_internal_link_endpoint_does_not_forward_private_path_on_os_error(root, tmp_path, monkeypatch):
    video = tmp_path / "private 绝对路径 视频.FLV"
    video.write_bytes(b"video")
    import_queue.create_batch(**queue_payload(video))

    app = FastAPI()
    app.include_router(internal_imports.router)
    client = TestClient(app)
    body = {"items": [{"item_id": "native-item", "video_path": str(video)}]}
    private_error = f"cannot read {video.resolve()}"

    def fail_link(*_args, **_kwargs):
        raise OSError(private_error)

    monkeypatch.setattr(internal_imports, "_loopback", lambda _request: True)
    monkeypatch.setattr(launch_token, "_token", "desktop-secret")
    monkeypatch.setattr(internal_imports.import_queue, "link_source", fail_link)

    response = client.post(
        "/internal/import/link-sources",
        json=body,
        headers={"X-Autoclip-Local-Token": "desktop-secret"},
    )

    assert response.status_code == 422
    assert_public_response_hides_linked_source(response, video)
    payload = response.json()
    assert payload["detail"]["code"] == "source_unreadable"


def test_deleting_linked_project_preserves_external_video_and_sibling_srt(root, tmp_path):
    Base.metadata.create_all(bind=engine)
    item_id = "delete-linked-item"
    project_id = import_queue._project_id(item_id)
    with SessionLocal() as db:
        existing = db.get(Project, project_id)
        if existing is not None:
            db.delete(existing)
            db.commit()
        if store.directory(project_id).exists():
            import shutil
            shutil.rmtree(store.directory(project_id))

    folder = tmp_path / "用户原目录"
    folder.mkdir()
    video = folder / "保留 视频.FLV"
    subtitle = folder / "保留 视频.SRT"
    video.write_bytes(b"video")
    subtitle.write_text("1\n00:00:00,000 --> 00:00:01,000\n字幕\n", encoding="utf-8")
    import_queue.create_batch(**queue_payload(video, item_id=item_id))
    import_queue.link_source(item_id, video)
    item = import_queue.get_item(item_id)
    project_id, target = import_queue._ensure_project(item, import_queue._preferences(item))
    project_dir = store.directory(project_id)

    assert target == video.resolve()
    assert project_dir.is_dir()
    with SessionLocal() as db:
        assert ProjectService(db).delete_project_with_files(project_id) is True

    assert not project_dir.exists()
    assert video.is_file()
    assert subtitle.is_file()


def test_source_timeline_subtitle_is_mapped_to_concatenated_clip_timeline(
    tmp_path,
):
    import pysrt

    from backend.services.studio.jobs_parts import render_export
    from backend.services.studio.models import Draft, Scene

    source = tmp_path / "source.srt"
    source.write_text(
        "1\n00:00:11,000 --> 00:00:12,000\nfirst\n\n"
        "2\n00:00:31,000 --> 00:00:32,000\nsecond\n",
        encoding="utf-8",
    )
    draft = Draft(
        id="draft-one",
        title="Mapped",
        scenes=[
            Scene(id="scene-one", start=10, end=15),
            Scene(id="scene-two", start=30, end=34),
        ],
    )
    destination = tmp_path / "clip.srt"

    mapped = render_export._clip_aligned_subtitle(source, draft, destination)

    assert mapped == destination
    cues = pysrt.open(str(destination), encoding="utf-8")
    assert [(cue.start.ordinal, cue.end.ordinal, cue.text) for cue in cues] == [
        (1000, 2000, "first"),
        (6000, 7000, "second"),
    ]


def test_mapped_subtitles_follow_frame_aligned_output_order(tmp_path):
    import pysrt

    from backend.services.studio.jobs_parts import render_export
    from backend.services.studio.models import Draft, Scene
    from backend.services.studio.packaging_render import timeline

    source = tmp_path / "source-order.srt"
    source.write_text(
        "1\n00:00:00,500 --> 00:00:01,500\nearly\n\n"
        "2\n00:00:52,000 --> 00:00:55,000\nlate\n",
        encoding="utf-8",
    )
    draft = Draft(
        id="reordered",
        title="Reordered",
        scenes=[
            Scene(id="late-scene", start=50, end=60.017),
            Scene(id="early-scene", start=0, end=2.017),
        ],
    )
    destination = tmp_path / "ordered.srt"

    assert render_export._clip_aligned_subtitle(source, draft, destination) == destination
    cues = pysrt.open(str(destination), encoding="utf-8")
    offsets = timeline(draft.scenes)
    assert [cue.index for cue in cues] == [1, 2]
    assert [cue.text for cue in cues] == ["late", "early"]
    assert cues[0].start.ordinal == round((offsets[0][2] + 2.0) * 1000)
    assert cues[1].start.ordinal == round((offsets[1][2] + 0.5) * 1000)


def test_planning_sentinel_distinguishes_omitted_srt_from_explicit_none(tmp_path):
    from backend.services.studio import local_evidence
    from backend.services.studio import planning

    video = tmp_path / "source.mp4"
    video.write_bytes(b"video")
    (tmp_path / "input.srt").write_text(
        "1\n00:00:00,000 --> 00:00:01,000\none\n\n"
        "2\n00:00:02,000 --> 00:00:03,000\ntwo\n",
        encoding="utf-8",
    )
    assert planning._resolved_srt_argument(video, planning._SRT_UNSET) == video.parent / "input.srt"
    assert planning._resolved_srt_argument(video, None) is None
    assert local_evidence.inspect_subtitles(video, 10)["subtitle_status"] == "available"
    assert local_evidence.inspect_subtitles(video, 10, None)["subtitle_status"] == "missing"
