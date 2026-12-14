import pytest

from backend.services.studio.framing_parts import evidence
from backend.services.studio.templates.cloner_parts.rhythm import type_events


def test_rows_outside_crop_and_single_flashes_are_ignored():
    point = {"crop_x": 0.5}
    outside = [0.03, 0.04, 0.1, 0.09]
    lower = [0.4, 0.72, 0.7, 0.79]
    evidence.protected_edges(point, [[outside], [outside, lower]], 0.3)
    assert "clear_y" not in point
    evidence.protected_edges(point, [[outside, lower], [lower]], 0.3)
    assert point["clear_y"] == [0, 0.72]


def test_object_and_subtitle_masks():
    cv = pytest.importorskip("cv2")
    import numpy as np

    gray = np.zeros((270, 480), dtype=np.uint8)
    cv.putText(gray, "REPORT", (180, 30), cv.FONT_HERSHEY_SIMPLEX, 0.6, 255, 1)
    cv.rectangle(gray, (210, 200), (270, 246), 255, -1)
    regions = evidence.text_regions(cv, gray)
    assert any(y < 0.17 for _, y, _, _ in regions)
    assert any(y > 0.67 for _, y, _, _ in regions)


def test_partial_and_censored_headings():
    assert type_events({"heading_window": [0, 59]}) == {}
    assert type_events({"heading_window": [3, 20]}) == {"heading_ms": (300, 2100)}
    assert type_events({"focus_frames": [2, 2, 6], "focus_font": "serif"}) == {}
    assert type_events({"focus_frames": [1, 4], "focus_font": "serif"}) == {
        "focus_font": "serif"
    }


def test_card_timing_uses_strip_not_ocr_word_times():
    import io

    from PIL import Image, ImageDraw

    from backend.services.studio.templates.cloner_parts.rhythm import card_run
    from backend.services.studio.templates.cloner_parts.style_document import TextLayer

    layer = TextLayer(role="title", y=0.5, size=64)
    image = Image.new("RGB", (2400, 1440), "#666666")
    draw = ImageDraw.Draw(image)
    for i in range(3, 22):
        x, y = 120 + i % 10 * 240, 120 + i // 10 * 240
        draw.rectangle((x - 48, y - 10, x + 48, y + 10), fill="#3513E8")
        draw.rectangle((x - 22, y - 3, x + 22, y + 3), fill="white")
    out = io.BytesIO()
    image.save(out, format="PNG")
    assert card_run(layer, "#3513E8", out.getvalue(), 9 / 16) == (
        "#3513E8",
        (300, 2200),
    )
    assert card_run(layer, "#3513E8", out.getvalue(), 16 / 9) is None


def test_focus_family_and_transient_title_render_independently(tmp_path):
    import subprocess

    from backend.services.studio.templates import cloner

    bp = cloner.StyleBlueprint(layers=[{"role": "title", "y": 0.2}, {"role": "kicker", "y": 0.2}])
    spec = bp.resolved_caption_spec()
    spec = spec.model_copy(
        update={
            "motion": spec.motion.model_copy(
                update={"heading_ms": (200, 900), "kicker_ms": (0, 700), "focus_font": "serif",
                        "focus_weight": 500, "focus_italic": True, "focus_pop_ms": 200}
            )
        }
    )
    bp = bp.model_copy(update={"caption_spec": spec})
    dest = cloner.synthesize_template_dir("focus_demo", bp, tmp_path / "focus_demo")
    js = """
    const fs=require('fs'), vm=require('vm'), assert=require('assert');
    const ctx={document:{getElementById:()=>({}),createElement:()=>({getContext:()=>({measureText:s=>({width:20*s.length})})})}};
    ctx.window=ctx;
    for(const f of ['ac-template-sdk.js','template.js'])vm.runInNewContext(fs.readFileSync(f,'utf8'),ctx);
    ctx.setData({audience_language:'en',title_lines:['Opening'],kicker:'Notes',moments:[{t0:0,t1:2,zh:[{s:'Clear voice'}],
       binding:{chunks:['Clear','voice'],starts:[0,1],spaces:true,focus:1,focus_end:2}}]});
    assert(!ctx.renderFrame(.1).includes('data-slot="title"'));
    assert(ctx.renderFrame(.4).includes('data-slot="title"'));
    const label=t=>ctx.renderFrame(t).match(/data-slot="kicker"[^>]* y="([^"]+)"/)[1];
    assert.equal(label(.1),label(.4));
    assert(!ctx.renderFrame(.7).includes('data-slot="kicker"'));
    assert(ctx.renderFrame(1.1).includes('1.140'));
    const end=ctx.renderFrame(1.3);
    assert(end.match(/Georgia,Songti SC,serif" font-style="italic"[^>]*font-weight="500"/));
    assert(!end.includes('data-slot="title"'));
    assert.equal(end.split('Georgia,Songti SC,serif').length,2);
    """
    subprocess.run(["node", "-e", js], cwd=dest, check=True)


def test_independent_kinetic_type():
    events = type_events(dict(heading_window=[0, 19], kicker_window=[8, 28],
                              focus_weight=800, focus_italic=True, focus_frames=[2, 4],
                              focus_pops=[dict(start=3, settled=5), dict(start=20, settled=22)]))
    assert events == dict(heading_ms=(0, 2000), kicker_ms=(800, 2900),
                          focus_weight=800, focus_italic=True, focus_pop_ms=200)
    assert not type_events(dict(kicker_window=[2, 59], focus_weight=900, focus_frames=[2, 2]))
    assert not type_events(dict(focus_weight=True, focus_italic="false", focus_frames=[1, 3],
                                focus_pops=[dict(start=1, settled=3)]))
