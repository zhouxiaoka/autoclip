"""Direct MP4 downloads must honour a remix's cap on both fresh cuts and cache hits."""
import subprocess

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.api.v1 import studio
from backend.core.database import get_db
from backend.services.studio import store
from backend.services.studio.models import Draft, Scene
from backend.utils.ffmpeg_utils import get_ffmpeg_path


@pytest.mark.parametrize("cached", [False, True])
def test_clean_download_checks_encoded_duration_before_publishing_or_reusing(tmp_path, monkeypatch, cached):
    monkeypatch.setenv("AUTOCLIP_DATA_DIR", str(tmp_path))
    root = store.directory("p1")
    raw = root / "raw"
    raw.mkdir(parents=True)
    subprocess.run([
        get_ffmpeg_path(), "-v", "error", "-f", "lavfi", "-i", "color=blue:s=160x90:r=24:d=16",
        "-f", "lavfi", "-i", "sine=f=440:d=16", "-c:v", "libx264", "-c:a", "aac", str(raw / "input.mp4"),
    ], check=True)
    draft = Draft(id="d1", title="Remix", scenes=[Scene(id="s", start=0, end=15.1)])
    saved = store.save_draft("p1", draft, create=True)
    clean = root / "output" / "studio" / "clean"
    url = "/studio/p1/drafts/d1/clean-video"
    app = FastAPI()
    app.include_router(studio.router, prefix="/studio")
    app.dependency_overrides[get_db] = lambda: None
    monkeypatch.setattr(studio, "project_or_404", lambda *_: object())
    with TestClient(app) as client:
        if cached:
            previous = client.get(url)
            assert previous.status_code == 200
            previous_path, = clean.glob("*.mp4")
        limited = store.save_draft("p1", Draft.model_validate({**saved, "remix_limit_seconds": 15}))
        response = client.get(url)
        assert response.status_code == 422 and "15 秒" in response.json()["detail"]
        if cached:
            assert previous_path.read_bytes() == previous.content
        else:
            assert not list(clean.glob("*.mp4"))

        # A relaxed cap can use the same cut without changing the source.
        store.save_draft("p1", Draft.model_validate({**limited, "remix_limit_seconds": 30}))
        allowed = client.get(url)
        assert allowed.status_code == 200 and allowed.headers["content-type"] == "video/mp4"
        if cached:
            assert allowed.content == previous.content
