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
    # Start after three seconds even on the 30 fps clock.
    ctx["frames"] = 300
    ctx["shots"][0].update(end=300, source_end_us=20200000)
    ctx["cues"] = [
        {"start": 110, "end": 154, "id": "a", "text": "部分地区"},
        {"start": 154, "end": 260, "id": "b", "text": "最高增长 30%"},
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
    assert cut.window.start == 110 and cut.window.end == 110 + 5 * fps[0] // fps[1]
    assert cut.onsets[1] == 44 / (cut.window.end - 110)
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
        "start": 110,
        "end": 260,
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


def test_missing_playwright_keeps_live(job, monkeypatch, tmp_path):
    from importlib import import_module

    # A previous optional-runtime test can restore sys.modules but leave a
    # stale package attribute. Patch the same module that render() imports.
    optional_deps = import_module("backend.core.optional_deps")
    load = Mock(return_value=None)
    monkeypatch.setattr(optional_deps, "safe_import_optional", load)
    row = {
        "start": 110,
        "end": 260,
        "occupied": {"status": "reported", "has_rendered_layers": False, "rects": []},
    }
    result = ink.prepare(**job, measure=lambda _: [row], folder=tmp_path)
    load.assert_any_call(
        "playwright.sync_api", attr="sync_playwright", reason="automotion_ink"
    )
    assert result.status == "render_failed"
    assert not result.intervals and not list(tmp_path.iterdir())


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
    for(const preview of [false,true])for(const [width,height] of [[1920,1080],[1080,1920]]){
    const draw=await window.inkFilm({width,height,thread:"test",preview,count:n,
      theme:{foil:'#dfceaa',paper:'#ffffff',ink:'#000000',display:'A',body:'B'},
      scene:{kind,relation,axis,emphasis:1,curvature:0.3,sweep:'inward',
        beats:Array.from({length:n},()=>({label:'30%',detail:'qualified'}))},
      onsets:[0,.3,.55].slice(0,n)});
    for(const t of [1,0,.4,.8]){
      calls.length=0; draw(t);
      if(calls.some(([key])=>key==='ellipse'||key==='arc'))throw Error('decorative disk');
      const text=calls.filter(([key])=>key==='fillText').map(([,value])=>value);
      if(text.some(s=>/^0[1-3]$/.test(s))) throw Error('detached number: '+text);
      if(preview&&text.some(s=>s!=='test')) throw Error('premature reveal: '+text);
      if(kind==='process'&&!preview){
        const spoken=[0,.3,.55].slice(0,n).filter(start=>start===0||start<t).length;
        const cards=calls.filter(([key,,,w])=>key==='fillRect'&&w<width).length;
        if(cards!==spoken||text.length!==spoken+1)throw Error('unlabelled or premature card');
      }
      if(calls.flat().some(x=>typeof x==='number'&&!Number.isFinite(x)))throw Error(kind);
    }
    }
   }
 }
 const label='MINIMUM MAXIMUM MEMORY BANDWIDTH';
 ctx.measureText=s=>({width:s.length*0.62*parseFloat(ctx.font.split(" ")[1])});
 for(const [kind,relation] of [['process','parts'],['contrast','pair'],['metric','focus']]){
   const draw=await window.inkFilm({width:1080,height:1920,
     theme:{foil:'#dfceaa',paper:'#ffffff',ink:'#000000',display:'A',body:'B',side:.18},
     scene:{kind,relation,emphasis:1,beats:[{label},{label:'30%'}]},
     onsets:[0,.26]});
   calls.length=0; draw(.9);
   const rows=calls.filter(([key])=>key==='fillText').map(([,s])=>s);
   if(rows.length!==3||rows.join(' ')!==label+' 30%')throw Error(kind+' lost text');
 }
})().catch(e=>{console.error(e);process.exitCode=1});
""",
        encoding="utf-8",
    )
    subprocess.run(["node", str(probe), str(sdk)], check=True, timeout=30)


def _opening_job(job):
    ctx = job["context"]
    ctx["frames"] = 620
    ctx["shots"][0].update(end=620, source_end_us=30866667)
    ctx["cues"][0].update(start=440, end=484)
    ctx["cues"][1].update(start=484, end=580)
    ctx["cues"].insert(
        0, {"start": 90, "end": 172, "id": "intro", "text": "哪些地区的变化最明显？"}
    )
    raw = job["director"].return_value
    raw["opening"] = {"window": "w0", "cue": "intro", "label": "地区"}
    raw["scenes"][0]["window"] = "w1"
    return raw


def test_opening_binds_to_later_evidence(job):
    raw = _opening_job(job)
    result = am.direct(**job)
    assert result.status == "planned"
    lead, payoff = result.cuts
    assert lead.preview and not payoff.preview
    assert lead.window.start == 90 and lead.window.end == 192
    assert lead.thread == payoff.thread == "地区"
    assert [b.label for b in lead.scene.beats] == ["地区"]
    assert job["director"].call_args.args[1]["opening_windows"] == ["w0"]
    raw["opening"]["label"] = "新增"
    assert am.direct(**job).status == "invalid_design"
    raw["opening"].update(window="w1", cue="a", label="部分")
    assert am.direct(**job).status == "invalid_design"


@pytest.mark.parametrize(
    "text,label,expected",
    [
        ("These are not guaranteed returns.", "guaranteed returns", "invalid_design"),
        ("These are guaranteed returns.", "guaranteed returns", "planned"),
        ("总计十万", "十万", "invalid_design"),
        ("系统一年节省多少？", "系统一年", "invalid_design"),
        ("统一平台十万个用户", "统一平台十万", "invalid_design"),
        ("The count was ten.", "ten", "invalid_design"),
    ],
)
def test_opening_evidence(job, text, label, expected):
    raw = _opening_job(job)
    job["context"]["cues"][0]["text"] = text
    raw["opening"]["label"] = label
    assert am.direct(**job).status == expected


def test_opening_negation_across_cues(job):
    raw = _opening_job(job)
    cues = job["context"]["cues"]
    cues[0].update(start=110, text="guaranteed returns.")
    cues.insert(0, {"start": 90, "end": 110, "id": "prev", "text": "These are not"})
    raw["opening"].update(window="w1", label="guaranteed returns")
    raw["scenes"][0]["window"] = "w2"
    assert am.direct(**job).status == "invalid_design"


@pytest.mark.parametrize(
    "text,label",
    [("up to ten", "ten"), ("ten percent", "ten"), ("最多十万", "十万")],
)
def test_word_number_limits(job, text, label):
    job["context"]["cues"][1]["text"] = "Forecast: " + text
    beat = job["director"].return_value["scenes"][0]["beats"][1]
    beat["label"] = label
    assert am.direct(**job).status == "invalid_design"
    beat["label"] = text
    assert am.direct(**job).status == "planned"


def test_failed_cleanup_preserves_live_fallback(job, tmp_path, monkeypatch):
    _opening_job(job)

    def measure(direction):
        for a in direction.plan.actions:
            if a.mode == "cutaway":
                yield {
                    "start": a.start,
                    "end": a.end,
                    "occupied": {
                        "status": "reported",
                        "has_rendered_layers": False,
                        "rects": [],
                    },
                }

    blocked = Mock(side_effect=PermissionError)
    with monkeypatch.context() as m:
        m.setattr(ink, "render", Mock(side_effect=[None, OSError()]))
        m.setattr(Path, "unlink", blocked)
        result = ink.prepare(**job, measure=measure, folder=tmp_path)
    assert result.status == "render_failed" and not result.intervals
    blocked.assert_called_once()


@pytest.mark.parametrize(
    "text",
    ["That's how it works.", "make your own", "这是一句重复的原话", "这是同一句话"],
)
def test_reject_sentence_echo(job, text):
    job["context"]["cues"][0]["text"] = text
    job["director"].return_value["scenes"][0]["beats"][0]["label"] = text
    assert am.direct(**job).status == "invalid_design"


def test_portrait_safe_band_and_frozen_palette(job, monkeypatch, tmp_path):
    import hashlib

    def seal(tokens):
        body = json.dumps(tokens, sort_keys=True, separators=(",", ":")).encode()
        return {**tokens, "tokens_digest": hashlib.sha256(body).hexdigest()}

    cfg = {
        "template_id": "editorial",
        "tokens_version": "1.0",
        "palette": {
            "bg_primary": "#0B1E1B",
            "text_primary": "#F4F1EA",
            "accent": "#E8A857",
        },
        "typography": {"body_font": "Inter Tight", "display_font": "Instrument Serif"},
        "safe_margins": {"top": 0.08, "left": 0.07, "right": 0.07, "bottom": 0.24},
    }
    job["kit"].update(template="editorial", aspects=["portrait"])
    job["context"].update(width=1080, height=1920, aspect="portrait")
    row = {
        "start": 110,
        "end": 260,
        "occupied": {
            "status": "reported",
            "has_rendered_layers": True,
            "rects": [
                {
                    "slot": "subtitle",
                    "kind": "caption",
                    "x": 0.1,
                    "y": 0.74,
                    "w": 0.8,
                    "h": 0.15,
                }
            ],
        },
    }
    job.update(
        design_tokens=seal(cfg),
        caption_safe_rect={"x": 0.05, "y": 0.70, "w": 0.90, "h": 0.20},
        folder=tmp_path,
        measure=lambda _: [row],
    )
    render = Mock()
    monkeypatch.setattr(ink, "render", render)
    first = ink.prepare(**job)
    assert first.status == "prepared"
    assert first.exchange.checks[0].effect_bounds[0].h == 0.70
    assert render.call_args.args[3]["foil"] == "#E8A857"
    cfg["palette"]["accent"] = "#99DDEE"
    assert ink.prepare(**job).status == "invalid_design_tokens"
    job["director"].assert_called_once()
    job["design_tokens"] = seal(cfg)
    second = ink.prepare(**job)
    assert second.exchange.context.revision != first.exchange.context.revision
    row["occupied"]["rects"][0]["y"] = 0.69
    assert ink.prepare(**job).status == "unsafe_composition"
    assert render.call_count == 2
    cfg["typography"]["display_font"] = "url(https://example.invalid)"
    job["design_tokens"] = seal(cfg)
    assert ink.prepare(**job).status == "invalid_design_tokens"


@pytest.mark.parametrize(
    "prefix,value", [("This is up to", "20%"), ("The forecast is not", "30%")]
)
def test_cross_cue_qualifier_cannot_be_dropped(job, prefix, value):
    job["context"]["cues"][0]["text"] = prefix
    job["context"]["cues"][1]["text"] = value
    job["director"].return_value["scenes"][0].update(
        window="w1", emphasis=0, beats=[{"cue": "b", "label": value}]
    )
    assert am.direct(**job).status == "invalid_design"
    job["context"]["cues"][0]["text"] = "The actual number is"
    assert am.direct(**job).status == "planned"


@pytest.mark.parametrize("topic", ["统一平台", "統一標準", "唯一入口"])
def test_opening_mandarin_noun(job, topic):
    raw = _opening_job(job)
    job["context"]["cues"][0]["text"] = topic + "带来哪些变化？"
    raw["opening"]["label"] = topic
    assert am.direct(**job).status == "planned"

    # Test the metric on its own, independent of the repeated-topic guard.
    del raw["opening"]
    raw["scenes"][0]["beats"][1]["label"] = topic
    job["context"]["cues"][-1]["text"] = topic
    assert am.direct(**job).status == "invalid_design"


@pytest.mark.parametrize("people,first", [("solo", 90), ("duo", 150), ("group", 150)])
@pytest.mark.parametrize("fps", [(30, 1), (30000, 1001)])
def test_live_intro_applies_to_all_windows(job, people, first, fps):
    ctx = job["context"]
    ctx.update(fps_num=fps[0], fps_den=fps[1], frames=360)
    ctx["shots"][0].update(people_count=people, end=360, source_end_us=22200000)
    ctx["cues"] = [
        {"start": t, "end": t + 1, "id": f"q{t}", "text": "增长30%。"}
        for t in (0, 89, 90, 149, 150, 180)
    ]
    scene = job["director"].return_value["scenes"][0]
    scene.update(emphasis=0, beats=[{"cue": f"q{first}", "label": "增长30%"}])
    result = am.direct(**job)
    data = job["director"].call_args.args[1]
    assert min(w["start_seconds"] for w in data["windows"].values()) >= first / 30
    assert result.status == "planned" and result.cuts[0].window.start == first


def test_intro_only_has_no_window_or_call(job):
    ctx = job["context"]
    ctx["cues"] = [{"start": 0, "end": 180, "id": "a", "text": "Welcome"}]
    assert am.direct(**job).status == "no_window"
    job["director"].assert_not_called()


@pytest.mark.parametrize(
    "label",
    [
        "01",
        "②",
        "Step 03",
        "01 / 02",
        "第１步",
        "要点二",
        "cognitively lacking",
        "because of",
        "取决于",
        "this",
    ],
)
def test_no_placeholder_or_fragment_even_if_quoted(job, label):
    job["context"]["cues"][1]["text"] = label + " more information"
    scene = job["director"].return_value["scenes"][0]
    scene.update(kind="process", relation="parts")
    scene["beats"][1]["label"] = label
    assert am.direct(**job).status == "invalid_design"


def test_director_can_supply_just_grounded_content(job):
    scene = job["director"].return_value["scenes"][0]
    for field in ("axis", "curvature", "emphasis", "sweep"):
        scene.pop(field)
    result = am.direct(**job)
    assert result.status == "planned"
    assert result.cuts[0].scene.emphasis == 1


@pytest.mark.parametrize(
    "text,label,expected",
    [
        (
            "Models are not multimodal enough.",
            "multimodal enough",
            "not multimodal enough",
        ),
        ("They can’t do computer use yet.", "computer use", "can’t do computer use"),
        ("该系统无法处理视频。", "处理视频", "无法处理视频"),
    ],
)
def test_restore_literal_same_cue_negation(job, text, label, expected):
    job["context"]["cues"][1]["text"] = text
    scene = job["director"].return_value["scenes"][0]
    scene.update(kind="process", relation="parts")
    scene["beats"][1]["label"] = label
    result = am.direct(**job)
    assert result.status == "planned"
    assert result.cuts[0].scene.beats[1].label == expected


def test_bad_independent_point_does_not_veto_valid_scene(job):
    from copy import deepcopy

    raw = _opening_job(job)
    raw.pop("opening")
    extra = deepcopy(raw["scenes"][0])
    extra.update(window="w0", kind="process", relation="parts")
    extra["beats"] = [{"cue": "intro", "label": s} for s in ("步骤", "重点")]
    job["context"]["cues"][0]["text"] = "步骤和重点"
    raw["scenes"].insert(0, extra)
    result = am.direct(**job)
    assert result.status == "planned"
    assert [cut.window.start for cut in result.cuts] == [440]
    assert result.detail_reason == "dropped_incomplete_label"


@pytest.mark.parametrize("foreground", ["#838383", "#202020"])
def test_ink_preserves_v1_input_floor_and_enhances_output_contrast(foreground):
    import hashlib

    cfg = ink.default_design_tokens("editorial_landscape")
    cfg.pop("tokens_digest")
    cfg["palette"]["text_primary"] = foreground
    cfg["tokens_digest"] = hashlib.sha256(
        json.dumps(cfg, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    if foreground == "#202020":
        with pytest.raises(ValueError, match="low_contrast"):
            ink._theme("editorial_landscape", False, cfg, None)
        return
    theme = ink._theme("editorial_landscape", False, cfg, None)
    assert cfg["palette"]["text_primary"] == foreground
    assert theme["digest"] == cfg["tokens_digest"]
    assert theme["paper"] != foreground

    def luminance(color):
        channels = (int(color[i : i + 2], 16) / 255 for i in (1, 3, 5))
        linear = [
            v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4
            for v in channels
        ]
        return sum(x * w for x, w in zip(linear, (0.2126, 0.7152, 0.0722))) + 0.05

    for role in ("paper", "foil"):
        assert luminance(theme[role]) / luminance(theme["ink"]) >= 7


@pytest.mark.parametrize(
    "quantity,expected", [("120", "planned"), ("01", "invalid_design")]
)
def test_grounded_count_with_explicit_subject(job, quantity, expected):
    job["context"]["cues"][0]["text"] = "The total team size was"
    job["context"]["cues"][1]["text"] = quantity + " at launch"
    scene = job["director"].return_value["scenes"][0]
    scene["beats"][0]["label"] = "team size"
    scene["beats"][1]["label"] = quantity
    assert am.direct(**job).status == expected


def test_same_cue_repair_cannot_drop_units_or_prior_negation(job):
    job["context"]["cues"][0]["text"] = "A forecast is not"
    job["context"]["cues"][1]["text"] = "guaranteed revenue or wages"
    scene = job["director"].return_value["scenes"][0]
    scene.update(
        kind="contrast",
        relation="pair",
        window="w1",
        beats=[
            {"cue": "b", "label": "guaranteed revenue"},
            {"cue": "b", "label": "wages"},
        ],
    )
    assert am.direct(**job).detail_reason == "missing_negation"


@pytest.fixture
def callback_job(job):
    ctx = job["context"]
    ctx.update(frames=750, fps_num=30, fps_den=1)
    ctx["shots"][0].update(end=750, source_end_us=35200000)
    ctx["cues"] = [
        {
            "id": "early",
            "start": 30,
            "end": 95,
            "text": "They predicted a single quarter.",
        },
        {"id": "aside", "start": 180, "end": 230, "text": "We ran a trial."},
        {
            "id": "now",
            "start": 480,
            "end": 565,
            "text": "Instead it took several years.",
        },
        {"id": "later", "start": 650, "end": 710, "text": "New forecast"},
    ]
    job["director"].return_value["scenes"][0].update(
        kind="contrast",
        relation="pair",
        window="w1",
        beats=[
            {"cue": "early", "label": "single quarter"},
            {"cue": "now", "label": "several years"},
        ],
    )
    return job


def test_explanation_can_recall_a_finished_quote_without_covering_the_intro(
    callback_job,
):
    result = am.direct(**callback_job)
    assert result.status == "planned", result.detail_reason
    (cut,) = result.cuts
    assert cut.window.start == 480 and cut.window.end == 630
    assert cut.onsets[0] == 0 < cut.onsets[1] <= 0.72
    assert [b.cue for b in cut.scene.beats] == ["early", "now"]
    assert [
        (a.start, a.cue) for a in result.direction.plan.actions if a.mode == "cutaway"
    ] == [(480, "now")]


@pytest.mark.parametrize(
    "fault",
    ["future", "hidden", "overlap", "stale", "fabricated", "negated", "reversed"],
)
def test_recall_requires_both_verifiable_history_and_current_evidence(
    callback_job, fault
):
    job = callback_job
    beats = job["director"].return_value["scenes"][0]["beats"]
    if fault == "future":
        beats[1].update(cue="later", label="New forecast")
    elif fault == "hidden":
        job["context_only"] = frozenset({"early"})
    elif fault == "overlap":
        job["context"]["cues"][0]["end"] = 481
    elif fault == "stale":
        beats[1].update(cue="aside", label="ran a trial")
    elif fault == "fabricated":
        beats[0]["label"] = "single month"
    elif fault == "negated":
        job["context"]["cues"][0]["text"] = "They did not expect a single quarter."
        beats[0]["label"] = "expect a single quarter"
    else:
        beats.reverse()
    assert am.direct(**job).status == "invalid_design"


def _split_limitation(job):
    job["context"]["cues"][0]["text"] = "Today we don't have"
    job["context"]["cues"][1]["text"] = "continuous monitoring. No human review."
    scene = job["director"].return_value["scenes"][0]
    scene.update(
        kind="process",
        relation="parts",
        window="w1",
        beats=[
            {"cue": "b", "label": "continuous monitoring"},
            {"cue": "b", "label": "No human review"},
        ],
    )
    return scene


def test_restore_adjacent_split_negation_without_earlier_display(job):
    _split_limitation(job)
    result = am.direct(**job)
    assert result.status == "planned", result.detail_reason
    assert result.cuts[0].scene.beats[0].label == "don't have continuous monitoring"
    assert result.cuts[0].window.start == 154


@pytest.mark.parametrize("fault", ["pause", "blocked", "duo", "numeric"])
def test_do_not_infer_split_negation_when_ambiguous(job, fault):
    scene = _split_limitation(job)
    if fault == "pause":
        job["context"]["cues"][0]["end"] -= 30
    elif fault == "blocked":
        job["context_only"] = frozenset({"a"})
    elif fault == "duo":
        job["context"]["shots"][0]["people_count"] = "duo"
    else:
        job["context"]["cues"][1]["text"] = "20 units. No human review."
        scene["beats"][0]["label"] = "20 units"
    assert am.direct(**job).status == "invalid_design"


def test_recalled_pair_waits_for_the_end_of_a_split_quote(callback_job):
    ctx = callback_job["context"]
    ctx["cues"][2].update(text="Instead we don't have", end=550)
    ctx["cues"].insert(
        3, {"id": "tail", "start": 551, "end": 620, "text": "continuous monitoring."}
    )
    scene = callback_job["director"].return_value["scenes"][0]
    scene["beats"][1]["label"] = "don't have continuous monitoring"
    result = am.direct(**callback_job)
    assert result.status == "planned", result.detail_reason
    assert result.cuts[0].onsets[1] == (551 - 480) / 150


@pytest.mark.parametrize("subject", ["30%", "12", "10 million", "三万"])
def test_quantity_cannot_anchor_a_bare_count(job, subject):
    job["context"]["cues"][0]["text"] = f"At {subject} completion"
    job["context"]["cues"][1]["text"] = "we had 120 staff"
    beats = job["director"].return_value["scenes"][0]["beats"]
    beats[0]["label"] = subject
    beats[1]["label"] = "120"
    assert am.direct(**job).status == "invalid_design"


def test_callback_sequence_respects_order_inside_current_cue(callback_job):
    callback_job["context"]["cues"][2]["text"] = "Then test before release."
    scene = callback_job["director"].return_value["scenes"][0]
    scene.update(kind="process", relation="sequence")
    scene["beats"][1:] = [
        {"cue": "now", "label": "release"},
        {"cue": "now", "label": "test"},
    ]
    assert am.direct(**callback_job).detail_reason == "reverse_time"
    scene["beats"][1:] = reversed(scene["beats"][1:])
    assert am.direct(**callback_job).status == "planned"


def test_recall_preserves_four_word_negation(callback_job):
    callback_job["context"]["cues"][0]["text"] = "They did not expect a delay."
    callback_job["director"].return_value["scenes"][0]["beats"][0]["label"] = (
        "expect a delay"
    )
    result = am.direct(**callback_job)
    assert result.status == "planned"
    assert result.cuts[0].scene.beats[0].label == "not expect a delay"


@pytest.mark.parametrize("join", ["or", "nor"])
def test_coordinated_negation_cannot_become_positive(job, join):
    scene = _split_limitation(job)
    scene["beats"] = [{"cue": "b", "label": s} for s in ("human review", "monitoring")]
    job["context"]["cues"][1]["text"] = f"human review {join} monitoring."
    assert am.direct(**job).detail_reason == "missing_negation"
    job["context"]["cues"][1]["text"] = "human review. We added monitoring."
    assert am.direct(**job).status == "planned"


def test_count_anchor_may_include_an_identifier(job):
    job["context"]["cues"][0]["text"] = "The number of IPv6 hosts was"
    job["context"]["cues"][1]["text"] = "120 at launch"
    beats = job["director"].return_value["scenes"][0]["beats"]
    beats[0]["label"], beats[1]["label"] = "IPv6 hosts", "120"
    assert am.direct(**job).status == "planned"


def test_sequence_validates_the_later_occurrence(job):
    scene = job["director"].return_value["scenes"][0]
    scene.update(kind="process", relation="sequence")
    scene["beats"] = [{"cue": "a", "label": s} for s in ("run tests", "warm cache")]
    cue = job["context"]["cues"][0]
    cue["text"] = "Warm cache, run tests, then warm cache again."
    assert am.direct(**job).status == "planned"
    cue["text"] = "Warm cache, run tests, then never warm cache."
    result = am.direct(**job)
    assert result.cuts[0].scene.beats[1].label == "never warm cache"


def test_same_frame_cues_keep_transcript_order(callback_job):
    ctx = callback_job["context"]
    ctx["cues"].insert(
        3, {"id": "sibling", "start": 480, "end": 550, "text": "Sell afterwards."}
    )
    scene = callback_job["director"].return_value["scenes"][0]
    scene.update(kind="process", relation="sequence")
    scene["beats"].insert(1, {"cue": "sibling", "label": "Sell"})
    assert am.direct(**callback_job).detail_reason == "reverse_time"


@pytest.mark.parametrize("subject", ["USD30", "CNY30", "EUR30"])
def test_currency_is_not_a_subject_even_before_a_copula(job, subject):
    job["context"]["cues"][0]["text"] = f"At launch {subject} was"
    job["context"]["cues"][1]["text"] = "120 at launch"
    beats = job["director"].return_value["scenes"][0]["beats"]
    beats[0]["label"], beats[1]["label"] = subject, "120"
    assert am.direct(**job).status == "invalid_design"


@pytest.mark.parametrize(
    "subject_text", ["Team size rose. Staff turnover was", "Team size was not"]
)
def test_bare_count_rejects_unrelated_or_negated_subject(job, subject_text):
    job["context"]["cues"][0]["text"] = subject_text
    job["context"]["cues"][1]["text"] = "120 at launch"
    beats = job["director"].return_value["scenes"][0]["beats"]
    beats[0]["label"], beats[1]["label"] = "Team size", "120"
    assert am.direct(**job).status == "invalid_design"


def test_no_bare_count_from_recalled_subject(callback_job):
    ctx = callback_job["context"]
    ctx["cues"][0]["text"] = "We discussed team size"
    ctx["cues"][2]["text"] = "We received 120 applications"
    scene = callback_job["director"].return_value["scenes"][0]
    scene.update(kind="metric", relation="focus")
    scene["beats"][0]["label"], scene["beats"][1]["label"] = "team size", "120"
    assert am.direct(**callback_job).status == "invalid_design"


@pytest.mark.parametrize("transition", ["but", "yet"])
def test_negation_does_not_cross_independent_affirmative_clause(job, transition):
    scene = _split_limitation(job)
    job["context"]["cues"][1]["text"] = (
        f"We don't use gas {transition} choose solar or wind."
    )
    scene["beats"] = [{"cue": "b", "label": word} for word in ("solar", "wind")]
    assert am.direct(**job).status == "planned"


@pytest.mark.parametrize(
    "subject,statement",
    [("team size", "The team size was 120 at launch."), ("团队规模", "团队规模为120")],
)
def test_bare_count_in_local_statement(job, subject, statement):
    job["context"]["cues"] = [dict(job["context"]["cues"][0], text=statement)]
    beats = job["director"].return_value["scenes"][0]["beats"]
    beats[0]["label"] = subject
    beats[1].update(cue="a", label="120")
    assert am.direct(**job).status == "planned"


@pytest.mark.parametrize("suffix", ["hours", "GB", "千瓦时", "小时", "°C"])
@pytest.mark.parametrize("split", [True, False])
def test_bare_metric_never_discards_following_unit(job, suffix, split):
    a, b = job["context"]["cues"]
    a["text"] = "Battery life is 12" + ("" if split else " " + suffix)
    b["text"] = suffix if split else "The next model."
    beats = job["director"].return_value["scenes"][0]["beats"]
    beats[0]["label"] = "Battery life"
    beats[1].update(cue="a", label="12")
    assert am.direct(**job).status == "invalid_design"


@pytest.mark.parametrize("prefix", ["don't yet support", "have never yet supported"])
def test_adverb_does_not_end_negation(job, prefix):
    scene = _split_limitation(job)
    job["context"]["cues"][1]["text"] = f"We {prefix} solar or wind."
    scene["beats"] = [{"cue": "b", "label": word} for word in ("solar", "wind")]
    assert am.direct(**job).detail_reason == "missing_negation"


def test_reached_count_across_adjacent_cues(job):
    job["context"]["cues"][0]["text"] = "The team size reached"
    job["context"]["cues"][1]["text"] = "120 at launch"
    beats = job["director"].return_value["scenes"][0]["beats"]
    beats[0]["label"], beats[1]["label"] = "team size", "120"
    assert am.direct(**job).status == "planned"


@pytest.mark.parametrize(
    "tail, label, expected",
    [
        ("at most", "120", "invalid_design"),
        ("at least", "120", "invalid_design"),
        ("at most", "120 at most", "planned"),
        ("in on the new model", "120", "invalid_design"),
        ("in on the new model", "120 in", "planned"),
        ("in 2025", "120", "planned"),
        ("in June", "120", "planned"),
        (", at most", "120", "invalid_design"),
        (". At most three teams joined", "120", "planned"),
        ("before launch", "120", "planned"),
        ("after launch", "120", "planned"),
        ("until launch", "120", "planned"),
    ],
)
def test_preserve_quantity_suffixes(job, tail, label, expected):
    job["context"]["cues"][0]["text"] = "The size reached"
    job["context"]["cues"][1]["text"] = (
        "120" + ("" if tail[0] in ",." else " ") + tail + "."
    )
    beats = job["director"].return_value["scenes"][0]["beats"]
    beats[0]["label"], beats[1]["label"] = "size", label
    assert am.direct(**job).status == expected


@pytest.mark.parametrize(
    "label, expected",
    [
        ("IPv6", "invalid_design"),
        ("USD30", "planned"),
        ("CHF30", "planned"),
        ("SGD30", "planned"),
        ("NZD30", "planned"),
        ("R12", "planned"),
    ],
)
def test_metric_needs_a_quantity(job, label, expected):
    job["context"]["cues"][0]["text"] = f"Here is {label}."
    job["director"].return_value["scenes"][0].update(
        beats=[{"cue": "a", "label": label}], emphasis=0
    )
    assert am.direct(**job).status == expected
