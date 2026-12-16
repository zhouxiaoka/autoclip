"""Style source, editing and compatibility boundaries."""

import json

import pytest

from backend.services.studio.templates import cloner
from backend.services.studio.templates.cloner_parts.media_and_vision import (
    _merge_blueprint_delta as edit,
)
from backend.services.studio.templates.cloner_parts.style_document import (
    SOURCE_FILE,
    StyleDocument,
)


def blue():
    return edit(
        cloner.StyleBlueprint(caption_paint="highlight"),
        {
            "caption_spec": {
                "backdrop": {"mode": "line", "color": "#1122FF"},
                "glow": {"enabled": True, "radius_px": 12, "strength": 1.6},
            }
        },
    )


def test_nested_to_flat_removes_backdrop():
    restored = edit(blue(), {"caption_paint": "highlight"})
    assert restored.caption_spec.backdrop.mode == "none"
    assert restored.caption_spec.glow.strength == 1.6


def test_explicit_backdrop_is_independent_of_edit_dialect():
    flat = edit(blue(), {"accent_color": "#112233"})
    nested = edit(blue(), {"caption_spec": {"fill": {"accent_color": "#112233"}}})
    assert flat == nested
    assert flat.caption_spec.backdrop.color == "#1122FF"


def test_static_face_and_weight_resolve_together():
    bp = edit(blue(), {"matched_face": "anton"})
    assert bp.caption_spec.font.weight == 400


def test_inherited_color_and_explicit_color_survive_edits():
    inherited = edit(
        cloner.StyleBlueprint(caption_paint="line_box"), {"accent_color": "#ABCDEF"}
    )
    assert inherited.caption_spec.backdrop.color == "#ABCDEF"
    frozen = edit(inherited, {"caption_spec": {"backdrop": {"follow_accent": False}}})
    assert (
        edit(frozen, {"accent_color": "#112233"}).caption_spec.backdrop.color
        == "#ABCDEF"
    )


def test_reopen_edit_copy_without_model(tmp_path, monkeypatch):
    from backend.services.studio.templates import registry

    monkeypatch.setenv("AUTOCLIP_DATA_DIR", str(tmp_path))
    root = registry.user_templates_root()
    job = cloner.start_clone_job(
        prompt_hint="test",
        sync_run=True,
        render_preview=False,
        vision_caller=lambda _: blue().model_dump(),
    )
    original = cloner.save_clone_job(job["job_id"])["installed"]
    path = root / original / "style-source.json"
    raw = path.read_bytes()
    doc = json.loads(raw)
    assert set(doc) == {"schema_version", "settings", "caption"}
    assert "caption_paint" not in doc["settings"]
    assert "caption_px" not in doc["settings"]
    assert b"prompt_hint" not in raw
    monkeypatch.setattr(
        cloner, "infer_blueprint", lambda **kw: pytest.fail("unexpected model call")
    )
    copy = cloner.reopen_clone_job(original, render_preview=False, sync_run=True)
    assert copy["status"] == "ready"
    assert copy["blueprint"] == job["blueprint"]
    assert copy["template_id"] != original
    result = cloner.refine_clone_job(
        copy["job_id"],
        instruction="remove backdrop",
        vision_caller=lambda _: {"caption_paint": "highlight"},
        render_preview=False,
    )
    assert result["blueprint"]["caption_spec"]["backdrop"]["mode"] == "none"
    assert (
        cloner.revert_clone_job(copy["job_id"], render_preview=False)["blueprint"]
        == job["blueprint"]
    )
    second = cloner.save_clone_job(copy["job_id"])["installed"]
    assert (
        path.read_bytes() == raw == (root / second / "style-source.json").read_bytes()
    )


def test_reopen_rejects_missing_and_newer_source(tmp_path, monkeypatch):
    from backend.core.failure_codes import UserFacingError
    from backend.services.studio.templates import registry

    monkeypatch.setenv("AUTOCLIP_DATA_DIR", str(tmp_path))
    folder = registry.user_templates_root() / "future"
    folder.mkdir(parents=True)
    (folder / "style-source.json").write_text('{"schema_version":2}', encoding="utf-8")
    for slug in ("future", "legacy", "../outside"):
        with pytest.raises(UserFacingError):
            cloner.reopen_clone_job(slug, sync_run=True, render_preview=False)


def test_edit_copy_route(tmp_path, monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from backend.api.v1.studio_routes.templates import router

    monkeypatch.setenv("AUTOCLIP_DATA_DIR", str(tmp_path))
    job = cloner.start_clone_job(
        prompt_hint="sample",
        sync_run=True,
        render_preview=False,
        vision_caller=lambda _: {"name_en": "Edit Route"},
    )
    original = cloner.save_clone_job(job["job_id"])["installed"]
    monkeypatch.setattr(cloner, "render_clone_preview", lambda *args, **kwargs: None)
    reopen = cloner.reopen_clone_job
    monkeypatch.setattr(
        cloner, "reopen_clone_job", lambda slug: reopen(slug, sync_run=True)
    )
    app = FastAPI()
    app.include_router(router)
    with TestClient(app) as client:
        assert client.post("/templates/legacy/edit-copy").status_code == 422
        response = client.post(f"/templates/{original}/edit-copy")
        assert response.status_code == 200
        assert response.json()["status"] == "ready"
        assert response.json()["template_id"] != original


def test_concurrent_revert_cannot_pop_initial_revision(tmp_path, monkeypatch):
    """Concurrent Undo calls on a 2-revision job must never pop the initial revision."""
    from backend.core.failure_codes import UserFacingError

    monkeypatch.setenv("AUTOCLIP_DATA_DIR", str(tmp_path))
    job = cloner.start_clone_job(
        prompt_hint="base",
        sync_run=True,
        render_preview=False,
        vision_caller=lambda _: {"caption_px": 60, "accent_color": "#FFE548"},
    )
    cloner.refine_clone_job(
        job["job_id"],
        variable_overrides={"accent_color": "#1122FF"},
        render_preview=False,
    )

    real_synth = cloner.synthesize_template_dir
    entered = {"done": False}

    def racy_synth(tid, bp, dest):
        res = real_synth(tid, bp, dest)
        if not entered["done"]:
            entered["done"] = True
            # Simulate a concurrent Undo completing before this call reaches the commit lock.
            cloner.revert_clone_job(job["job_id"], render_preview=False)
        return res

    monkeypatch.setattr(cloner, "synthesize_template_dir", racy_synth)
    with pytest.raises(UserFacingError):
        cloner.revert_clone_job(job["job_id"], render_preview=False)

    after = cloner.get_clone_job(job["job_id"])
    assert after["revision"] == 1
    assert after["blueprint"]["accent_color"] == "#FFE548"


def test_save_clone_job_uses_staging_and_cleans_up_on_copy_failure(tmp_path, monkeypatch):
    """Mid-copy failure during save must clean up staging without leaving a partial final_dir, allowing retry."""
    from pathlib import Path

    monkeypatch.setenv("AUTOCLIP_DATA_DIR", str(tmp_path))
    user_root = tmp_path / "user_templates"
    job = cloner.start_clone_job(
        prompt_hint="atomic save",
        sync_run=True,
        render_preview=False,
        vision_caller=lambda _: {"name_en": "Atomic Save"},
    )

    real_copytree = cloner.shutil.copytree
    attempts = {"n": 0}

    def flaky_copytree(src, dst, *args, **kwargs):
        attempts["n"] += 1
        if attempts["n"] == 1:
            Path(dst).mkdir(parents=True, exist_ok=True)
            (Path(dst) / "partial.tmp").write_text("partial", encoding="utf-8")
            raise OSError("simulated disk full")
        return real_copytree(src, dst, *args, **kwargs)

    monkeypatch.setattr(cloner.shutil, "copytree", flaky_copytree)
    with pytest.raises(OSError, match="simulated disk full"):
        cloner.save_clone_job(job["job_id"], user_root=user_root)

    # Neither final_dir nor staging dir should remain after failure
    assert list(user_root.iterdir()) == []

    # Retry succeeds cleanly once disk space is freed
    saved = cloner.save_clone_job(job["job_id"], user_root=user_root)
    assert (user_root / saved["installed"] / "template.yaml").is_file()


def test_synthesize_template_dir_accepts_style_document_without_blueprint_roundtrip(tmp_path, monkeypatch):
    """Style Clone 3B: synthesize_template_dir consumes StyleDocument natively without bouncing through StyleBlueprint."""
    doc = StyleDocument.from_blueprint(cloner.StyleBlueprint(name_en="Doc Native", name_zh="原生文档"))

    def _forbid_roundtrip(*_args, **_kwargs):
        raise AssertionError("StyleDocument must not round-trip through StyleBlueprint during synthesis")

    monkeypatch.setattr(StyleDocument, "from_blueprint", classmethod(_forbid_roundtrip))
    monkeypatch.setattr(StyleDocument, "blueprint", _forbid_roundtrip)

    dest = cloner.synthesize_template_dir("doc_native", doc, tmp_path / "doc_native")
    assert (dest / SOURCE_FILE).is_file()
    assert (dest / "template.yaml").is_file()
    assert (dest / "template.js").is_file()
    restored = StyleDocument.model_validate_json((dest / SOURCE_FILE).read_bytes())
    assert restored.settings.name_en == "Doc Native"
    assert restored.settings.name_zh == "原生文档"


def test_reopen_refine_revert_save_operate_on_style_document(tmp_path, monkeypatch):
    """Clone job lifecycle preserves StyleDocument natively across source start, refine, revert, and save."""
    monkeypatch.setenv("AUTOCLIP_DATA_DIR", str(tmp_path))
    source_doc = StyleDocument.from_blueprint(
        cloner.StyleBlueprint(name_en="Direct Doc", name_zh="直通文档", accent_color="#FFE548")
    )

    job = cloner.start_clone_job(source=source_doc, sync_run=True, render_preview=False)
    assert job["status"] == "ready"
    assert job["revision"] == 1

    refined = cloner.refine_clone_job(
        job["job_id"],
        variable_overrides={"accent_color": "#00E5FF", "font_scale": "L"},
        render_preview=False,
    )
    assert refined["revision"] == 2
    assert refined["blueprint"]["accent_color"] == "#00E5FF"
    assert refined["blueprint"]["font_scale"] == "L"

    reverted = cloner.revert_clone_job(job["job_id"], render_preview=False)
    assert reverted["revision"] == 1
    assert reverted["blueprint"]["accent_color"] == "#FFE548"

    user_root = tmp_path / "installed_templates"
    saved = cloner.save_clone_job(job["job_id"], name_zh="保存后名称", user_root=user_root)
    saved_doc = StyleDocument.model_validate_json((user_root / saved["installed"] / SOURCE_FILE).read_bytes())
    assert saved_doc.settings.name_zh == "保存后名称"
