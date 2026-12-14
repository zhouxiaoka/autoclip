from backend.services.studio.templates import cloner


def test_narrow_editorial_label_does_not_discard_title(tmp_path):
    raw = {
        "layers": [
            {"role": "title", "y": 0.22, "width": 0.4},
            {"role": "kicker", "y": 0.13, "width": 0.09},
        ]
    }
    bp = cloner.infer_blueprint(frames=[], vision_caller=lambda _: raw)
    assert len(bp.layers) == 2
    assert bp.layers[1].width == 0.09
    out = cloner.synthesize_template_dir("short_label", bp, tmp_path / "short_label")
    from backend.services.studio.templates.cloner_parts.style_document import (
        StyleDocument,
    )

    doc = StyleDocument.model_validate_json((out / "style-source.json").read_text())
    assert doc.settings.layers == bp.layers


def test_solid_backdrop_never_hides_caption(tmp_path):
    import subprocess

    bp = cloner.StyleBlueprint(caption_paint="white_box", text_color="#FFFFFF")
    dest = cloner.synthesize_template_dir("white", bp, tmp_path / "white")
    js = """
    const fs=require('fs'), vm=require('vm');
    const ctx={document:{getElementById:()=>({}),createElement:()=>({getContext:()=>({measureText:s=>({width:20*s.length})})})}};
    ctx.window=ctx;
    for(const f of ['ac-template-sdk.js','template.js'])vm.runInNewContext(fs.readFileSync(f,'utf8'),ctx);
    ctx.setData({audience_language:'en',moments:[{t0:0,t1:2,zh:[{s:'Visible'}]}]});
    console.log(ctx.renderFrame(.6));
    """
    svg = subprocess.check_output(["node", "-e", js], cwd=dest, text=True)
    assert 'fill="#14151A"' in svg


def test_model_outlier_does_not_erase_sibling_layer():
    raw = {
        "layers": [
            {"role": "title", "size": 216, "y": 0.34},
            {"role": "kicker", "size": 36, "y": 0.43},
        ]
    }
    bp = cloner._safe_validate_blueprint(raw)
    assert [(layer.role, layer.size) for layer in bp.layers] == [
        ("title", 180),
        ("kicker", 36),
    ]
    assert raw["layers"][0]["size"] == 216
    raw["layers"][0]["color"] = "invalid"
    assert [layer.role for layer in cloner._safe_validate_blueprint(raw).layers] == [
        "kicker"
    ]
