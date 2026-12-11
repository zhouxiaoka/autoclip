"""Wave 4 PR #5 regressions for GitHub #1039 (editorial_serif preview/edit/download parity & cover title)."""
from __future__ import annotations

import io
from pathlib import Path
from PIL import Image

from backend.services import cover, cover_brief as cb
from backend.services.studio import render
from backend.services.studio.models import Draft, Packaging


def _jpeg_bytes(size=(1080, 1920), color=(42, 64, 96)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, format="JPEG", quality=90)
    return buf.getvalue()


def test_cover_plan_allows_cross_language_and_no_transcript_titles_on_verified_frame():
    frame = _jpeg_bytes()
    zh_rows = [{"start": 0.0, "end": 12.0, "text": "这是一段中文原声采访，讲述产品设计的核心原则。"}]

    # Cross-language automatic cover (youtube_shorts English title on Chinese transcript)
    cross = cb.plan(
        frame,
        title="The Core Principle of Product Design",
        strategy="youtube_shorts",
        size=(1080, 1920),
        origin={"asset_id": "raw/input"},
        rows=zh_rows,
        locked=False,
    )
    assert cross.status == "ready"
    cfg = cover.CoverConfig(enabled=False)
    data, audit = cb.make(cross, frame, cfg, can_send=False, generate=lambda *_: b"", check=None, allow_model=False)
    assert data and audit["result"] == "local_design"

    # Visual-first / no-transcript video still burns cover title
    no_srt = cb.plan(
        frame,
        title="为什么绝大多数产品都在这里失败",
        strategy="youtube_shorts",
        size=(1080, 1920),
        origin={"asset_id": "raw/input"},
        rows=[],
        locked=False,
    )
    assert no_srt.status == "ready"

    # Unverified origin MUST still be blocked with needs_source_validation
    unverified = cb.plan(
        frame,
        title="Unverified Claim",
        strategy="youtube_shorts",
        size=(1080, 1920),
        origin={"kind": "unverified"},
        rows=[],
        locked=False,
    )
    assert unverified.status == "needs_source_validation"


def test_recover_empty_packaging_populates_source_cues_when_non_fallback_captions_enabled(monkeypatch):
    pack = Packaging.model_validate({
        "template": "interview_zh",
        "audience_language": "zh",
        "source_language": "zh",
        "cues": [],
        "fallback": False,
        "burned_captions": False,
        "captions_enabled": True,
    })
    draft = Draft(
        id="d1039",
        title="Test",
        subtitles=True,
        html_template="editorial",
        scenes=[{"id": "s1", "start": 0.0, "end": 5.0}],
        packaging=pack,
    )
    monkeypatch.setattr(render, "_load_srt_entries", lambda _: [
        {"start_time": "00:00:00,500", "end_time": "00:00:04,500", "text": "这里是原视频字幕内容。"}
    ])
    warnings: list[str] = []
    recovered = render.recover_empty_packaging("proj", draft, warnings)
    assert [c.text for c in recovered.packaging.cues] == ["这里是原视频字幕内容。"]
    assert warnings == []


def test_editorial_serif_template_renders_title_and_handles_cjk_wrapping():
    js_path = Path(__file__).resolve().parents[2] / "templates-catalog" / "editorial_serif" / "template.js"
    src = js_path.read_text(encoding="utf-8")
    assert "K.momentStart(moment)" in src
    assert "titleText && t < 3.2" in src
    assert "hasCjk" in src
