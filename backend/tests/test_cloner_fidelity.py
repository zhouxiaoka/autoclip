"""Source-independent probes for the live caption fitter."""

from PIL import Image, ImageDraw, ImageFont

from backend.services.studio.templates.cloner import StyleBlueprint
from backend.services.studio.templates.cloner_parts.font_fit import ROOT, match_letters


def test_pastel_on_warm_background_retains_condensed_bold_face(tmp_path):
    font = ImageFont.truetype(str(ROOT / "Anton-Regular.ttf"), 38)
    frames, samples = [], []
    for i, word in enumerate(("HELLO", "EVERYONE", "VALUE", "SPRINT")):
        frame = Image.new("RGB", (360, 640), "#b19887")
        draw = ImageDraw.Draw(frame)
        draw.text((180, 320), word, anchor="mm", font=font, fill="#94E6A1")
        box = draw.textbbox((180, 320), word, anchor="mm", font=font)
        path = tmp_path / f"{i}.jpg"
        frame.save(path, quality=92)
        frames.append(path)
        samples.append(
            {
                "frame": i + 1,
                "line": word,
                "box": [round(n * 1000 / d) for n, d in zip(box, (360, 640, 360, 640))],
            }
        )
    bp = StyleBlueprint(
        name_zh="样例", name_en="Sample", text_color="#94E6A1", caption_paint="plain"
    )
    result = match_letters(bp, frames, samples)
    assert result.matched_face == "anton"
    assert abs(result.caption_px - 114) <= 4


def test_joint_search_requires_multiple_distinct_lines_and_raw_edges():
    from backend.services.studio.templates.cloner_parts.calibration import (
        tune_candidates,
    )
    from backend.services.studio.templates.cloner_parts.edge_feedback import confirms

    first = ImageFont.truetype(str(ROOT / "Poppins-Bold.ttf"), 96)
    target = ImageFont.truetype(str(ROOT / "Anton-Regular.ttf"), 96)
    fonts = [("first", first, 72), ("target", target, 72)]
    lines, patches = [], []
    for word in ("CLEAN", "SHAPE", "TONE"):
        patch = Image.new("L", (220, 96))
        ImageDraw.Draw(patch).text(
            (110, 48), word, font=target.font_variant(size=24), anchor="mm", fill=255
        )
        patches.append((word, patch, 3))
        lines.append((word, patch.crop(patch.getbbox()), 3))
    assert tune_candidates(lines, fonts)[0] == "target"
    assert tune_candidates(lines[:1] * 4, fonts)[0] == "first"
    assert confirms(patches, (first, 72), (target, 72))
    assert not confirms(patches, (target, 72), (first, 72))
    assert not confirms(patches[:2], (first, 72), (target, 72))


def test_replay_pairing_rejects_changes_and_keeps_unmeasured(tmp_path):
    import json

    import pytest

    from scripts.compare_style_clone import compare

    a, b = tmp_path / "before", tmp_path / "after"
    row = {"input_sha256": "abc", "split": "dev", "lines": [], "edge_median": None}
    for root in (a, b):
        (root / "example").mkdir(parents=True)
        (root / "example" / "metrics.json").write_text(json.dumps(row))
    assert compare(a, b)["groups"]["dev"]["scored"] == 0
    for change in (
        {"input_sha256": "def"},
        {"lines": [{"frame": 1, "score": 0.3}]},
        {"split": "control"},
    ):
        (b / "example" / "metrics.json").write_text(json.dumps(row | change))
        with pytest.raises(ValueError):
            compare(a, b)
