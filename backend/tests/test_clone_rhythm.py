from backend.services.studio.templates import cloner


def test_rhythm_inference_and_title(tmp_path):
    raw = {
        "font_style": "serif",
        "caption_weight": 700,
        "layers": [{"role": "title", "family": "sans", "weight": 900, "y": 0.15}],
        "rhythm": {
            "word_pop_ms": 200,
            "emoji_delay_ms": 100,
            "emoji_pop_ms": 150,
            "tilt_delta_deg": -4,
            "transitions": 3,
        },
        "letter_samples": [
            {"frame": i, "line": line, "box": [0, 500, 900, 600]}
            for i, line in enumerate(["我们", "学习"], 1)
        ],
    }
    from PIL import Image

    frames = []
    for i in range(2):
        frames.append(tmp_path / f"{i}.png")
        Image.new("RGB", (160, 240)).save(frames[-1])
    bp = cloner.infer_blueprint(frames=frames, vision_caller=lambda _: raw)
    spec = bp.resolved_caption_spec()
    assert spec.font.family == "notoserifsc700"
    assert bp.layers[0].weight == 900
    assert spec.motion.word_pop_ms == 0  # no temporal sample


def test_temporal_observations_render_and_survive_edits(tmp_path, monkeypatch):
    import io
    import json
    import subprocess

    from PIL import Image, ImageDraw

    from backend.services.studio.templates.cloner_parts import reference_motion
    from backend.services.studio.templates.cloner_parts.style_document import (
        StyleDocument,
    )

    frames, samples = [], []
    for i, color in enumerate(["yellow", "lime", "lime", "yellow", "yellow", "yellow"]):
        frame = Image.new("RGB", (160, 240))
        for x in range(40, 120, 6):
            ImageDraw.Draw(frame).rectangle((x, 138, x + 2, 149), fill=color)
        frames.append(tmp_path / f"{i}.jpg")
        frame.save(frames[-1], quality=98, subsampling=0)
        samples.append(
            {"frame": i + 1, "line": f"Line {i}", "box": [240, 560, 760, 640]}
        )
    sheet = Image.new("RGB", (1200, 960))
    pen = ImageDraw.Draw(sheet)
    for i in range(4):
        for j in range(2):
            pen.rectangle(
                (i * 240 + 80, 130 + j * 15, i * 240 + 160, 137 + j * 15),
                fill=("yellow", "lime")[j] if j == i // 2 else "white",
            )
    buf = io.BytesIO()
    sheet.save(buf, format="JPEG", quality=98, subsampling=0)
    monkeypatch.setattr(reference_motion, "timing_sheet", lambda _: buf.getvalue())
    monkeypatch.setattr(reference_motion, "analyze", lambda *_: [])

    def vision(content):
        assert len(content) == 7 and "timing strip" in content[0]["text"]
        return {
            "caption_rows": 2,
            "caption_paint": "highlight",
            "emoji_position": "below",
            "caption_y": 0.6,
            "accent_color": "#FFFF00",
            "letter_samples": samples[:5],
            "layers": [
                {"role": "title", "y": 0.15, "weight": 900},
                {"role": "kicker", "y": 0.05},
            ],
            "rhythm": {
                "transitions": 3,
                "word_pop_ms": 200,
                "emoji_delay_ms": 150,
                "emoji_pop_ms": 200,
                "tilt_delta_deg": -4,
            },
        }

    bp = cloner.infer_blueprint(
        frames=frames, reference_video=tmp_path / "sample.mp4", vision_caller=vision
    )
    doc = StyleDocument.from_blueprint(bp)
    assert doc.caption.fill.follow_row
    assert len(doc.caption.fill.accent_cycle) == 2
    assert not doc.apply({"accent_color": "#AA0022"}).caption.fill.accent_cycle
    assert doc.apply({"caption_px": 80}).caption.motion.word_pop_ms == 200
    dest = cloner.synthesize_template_dir("probe", bp, tmp_path / "probe")
    script = """
    const fs=require('fs'),vm=require('vm');
    const ctx={document:{getElementById:()=>({}),createElement:()=>({getContext:()=>({measureText:s=>({width:20*s.length})})})}};
    ctx.window=ctx;
    for(const f of ['ac-template-sdk.js','template.js'])vm.runInNewContext(fs.readFileSync(f,'utf8'),ctx);
    ctx.setData({title_lines:['第一行','第二行'],kicker:'访谈',audience_language:'en',
      moments:[{t0:0,t1:1,emoji:'🍎',binding:{chunks:['one','two','three'],starts:[0,.3,.6],focus:1,focus_end:2}}]});
    console.log(JSON.stringify([0,.1,.23,.7].map(t=>ctx.renderFrame(t))));
    """
    start, pulse, mid, end = json.loads(
        subprocess.check_output(["node", "-e", script], cwd=dest)
    )
    assert "rotate(-4)" in start and "rotate(-4)" not in mid
    assert "1.140)" in pulse and "🍎" not in pulse and "🍎" in mid
    assert mid.count('data-slot="title"') == 2 and "访谈" in mid
    assert doc.caption.fill.accent_cycle[0] in start
    assert doc.caption.fill.accent_cycle[1] in end
    from backend.services.studio.templates.cloner_parts.rhythm import accent_cycle

    assert not accent_cycle(frames, samples[:3], "#FFFF00")
    assert not accent_cycle(
        frames, [samples[0], samples[1], samples[1], samples[3]], "#FFFF00"
    )
