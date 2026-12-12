"""Direct MP4 downloads must honour a remix's cap on both fresh cuts and cache hits."""
import subprocess

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.api.v1 import studio
from backend.api.v1.studio_routes import editor_export
from backend.core.database import get_db
from backend.services.studio import store
from backend.services.studio.models import Draft, Scene
from backend.utils.ffmpeg_utils import get_ffmpeg_path


@pytest.fixture
def clean_source(tmp_path, monkeypatch):
    monkeypatch.setenv("AUTOCLIP_DATA_DIR", str(tmp_path))
    root = store.directory("p1")
    raw = root / "raw"
    raw.mkdir(parents=True)
    subprocess.run([
        get_ffmpeg_path(), "-v", "error", "-f", "lavfi", "-i", "color=blue:s=160x90:r=24:d=16",
        "-f", "lavfi", "-i", "sine=f=440:d=16", "-c:v", "libx264", "-c:a", "aac", str(raw / "input.mp4"),
    ], check=True)
    monkeypatch.setattr(studio, "project_or_404", lambda *_: object())
    return raw / "input.mp4"


@pytest.mark.parametrize("cached", [False, True])
def test_clean_download_checks_encoded_duration_before_publishing_or_reusing(clean_source, cached):
    scene = Scene(id="s", start=0, end=14 if cached else 15.1)
    draft = Draft(id="d1", title="Remix", scenes=[scene], remix_limit_seconds=15)
    limited = store.save_draft("p1", draft, create=True)
    clean = store.directory("p1") / "output" / "studio" / "clean"
    url = "/studio/p1/drafts/d1/clean-video"
    app = FastAPI()
    app.include_router(studio.router, prefix="/studio")
    app.dependency_overrides[get_db] = lambda: None
    with TestClient(app) as client:
        if cached:
            assert client.get(url).status_code == 200
            previous_path, = clean.glob("*.mp4")
            # Even a cache hit under the correct key must pass the cap check.
            previous_path.write_bytes(clean_source.read_bytes())
        response = client.get(url)
        assert response.status_code == 422 and "15 秒" in response.json()["detail"]
        if cached:
            assert previous_path.read_bytes() == clean_source.read_bytes()
        else:
            assert not list(clean.glob("*.mp4"))

        # A relaxed cap can use the same cut without changing the source.
        store.save_draft("p1", Draft.model_validate({**limited, "remix_limit_seconds": 30}))
        allowed = client.get(url)
        assert allowed.status_code == 200 and allowed.headers["content-type"] == "video/mp4"
        assert client.get(url).content == allowed.content


@pytest.mark.parametrize("start,end,cap", [(.00055, 14.0014, 15), (.001, 14.001, 30)])
def test_clean_download_concurrent_misses_cannot_replace_checked_cut(clean_source, monkeypatch, start, end, cap):
    # Both cuts round to [0.001, 14.001]. Either FFmpeg's duration or the cap differs.
    first = Draft(id="d1", title="Remix", remix_limit_seconds=cap,
                  scenes=[Scene(id="s", start=start, end=end)])
    saved = store.save_draft("p1", first, create=True)
    render = editor_export._render_clean_source_mp4
    pending = []

    def interleave(source, scenes, dest, *, limit):
        # Pause the first miss. The other request checks its cut, but FileResponse
        # doesn't open that path until after the first request finishes rendering.
        monkeypatch.setattr(editor_export, "_render_clean_source_mp4", render)
        strict = Scene(id="s", start=.001, end=14.001)
        store.save_draft("p1", Draft.model_validate({**saved, "scenes": [strict], "remix_limit_seconds": 15}))
        response = editor_export.clean_source_video("p1", "d1")
        pending.append((response.path, response.path.read_bytes()))
        render(source, scenes, dest, limit=limit)

    monkeypatch.setattr(editor_export, "_render_clean_source_mp4", interleave)
    first_response = editor_export.clean_source_video("p1", "d1")
    (strict_path, checked), = pending
    assert strict_path.read_bytes() == checked
    assert first_response.path != strict_path
