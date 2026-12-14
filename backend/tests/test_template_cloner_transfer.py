"""Evidence, content binding, and final generated SVG behavior."""

import subprocess
from pathlib import Path

import pytest
from PIL import Image, ImageDraw, ImageFont

from backend.services.studio.overlay_fill_parts.builder import _AUTO_EMOJI_RULES
from backend.services.studio.templates import cloner
from backend.services.studio.templates.cloner_parts.binding import bind
from backend.services.studio.templates.cloner_parts.calibration import tune_size
from backend.services.studio.templates.cloner_parts.caption_spec import (
    CaptionMotionSpec,
)
from backend.services.studio.templates.cloner_parts.reference_motion import (
    _track,
    consensus,
)
from backend.services.studio.templates.cloner_parts.style_document import StyleDocument

FONT = Path(__file__).resolve().parents[1] / "assets/fonts/Poppins-Bold.ttf"


def stamp(word, size):
    font = ImageFont.truetype(str(FONT), size)
    img = Image.new("L", (480, 128))
    ImageDraw.Draw(img).text((240, 64), word, font=font, fill=255, anchor="mm")
    return img


def test_same_text_residual_and_calibration():
    font = ImageFont.truetype(str(FONT), 96)
    lines = []
    for word in ("STYLE", "WORDS", "IDEAS"):
        img = stamp(word, 32)
        img = img.crop(img.getbbox())
        lines.append((word, img, 1))
    selected, before, after = tune_size(lines, font, 36)
    assert abs(selected - 32) <= 1
    assert after < before
    assert tune_size(lines, font, selected)[0] == selected


def test_motion_rejects_singletons_and_static_samples():
    masks = [stamp("STYLE", s) for s in (38, 40, 41, 42, 42, 42)]
    box = (150, 38, 330, 86)
    track = _track([Image.new("L", (480, 128)), *masks], box)
    assert len(track) >= 4
    assert not consensus([track])
    assert not _track([masks[0]] * 8, box)
    curve = consensus([track, track])
    assert curve[0].scale == pytest.approx(38 / 42, abs=0.04)
    assert curve[-1].scale == 1
    with pytest.raises(ValueError):
        CaptionMotionSpec(curve=[curve[0], curve[0]])


def test_timing_and_explicit_focus_win_over_numeric_fallback():
    m = {"t0": 0, "t1": 2, "zh": [{"s": "risk costs $900", "hl": "risk"}]}
    rows = [
        {"text": word, "start": i / 2, "end": i / 2 + 0.45}
        for i, word in enumerate(["risk", "costs", "$900"])
    ]
    bind(m, rows, _AUTO_EMOJI_RULES)
    assert m["binding"]["focus"] == 0
    assert m["binding"]["starts"] == [0, 0.5, 1]
    m["zh"][0]["hl"] = ""
    bind(m, rows[:1], _AUTO_EMOJI_RULES)
    assert m["binding"]["focus"] == 2 and "starts" not in m["binding"]
    m["zh"] = [{"s": "这次收入增长", "hl": "收入"}]
    bind(m, None, _AUTO_EMOJI_RULES)
    assert m["binding"]["chunks"][m["binding"]["focus"]] == "收入"


def test_layer_and_curve_round_trip_and_real_js(tmp_path):
    bp = cloner.StyleBlueprint(
        caption_align="left",
        header_style="serif_title",
        layers=[
            {"role": "title", "y": 0.15, "align": "left"},
            {"role": "kicker", "y": 0.15, "size": 32},
        ],
    )
    doc = StyleDocument.from_blueprint(bp).apply(
        {
            "caption_spec": {
                "motion": {
                    "curve": [
                        {"ms": 0, "scale": 0.8, "rotation": -4},
                        {"ms": 200, "scale": 1, "rotation": 0},
                    ]
                }
            }
        }
    )
    dest = cloner.synthesize_template_dir(
        "layers", doc.blueprint(), tmp_path / "layers"
    )
    assert (
        StyleDocument.model_validate_json((dest / "style-source.json").read_bytes())
        == doc
    )
    changed = doc.apply({"caption_spec": {"motion": {"entry": "fade"}}})
    assert not changed.caption.motion.curve
    assert doc.caption.motion.curve
    script = """
    const fs=require('fs'),vm=require('vm'),assert=require('assert');
    const ctx={document:{getElementById:()=>({}),createElement:()=>({getContext:()=>({measureText:s=>({width:30*s.length})})})}};
    ctx.window=ctx;
    for(const f of ['ac-template-sdk.js','template.js'])vm.runInNewContext(fs.readFileSync(f,'utf8'),ctx);
    for(const aspect of ['portrait','landscape']){
      ctx.setData({aspect,title_lines:['<Title>'],kicker:'Notes',moments:[{t0:0,t1:1,zh:[{s:'Test'}]}]});
      const svg=ctx.renderFrame(.1);
      assert(svg.includes('rotate(-2) scale(0.900)'));
      assert(svg.includes('&lt;Title&gt;'));
      assert(!svg.includes('translate(540,'));
      const slots=[...svg.matchAll(/data-slot="(.*?)" x=".*?" y="(.*?)"/g)];
      assert.equal(slots.length,2);
      const titleX = Number(svg.match(/data-slot="title" x="(.*?)"/)[1]);
      assert.equal(titleX, aspect==='landscape' ? 1920*0.20 : 1080*0.06);
      assert(Math.abs(+slots[0][2]-slots[1][2])>=70);
    }
    """
    subprocess.run(["node", "-e", script], cwd=dest, check=True)


def test_real_decoded_motion_window(tmp_path):
    from backend.services.studio.templates.cloner_parts.reference_motion import analyze

    video = tmp_path / "reference.mp4"
    frames = []
    for k in range(175):
        offset = k % 25
        size = {19: 38, 20: 39, 21: 41}.get(offset, 42)
        frame = (
            stamp("STYLE", size)
            if offset >= 19 or offset < 6
            else Image.new("L", (480, 128))
        )
        canvas = Image.new("L", (480, 270))
        canvas.paste(frame, (0, 71))
        frames.append(canvas.tobytes())
    subprocess.run(
        [
            cloner._ffmpeg_bin(),
            "-v",
            "error",
            "-f",
            "rawvideo",
            "-s",
            "480x270",
            "-r",
            "25",
            "-pix_fmt",
            "gray",
            "-i",
            "-",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            str(video),
        ],
        input=b"".join(frames),
        check=True,
    )
    paths = cloner.extract_reference_frames(video, tmp_path / "frames")
    curve = analyze(
        video,
        paths,
        [{"frame": i, "box": [330, 424, 670, 573]} for i in (1, 2)],
        cloner.StyleBlueprint(),
    )
    assert curve and abs(curve[0].scale - 38 / 42) < 0.05


def test_v1_migration_and_unknown_version():
    raw = StyleDocument.from_blueprint(cloner.StyleBlueprint()).model_dump()
    raw["schema_version"] = 1
    del raw["settings"]["layers"], raw["settings"]["emoji_policy"]
    del raw["caption"]["motion"]["curve"], raw["caption"]["geometry"]["align"]
    upgraded = StyleDocument.model_validate(raw)
    assert upgraded.schema_version == 2 and not upgraded.settings.layers
    assert upgraded.caption.geometry.align == "center"
    with pytest.raises(ValueError):
        StyleDocument.model_validate({**raw, "schema_version": 3})


def test_clone_auto_emoji_and_timing_on_actual_fill(tmp_path):
    from backend.services.studio import overlay_fill
    from backend.services.studio.models import Packaging, PackagingCue
    from backend.services.studio.templates import registry

    for policy in ("auto", "explicit"):
        bp = cloner.StyleBlueprint(emoji_position="below", emoji_policy=policy)
        name = "slot_" + policy
        cloner.synthesize_template_dir(name, bp, tmp_path / name)
        pkg = Packaging(
            version=2,
            template="editorial",
            audience_language="en",
            source_language="en",
            cues=[
                PackagingCue(text="warning", start=0, end=0.7, emoji="🎯"),
                PackagingCue(text="risk", start=0.7, end=1.55),
                PackagingCue(text="revenue", start=1.6, end=2.9),
            ],
        )
        with registry.override_user_templates_root(tmp_path):
            moments = overlay_fill.build_fill(pkg, 3, template=name)["moments"]
        assert [m.get("emoji") for m in moments] == [
            "🎯",
            None,
            "💰" if policy == "auto" else None,
        ]
        assert all("binding" in m for m in moments)
