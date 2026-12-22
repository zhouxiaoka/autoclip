"""Offline tests for the installed spatial stage, independent of any media or model."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from backend.services.studio.automotion import orbital_atlas as atlas
from backend.services.studio.automotion.atlas_direction import Passage


def specimen(topic, view, side):
    beat = {
        "view": view,
        "cue": "sample",
        "frame": 30,
        "zoom": 1.12,
        "speed": 1,
        "pan": 0,
        "tilt": 0,
        "stage": (
            {"label": "pin", "recall": None, "x": 0.34, "y": 0.38}
            if side == "canvas"
            else None
        ),
    }
    passage = Passage(
        shot="shot",
        start=30,
        end=135,
        side=side,
        reason="host test",
        beats=[beat],
    )
    return atlas.AtlasInsert(topic, 30, 135, "sample", passage)


def test_spatial_revision_is_scoped_to_the_installed_canvas_subject():
    insert = specimen("flow", "section", "canvas")
    assert insert.ref == "autoclip_atlas_flow_v4"
    page = atlas.atlas_html(insert)
    assert page.index("window.AtlasSpatial =") < page.index(
        "window.createAtlasSubject ="
    )
    assert page.index("window.createAtlasSubject =") < page.index("window.seekTo=")
    assert "Date.now" not in page and "Math.random" not in page
    assert "fetch(" not in page and "<script src" not in page
    action = insert.action("shot", "canvas_flow")
    with pytest.raises(ValueError, match="direction mismatch"):
        atlas.resolve_insert(
            action,
            registered_ref="autoclip_atlas_flow_v3",
            clock={
                "width": 1920,
                "height": 1080,
                "frames": 160,
                "fps_num": 30,
                "fps_den": 1,
            },
            passage=insert.passage,
        )
    for other in (
        specimen("flow", "section", "left"),
        specimen("orbit", "names", "canvas"),
        atlas.AtlasInsert("flow", 0, 103, "cue"),
    ):
        assert "window.AtlasSpatial =" not in atlas.atlas_html(other)


@pytest.mark.skipif(not shutil.which("node"), reason="requires Node")
def test_camera_and_generic_mesh_bounds_without_gpu():
    sdk = Path(__file__).resolve().parents[1] / "assets" / "automotion_sdk"
    # A second, non-flight mesh exercises the generic camera. Use the same
    # projection for anchor pins as the shader, also under portrait safe bounds.
    js = """
    global.window = {};
    const assert = require('node:assert/strict');
    require(SDK + '/atlas_spatial.js');
    const {Mesh, camera} = window.AtlasSpatial;
    const curve = new Mesh();
    curve.patch(64, 10, [.4,.3,.2,.7], (u,v) =>
      [6*Math.cos(6*u)*v, 8*u-4, 3*Math.sin(6*u)*v]);
    const probes = [];
    for(let i=0;i<curve.data.length;i+=10) probes.push(curve.data.slice(i,i+3));
    assert.ok(curve.data.every(Number.isFinite));
    assert.equal(curve.indices.length, 64*10*6);
    const options = {target:[0,0,0],yaw:.8,elevation:.32,roll:-.37,distance:14,
                     anchor:[10,1900],span:150,probes};
    for(const frame of [[80,15,1760,788],[60,90,960,1482],[140,120,550,285]]){
      const [x,y,w,h] = frame;
      const view = camera({...options,frame});
      for(const p of probes) {
        const [a,b] = view.point(p);
        assert.ok(a>=x-.001 && a<=x+w+.001 && b>=y-.001 && b<=y+h+.001);
      }
      assert.throws(()=>view.point(view.eye), /near plane/);
      assert.deepEqual(view.point(probes[80]),camera({...options,frame}).point(probes[80]));
    }
    """
    subprocess.run(
        ["node", "-e", "const SDK = " + json.dumps(str(sdk)) + ";" + js],
        check=True,
        timeout=15,
    )


def test_spatial_subjects_replay_out_of_order_and_have_cpu_fallback(
    tmp_path, monkeypatch
):
    """Run with AUTOCLIP_TEST_SPATIAL=1 on hosts with Studio Chromium installed."""
    import os

    if os.environ.get("AUTOCLIP_TEST_SPATIAL") != "1":
        pytest.skip("requires Studio Chromium with WebGL 2")
    from playwright.sync_api import sync_playwright

    from backend.services.studio.automotion.v11.html_overlay import (
        _chromium_launch_kwargs,
    )
    from backend.services.studio.chromium_sandbox import install_sync_sandbox

    monkeypatch.setenv("AUTOCLIP_DATA_DIR", str(tmp_path))
    faults = []
    with sync_playwright() as pw:
        browser = pw.chromium.launch(**_chromium_launch_kwargs())
        page = browser.new_page(viewport={"width": 1920, "height": 1080})
        install_sync_sandbox(page, [tmp_path])
        page.on("pageerror", lambda error: faults.append(str(error)))
        page.add_init_script(
            """const native = HTMLCanvasElement.prototype.getContext;
            HTMLCanvasElement.prototype.getContext = function(kind,...args) {
              if (kind === 'webgl2' && location.search === '?cpu') return null;
              return native.call(this,kind,...args);
            };"""
        )
        for view, recall in [
            ("section", None),
            ("headwind", None),
            ("tailwind", "headwind"),
        ]:
            item = specimen("flow", view, "canvas")
            item.passage.beats[0].stage.recall = recall
            path = tmp_path / (view + ".html")
            path.write_text(atlas.atlas_html(item), encoding="utf-8")
            for suffix, expected in [("", "webgl2"), ("?cpu", "canvas2d")]:
                page.goto(path.as_uri() + suffix)
                assert page.evaluate("window.atlasRenderer") == expected
                assert page.evaluate(
                    """() => {
                      const shot = t => {
                        seekTo(t);
                        return document.querySelector('canvas').toDataURL('image/jpeg');
                      };
                      const a=shot(2.5), b=shot(.5);
                      return a!==b && a===shot(2.5);
                    }"""
                )
                if not suffix:
                    assert page.evaluate("window.atlasViews.map(v=>v.view)") == (
                        [recall, view] if recall else [view]
                    )
        browser.close()
        assert not faults
