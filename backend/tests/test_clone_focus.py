from backend.services.studio.overlay_fill_parts.builder import (
    _AUTO_EMOJI_RULES,
    _attach_auto_emoji,
)
from backend.services.studio.templates.cloner_parts.binding import bind


def test_full_mark_beats_earlier_word_and_keeps_timing():
    text = "time to save more time"
    moment = {"t0": 0, "t1": 5, "zh": [{"s": text, "hl": "more time"}]}
    bind(
        moment,
        [{"start": i, "end": i + 1, "text": w} for i, w in enumerate(text.split())],
        _AUTO_EMOJI_RULES,
    )
    b = moment["binding"]
    assert b["focus"] == 3 and b["focus_end"] == 5
    assert b["starts"] == [0, 1, 2, 3, 4]


def test_long_mark_preserves_all_chinese_chunks():
    m = {"zh": [{"s": "了解未来增长策略", "hl": "未来增长策略"}]}
    bind(m, [], _AUTO_EMOJI_RULES)
    b = m["binding"]
    assert "".join(b["chunks"][b["focus"] : b["focus_end"]]) == "未来增长策略"


def test_clone_emoji_tracks_focus_with_cooldown():
    ms = [{"t0": t, "zh": [{"s": "money and risk", "hl": "risk"}]} for t in (0, 1, 2)]
    for m in ms:
        bind(m, [], _AUTO_EMOJI_RULES)
    _attach_auto_emoji(ms, {"auto_emoji": True})
    assert [m.get("emoji") for m in ms] == ["⚠️", None, "⚠️"]


def test_draft_to_svg_phrase_and_emoji(tmp_path):
    import json
    import subprocess

    from backend.services.studio import overlay_fill
    from backend.services.studio.models import Packaging, PackagingCue
    from backend.services.studio.templates import cloner, registry

    bp = cloner.StyleBlueprint(
        emoji_position="below",
        caption_paint="highlight",
        accent_color="#13D0B3",
        text_color="#FFFFFF",
        emphasis_scale=1.1,
    )
    dest = cloner.synthesize_template_dir("span_probe", bp, tmp_path / "span_probe")
    pkg = Packaging(
        version=2,
        template="editorial",
        audience_language="en",
        source_language="en",
        cues=[
            PackagingCue(
                text="Money or real risk", emphasis="real risk", start=0, end=2
            )
        ],
    )
    with registry.override_user_templates_root(tmp_path):
        fill = overlay_fill.build_fill(pkg, 2, template="span_probe")
    moment = fill["moments"][0]
    assert moment["emoji"] == "⚠️"
    assert moment["binding"]["focus"] == 2
    assert moment["binding"]["focus_end"] == 4
    script = """
    const fs=require('fs'),vm=require('vm');
    const ctx={document:{getElementById:()=>({}),createElement:()=>({getContext:()=>({measureText:s=>({width:20*s.length})})})}};
    ctx.window=ctx;
    for(const f of ['ac-template-sdk.js','template.js'])vm.runInNewContext(fs.readFileSync(f,'utf8'),ctx);
    ctx.setData(JSON.parse(fs.readFileSync(0,'utf8')));
    console.log(ctx.renderFrame(.8));
    """
    svg = subprocess.check_output(
        ["node", "-e", script], cwd=dest, input=json.dumps(fill), text=True
    )
    import xml.etree.ElementTree as ET

    words = {
        n.text.lower(): n.get("fill")
        for n in ET.fromstring(svg).iter()
        if n.tag.endswith("text") and n.text
    }
    assert words["real"] == words["risk"] == "#13D0B3"
    assert words["money"] == "#FFFFFF"
    assert "⚠️" in svg


def test_alternating_accent_recovery_requires_distinct_evidence(tmp_path):
    from PIL import Image, ImageDraw, ImageFont

    from backend.services.studio.templates.cloner import StyleBlueprint
    from backend.services.studio.templates.cloner_parts.font_fit import (
        ROOT,
        match_letters,
    )

    font = ImageFont.truetype(str(ROOT / "Montserrat.ttf"), 26)
    font.set_variation_by_axes([900])
    samples, frames = [], []
    for i, text in enumerate(["BUILD", "DESIGN", "GROW", "CHANGE"]):
        im = Image.new("RGB", (360, 640), "#26324A")
        pen = ImageDraw.Draw(im)
        pen.text(
            (180, 320),
            text,
            font=font,
            anchor="mm",
            fill="#30FF36",
            stroke_fill="black",
            stroke_width=2,
        )
        box = pen.textbbox((180, 320), text, font=font, anchor="mm")
        samples.append(
            {
                "frame": i + 1,
                "line": text,
                "box": [round(n * 1000 / d) for n, d in zip(box, (360, 640, 360, 640))],
            }
        )
        frames.append(tmp_path / f"{i}.jpg")
        im.save(frames[-1], quality=94)
    bp = StyleBlueprint(
        text_color="#FFFFFF",
        accent_color="#FFFF00",
        caption_paint="highlight",
        stroke_px=6,
    )
    assert not match_letters(bp, frames, samples[:2]).matched_face
    recovered = match_letters(bp, frames, samples)
    assert recovered.matched_face.startswith("montserrat")
    assert abs(recovered.caption_px - 78) < 5
