"""Offline Studio clone layout probes. Report SVG geometry risks separately from visual fidelity."""

from __future__ import annotations

import argparse
import json
import tempfile
from pathlib import Path

from playwright.sync_api import sync_playwright

from backend.services.studio import overlay_fill
from backend.services.studio.models import Packaging, PackagingCue
from backend.services.studio.templates import cloner, registry

TEXTS = {
    "latin": ("en", "A little more time to learn"),
    "unbroken": ("en", "Supercalifragilisticexpialidocious" * 3),
    "numeric": ("en", "2026 Q4: 98.75% vs $1,450.20"),
    "punctuation": ("en", "A&B <one> ‘two’ — café…"),
    "combining": ("en", "Re\u0301sume\u0301, nai\u0308ve ideas"),
    "emoji": ("en", "Learning 👩🏽‍💻 with friends 🧑‍🤝‍🧑"),
    "han": ("zh", "海上生明月，天涯共此时。"),
    "mixed": ("zh", "从 Studio 到 4K，交付只需 15 秒"),
    "traditional": ("zh-Hant", "這裡的字幕應該怎麼排版？"),
    "kana": ("ja", "今日はどんな一日でしたか？"),
    "hangul": ("ko", "시간이 조금 더 필요해요"),
    "thai": ("th", "การเรียนรู้ไม่มีวันสิ้นสุด"),
    "arabic": ("ar", "نحتاج إلى وقت أطول للتعلم"),
    "bidi": ("ar", "الإصدار Studio 2.0 متاح اليوم"),
    "devanagari": ("hi", "हम कुछ नया सीख रहे हैं"),
    "cyrillic": ("ru", "Ещё немного времени на учёбу"),
    "single": ("zh", "光"),
    "german": ("de", "Geschwindigkeitsbegrenzung und Straßenverkehr"),
    "short": ("en", "Quick cut"),
    "long": ("zh", "我们会持续观察每一次变化，认真核对每一帧字幕的相对位置。" * 4),
}
STYLES = {
    "plain": {"caption_paint": "plain"},
    "tilted": {
        "caption_y": 0.88,
        "caption_px": 120,
        "angle_pattern": [10, -10],
        "caption_paint": "highlight",
        "emphasis_scale": 1.35,
        "caption_motion": "kinetic_slam",
    },
    "left": {
        "caption_align": "left",
        "caption_rows": 1,
        "caption_width": 0.45,
        "caption_paint": "line_box",
    },
    "right": {
        "caption_align": "right",
        "caption_width": 0.92,
        "caption_paint": "word_box",
        "tilt_deg": -10,
    },
    "neon": {
        "stroke_px": 12,
        "glow_px": 32,
        "caption_paint": "highlight",
        "caption_motion": "blur_in",
    },
    "icon": {
        "emoji_position": "below",
        "caption_y": 0.86,
        "caption_px": 100,
        "caption_paint": "highlight",
    },
    "headline": {
        "layers": [
            {
                "role": "title",
                "y": 0.1,
                "size": 140,
                "family": "serif",
                "track_em": 0.1,
            },
            {"role": "kicker", "y": 0.19, "size": 58},
        ],
        "caption_paint": "white_box",
    },
    "crowded": {
        "layers": [
            {"role": "title", "y": 0.58, "size": 120},
            {"role": "kicker", "y": 0.48, "size": 60},
        ],
        "caption_y": 0.62,
        "emoji_position": "above",
        "caption_motion": "spring_pop",
        "caption_px": 96,
        "caption_paint": "black_box",
    },
}

CHECK = """([fill,t,slots])=>{
 window.setData(fill);
 const svg=window.renderFrame(t);
 const root=document.querySelector('#stage svg');
 const box=root.getBoundingClientRect();
 const rects=Array.from(root.querySelectorAll('text')).map(el=>{
   const r=el.getBoundingClientRect();
   return {role:el.dataset.slot || (el.closest('[data-emoji]')?'icon':'caption'),
     l:r.left-box.left,r:r.right-box.left,t:r.top-box.top,b:r.bottom-box.top};
 });
 const issues=new Set();
 if (/NaN|Infinity/.test(svg)) issues.add('invalid_number');
 if (!rects.some(r=>r.role==='caption')) issues.add('no_text');
 for (const plate of root.querySelectorAll('g > rect')) {
   const r=plate.getBoundingClientRect();
   for (const word of plate.parentNode.querySelectorAll(':scope > text')) {
     const b=word.getBoundingClientRect();
     const x=(b.left+b.right)/2, y=(b.top+b.bottom)/2;
     if (x>=r.left && x<=r.right && y>=r.top && y<=r.bottom &&
         getComputedStyle(word).fill===getComputedStyle(plate).fill) issues.add('invisible:ink');
   }
 }
 const moment=window.ACTemplate.momentAt(fill,t);
 if (moment && moment.emoji && !rects.some(r=>r.role==='icon')) issues.add('missing:icon');
 for (const slot of slots) {
   const expected=slot.role==='title'?fill.title_lines.length:1;
   if (rects.filter(r=>r.role===slot.role).length!==expected) issues.add('missing:'+slot.role);
 }
 for (const a of rects) {
   if(a.l < -1 || a.r > box.width+1 || a.t < -1 || a.b > box.height+1) issues.add('bounds:'+a.role);
   for (const b of rects) {
     if (a.role>=b.role) continue;
     const w=Math.min(a.r,b.r)-Math.max(a.l,b.l), h=Math.min(a.b,b.b)-Math.max(a.t,b.t);
     if(w>0 && h>0 && w*h>.15*Math.min((a.r-a.l)*(a.b-a.t),(b.r-b.l)*(b.b-b.t)))
       issues.add('overlap:'+a.role+'/'+b.role);
   }
 }
 return Array.from(issues).sort();
}"""


def run(page, root):
    for key, settings in STYLES.items():
        tid = "probe_" + key
        dest = cloner.synthesize_template_dir(
            tid, cloner.StyleBlueprint(**settings), root / tid
        )
        page.goto((dest / "index.html").as_uri())
        page.evaluate("async()=>{await document.fonts.ready}")
        for name, (lang, text) in TEXTS.items():
            end = 0.15 if name == "short" else 4
            pkg = Packaging(
                version=2,
                template="editorial",
                audience_language=lang,
                source_language=lang,
                title_lines=["The art of learning", "从细节开始"],
                kicker="STUDIO 09",
                cues=[
                    PackagingCue(
                        start=0,
                        end=end,
                        text=text,
                        emoji="🎧" if settings.get("emoji_position") else None,
                    )
                ],
            )
            fill = overlay_fill.build_fill(pkg, end, template=tid)
            for aspect, w, h in (("portrait", 1080, 1920), ("landscape", 1920, 1080)):
                page.set_viewport_size({"width": w, "height": h})
                fill.update(aspect=aspect, canvas={"width": w, "height": h})
                moments = fill["moments"]
                flags = set()
                evidence = []
                if not moments:
                    flags.add("no_moments")
                for m in moments:
                    for frac in (0.02, 0.25, 0.75, 0.97):
                        t = m["t0"] + (m["t1"] - m["t0"]) * frac
                        risks = page.evaluate(
                            CHECK, [fill, t, settings.get("layers", [])]
                        )
                        flags.update(risks)
                        evidence.append([round(t, 4), risks])
                yield {
                    "style": key,
                    "input": name,
                    "lang": lang,
                    "aspect": aspect,
                    "flags": sorted(flags),
                    "frames": evidence,
                }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--channel", default="chrome")
    args = parser.parse_args()
    with (
        tempfile.TemporaryDirectory() as tmp,
        registry.override_user_templates_root(Path(tmp)),
        sync_playwright() as engine,
    ):
        browser = engine.chromium.launch(channel=args.channel)
        page = browser.new_page()
        page.route(
            "**/*",
            lambda r: r.continue_() if r.request.url.startswith("file:") else r.abort(),
        )
        rows = list(run(page, Path(tmp)))
        browser.close()
    args.output.write_text(json.dumps(rows, indent=2))
    failed = sum(bool(r["flags"]) for r in rows)
    print(len(rows), failed)
    return int(failed > 0)


if __name__ == "__main__":
    raise SystemExit(main())
