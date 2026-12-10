from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from backend.services import labs_settings
from backend.services.studio.automotion import studio_bridge
from backend.services.studio.automotion.v11 import (
    GLOBAL_STYLE_KIT_REGISTRY,
    AutoMotionV11Engine,
    HtmlOverlayScene,
    SubtitleCue,
    parse_bilingual_srt_cues,
    plan_v11_beats_from_cues,
    render_overlay_html,
    select_style_kit,
)

_REPO_ROOT = Path(__file__).resolve().parents[2]


def test_studio_bridge_defaults_to_v11_and_honors_legacy_monkeypatches(monkeypatch):
    assert studio_bridge._get_automotion_engine_cls() is AutoMotionV11Engine

    class DummyV10:
        pass

    class DummyV8:
        pass

    monkeypatch.setattr(studio_bridge, "AutoMotionV10Engine", DummyV10)
    assert studio_bridge._get_automotion_engine_cls() is DummyV10

    monkeypatch.setattr(studio_bridge, "AutoMotionV8Engine", DummyV8)
    assert studio_bridge._get_automotion_engine_cls() is DummyV8


def test_parse_bilingual_srt_cues_parses_single_and_bilingual_entries(tmp_path: Path):
    srt = tmp_path / "bilingual.srt"
    srt.write_text(
        "1\n"
        "00:00:00,200 --> 00:00:03,400\n"
        "AI inference costs dropped 10x in twelve months.\n"
        "AI 推理成本在十二个月内下降了 10 倍。\n\n"
        "2\n"
        "00:00:03,500 --> 00:00:08,200\n"
        "Enterprise software margins still hit 75%.\n"
        "企业软件利润率依然高达 75%。\n",
        encoding="utf-8",
    )
    cues = parse_bilingual_srt_cues(srt)
    assert len(cues) == 2
    assert cues[0].start == 0.2
    assert cues[0].end == 3.4
    assert "10x" in cues[0].text
    assert "10 倍" in cues[0].secondary_text
    assert "75%" in cues[1].text


def test_plan_v11_beats_emits_grounded_metric_beats_without_hook_placeholder():
    cues = [
        SubtitleCue(
            start=0.2,
            end=3.2,
            text="Why did AI inference costs collapse?",
            secondary_text="为什么 AI 推理成本暴跌？",
        ),
        SubtitleCue(
            start=4.0,
            end=9.5,
            text="In 2024 the token cost dropped 10x while throughput rose 4x.",
            secondary_text="2024 年成本降了 10 倍，吞吐涨了 4 倍。",
        ),
        SubtitleCue(
            start=16.0,
            end=22.0,
            text="Cloud capex crossed $300B across hyperscalers.",
            secondary_text="超大规模云厂商资本开支突破 3000 亿美元。",
        ),
    ]
    beats = plan_v11_beats_from_cues(
        cues,
        duration_sec=45.0,
        title="AI 推理成本暴跌 10 倍的底层真相",
    )
    assert len(beats) >= 2
    assert all(b.kind != "hook_opener" for b in beats)
    assert all("黄金前 3 秒" not in b.kicker for b in beats)
    assert beats[0].kind == "kpi_counter"
    assert (beats[0].end - beats[0].start) >= 3.0

    kit = select_style_kit(title="AI 推理成本暴跌 10 倍")
    assert kit.kit_id in GLOBAL_STYLE_KIT_REGISTRY.list_ids()
    scene = HtmlOverlayScene(
        chapter_label="AI 推理成本暴跌 10 倍",
        duration_sec=45.0,
        beats=beats,
        subtitles=tuple(cues),
        aspect="9:16",
        width=720,
        height=1280,
    )
    html = render_overlay_html(scene, kit, gsap_src="gsap.min.js")
    assert "黄金前 3 秒" not in html
    assert "原声口播数据同步驱动" not in html
    assert "LIVE TELEMETRY" not in html
    assert "AI 推理成本暴跌" in html


def test_v11_engine_fails_safe_without_playwright_and_preserves_clean_mp4(tmp_path: Path, monkeypatch):
    video = tmp_path / "clip.mp4"
    video.write_bytes(b"CLEAN-V11-MP4-BYTES")
    data_dir = tmp_path / "data"
    monkeypatch.setenv("AUTOCLIP_DATA_DIR", str(data_dir))
    labs_settings.save_settings(labs_settings.LabsSettings(automotion_enabled=True))

    import backend.services.studio.automotion.v11.engine as v11_engine_mod

    monkeypatch.setattr(v11_engine_mod, "_probe_video_meta", lambda _p: (1080, 1920, 45.0, 30.0))
    monkeypatch.setattr(v11_engine_mod, "render_html_to_alpha_mov", lambda *a, **kw: None)

    out_path, meta = studio_bridge.apply_automotion_post_packaging(
        video,
        None,
        title="Fallback Safety Test",
    )
    assert out_path == video
    assert meta == {"automotion_enabled": True, "automotion_fallback": True}
    assert video.read_bytes() == b"CLEAN-V11-MP4-BYTES"


def test_v11_engine_portable_python_zero_top_level_native_deps(tmp_path: Path):
    video = tmp_path / "portable_v11.mp4"
    video.write_bytes(b"PORTABLE-V11-BYTES")
    data_dir = tmp_path / "data"

    script = f"""
import sys
from pathlib import Path

BLOCKED = ("numpy", "PIL", "cv2", "playwright")

class BlockFinder:
    def find_spec(self, fullname, path, target=None):
        root = fullname.split(".")[0]
        if root in BLOCKED:
            raise ModuleNotFoundError(f"Blocked optional dep: {{fullname}}")
        return None

sys.meta_path.insert(0, BlockFinder())

import backend.services.studio.automotion.v11 as v11
from backend.services import labs_settings
from backend.services.studio.automotion import studio_bridge

assert studio_bridge._get_automotion_engine_cls() is v11.AutoMotionV11Engine
assert len(v11.GLOBAL_STYLE_KIT_REGISTRY.list_ids()) == 20
labs_settings.save_settings(labs_settings.LabsSettings(automotion_enabled=True))
target = Path({str(video)!r})
out_path, meta = studio_bridge.apply_automotion_post_packaging(target, None, title="Portable v11")
assert out_path == target
assert meta == {{"automotion_enabled": True, "automotion_fallback": True}}
assert target.read_bytes() == b"PORTABLE-V11-BYTES"
print("OK")
"""
    env = {
        **os.environ,
        "PYTHONPATH": str(_REPO_ROOT),
        "AUTOCLIP_DATA_DIR": str(data_dir),
    }
    env.pop("AUTOCLIP_AUTOMOTION", None)
    proc = subprocess.run(
        [sys.executable, "-c", script],
        capture_output=True,
        text=True,
        env=env,
        timeout=30,
        check=False,
    )
    assert proc.returncode == 0, f"Portable v11 check failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
    assert proc.stdout.strip().endswith("OK")


def test_bundled_gsap_sdk_exists_and_nonempty():
    gsap = _REPO_ROOT / "backend" / "assets" / "automotion_sdk" / "gsap.min.js"
    assert gsap.is_file()
    assert gsap.stat().st_size > 20_000


def test_kpi_counter_preserves_empty_and_unit_suffixes():
    from backend.services.studio.automotion.v11.engine import _kpi_value_and_suffix

    assert _kpi_value_and_suffix("50 billion", 50_000_000_000) == (50.0, "B")
    assert _kpi_value_and_suffix("1200亿", 1200) == (1200.0, "亿")
    assert _kpi_value_and_suffix("2031", 2031) == (2031.0, "")
    assert _kpi_value_and_suffix("83%", 83) == (83.0, "%")

    kit = select_style_kit(kit_id="blueprint-engineering-cyan")
    cues = [
        SubtitleCue(start=0.5, end=3.5, text="By 2031 each gigawatt is 50 billion dollars."),
        SubtitleCue(start=6.0, end=10.0, text="Revenue reaches 40 billion dollars."),
    ]
    beats = plan_v11_beats_from_cues(cues, duration_sec=40.0, title="AI Infra")
    kpi = next(b for b in beats if b.kind == "kpi_counter")
    assert kpi.payload["suffix"] != "%"
    scene = HtmlOverlayScene(
        chapter_label="AI Infra",
        duration_sec=40.0,
        beats=(kpi,),
        subtitles=tuple(cues),
        aspect="16:9",
        width=1280,
        height=720,
    )
    html = render_overlay_html(scene, kit, gsap_src="gsap.min.js")
    assert 'numEl.dataset.counterSuffix ?? ""' in html

