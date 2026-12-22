"""No network, credentials or live project data."""

import json
from pathlib import Path
from unittest.mock import Mock

import pytest

from backend.services.studio.automotion import infographic as am
from backend.services.studio.automotion import ink_render as ink


@pytest.fixture
def job():
    raw = json.loads(
        (Path(__file__).parent / "fixtures/automotion/cutaway.json").read_text()
    )
    ctx, kit = raw["context"], raw["kit"]
    kit["template"] = "editorial_landscape"
    kit["assets"] = [
        {
            "id": "ink",
            "ref": am.ASSET,
            "modes": ["cutaway"],
            "anchor_x": 0.5,
            "anchor_y": 0.5,
            "params": {},
        }
    ]
    ctx["cues"] = [
        {"start": 20, "end": 64, "id": "a", "text": "部分地区"},
        {"start": 64, "end": 170, "id": "b", "text": "最高增长 30%"},
    ]
    scene = {
        "window": "w0",
        "kind": "metric",
        "relation": "focus",
        "emphasis": 1,
        "axis": "horizontal",
        "sweep": "outward",
        "curvature": -0.4,
        "reason": "Retain both qualifiers",
        "beats": [
            {"cue": "a", "label": "部分地区", "detail": ""},
            {"cue": "b", "label": "最高增长 30%", "detail": ""},
        ],
    }
    return {
        "enabled": True,
        "context": ctx,
        "kit": kit,
        "approved_refs": {am.ASSET},
        "director": Mock(return_value={"scenes": [scene]}),
    }


@pytest.mark.parametrize("fps", [(25, 1), (30, 1), (30000, 1001)])
def test_grounded_clock(job, fps):
    job["context"].update(fps_num=fps[0], fps_den=fps[1])
    result = am.direct(**job)
    assert result.status == "planned"
    job["director"].assert_called_once()
    data = job["director"].call_args.args[1]
    assert "plate_ref" not in str(data) and "protected_regions" not in str(data)
    (cut,) = result.cuts
    assert cut.window.start == 20 and cut.window.end == 20 + 5 * fps[0] // fps[1]
    assert cut.onsets[1] == 44 / (cut.window.end - 20)
    assert [a.mode for a in result.direction.plan.actions] == [
        "live",
        "cutaway",
        "live",
    ]


@pytest.mark.parametrize(
    "patch",
    [
        {"stage": "packaged"},
        {"motion_allowed": False},
        {"caption_owner": "classic_burn"},
        {"locked_template": "other"},
        {"frames": 99},
        {"fps_den": 0},
        {"cues": [], "timing": "none"},
        {"width": 1080},
        {"fps_num": 300},
    ],
)
def test_preflight(job, patch):
    job["context"].update(patch)
    assert am.direct(**job).status != "planned"
    job["director"].assert_not_called()


@pytest.mark.parametrize(
    "patch",
    [
        {"manual": True},
        {"primary_subject": "chart"},
        {"narrative_role": "demo"},
        {"protection_known": False},
        {"narrative_role": "reaction"},
    ],
)
def test_never_offer_protected_shot(job, patch):
    job["context"]["shots"][0].update(patch)
    assert am.direct(**job).status == "no_window"
    job["director"].assert_not_called()


def test_disabled_or_unregistered(job):
    job["enabled"] = False
    assert am.direct(**job).status == "disabled"
    job.update(enabled=True, approved_refs=set())
    assert am.direct(**job).status == "preserve_policy"
    job["director"].assert_not_called()


@pytest.mark.parametrize(
    "patch",
    [
        {"window": "fake"},
        {"script": "alert(0)"},
        {"curvature": float("inf")},
        {"emphasis": -1},
        {"kind": "contrast"},
        {"beats": []},
        {"reason": ""},
    ],
)
def test_untrusted_output(job, patch):
    job["director"].return_value["scenes"][0].update(patch)
    assert am.direct(**job).status == "invalid_design"


@pytest.mark.parametrize(
    "label", ["300%", "30", "0%", "30%", "最高增长 3", "<b>30%</b>"]
)
def test_no_number_or_qualifier_loss(job, label):
    job["director"].return_value["scenes"][0]["beats"][1]["label"] = label
    assert am.direct(**job).status == "invalid_design"


def test_preservation_and_transport_failure(job):
    job["director"].return_value = {"scenes": []}
    assert am.direct(**job).status == "keep_live"
    job["director"].side_effect = TimeoutError()
    assert am.direct(**job).status == "director_unavailable"
    assert job["director"].call_count == 2


@pytest.mark.parametrize(
    "kind,relation",
    [("contrast", "pair"), ("process", "parts"), ("process", "sequence")],
)
def test_relations(job, kind, relation):
    job["director"].return_value["scenes"][0].update(kind=kind, relation=relation)
    assert am.direct(**job).status == "planned"


def test_measure_before_render(job, monkeypatch, tmp_path):
    rect = {
        "x": 0.1,
        "y": 0.6,
        "w": 0.8,
        "h": 0.08,
        "slot": "subtitle",
        "kind": "caption",
    }
    row = {
        "start": 20,
        "end": 170,
        "occupied": {
            "status": "reported",
            "has_rendered_layers": True,
            "rects": [rect],
        },
    }
    job.update(measure=lambda _: [row], folder=tmp_path)
    render = Mock()
    monkeypatch.setattr(ink, "render", render)
    assert ink.prepare(**job).status == "unsafe_composition"
    render.assert_not_called()
    rect["y"] = 0.88
    render.side_effect = RuntimeError()
    assert ink.prepare(**job).status == "render_failed"
    render.side_effect = None
    assert ink.prepare(**job).status == "prepared"
    assert len(list(tmp_path.iterdir())) == 0


def test_configured_model_no_failover(monkeypatch):
    from backend.core.llm_degrade import single_attempt_cap_active
    from backend.services.studio.intelligence_parts import json_and_text

    def answer(prompt, data, *, allow_backup_connections):
        assert single_attempt_cap_active() and not allow_backup_connections
        return {"scenes": []}

    monkeypatch.setattr(json_and_text, "text_json", answer)
    assert am.configured_director("test", {}) == {"scenes": []}


def test_every_drawing_branch_seeks(tmp_path):
    # Exercise the installed SDK, including draw-time variable scopes. The
    # browser is only required for the separate real rendering acceptance.
    import subprocess

    sdk = ink.ROOT / "automotion_sdk" / "ac_ink.js"
    probe = tmp_path / "probe.cjs"
    probe.write_text(
        """
const calls = [];
const ctx = new Proxy({
  createImageData: () => ({data:new Uint8Array(4)}),
  createRadialGradient: () => ({addColorStop(){}}),
  measureText: () => ({width:80}),
}, {get(target, key){return target[key] ?? ((...args)=>calls.push([key,...args]));}});
global.window = {};
global.document = {fonts:{load:async()=>[{}]},createElement:()=>({
  getContext:()=>ctx, toDataURL:()=>'data:image/jpeg;base64,QQ=='
})};
require(process.argv[2]);
(async()=>{
 for(const [kind,relation,n] of [['metric','focus',2],['metric','pair',2],
          ['contrast','pair',2],['process','sequence',3],['process','parts',2]]){
   for(const axis of ['horizontal','vertical']){
    const draw=await window.inkFilm({width:1920,height:1080,
      theme:{foil:'#dfceaa',paper:'#ffffff',ink:'#000000',display:'A',body:'B'},
      scene:{kind,relation,axis,emphasis:1,curvature:0.3,sweep:'inward',
        beats:Array.from({length:n},()=>({label:'30%',detail:'qualified'}))},
      onsets:[0,.3,.55].slice(0,n)});
    for(const t of [1,0,.4,.8]){
      calls.length=0; draw(t);
      if(calls.flat().some(x=>typeof x==='number'&&!Number.isFinite(x)))throw Error(kind);
    }
   }
 }
})().catch(e=>{console.error(e);process.exitCode=1});
""",
        encoding="utf-8",
    )
    subprocess.run(["node", str(probe), str(sdk)], check=True, timeout=30)
