"""Trusted local HTML/GSAP renderer. Only validated node data crosses the browser boundary."""

import base64
import io
from contextlib import contextmanager
from pathlib import Path

from PIL import Image

from backend.services.studio.automotion.free_scene import checked_tree

HTML = """<!doctype html><meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; img-src blob:; script-src 'nonce-runtime'; base-uri 'none'"><style>body{margin:0}</style><svg width="720" height="1280" xmlns="http://www.w3.org/2000/svg"></svg>"""
BUILD = """({tree,moves,initial})=>{
 const stage=document.querySelector('svg'), ids=new Map();
 stage.replaceChildren();
 const build=(d,parent)=>{
    const el=document.createElementNS(stage.namespaceURI,d.tag);
    for(const [k,v] of Object.entries(d.attrs))el.setAttribute(k,v);
    if(d.tag==='text'){el.textContent=d.text;el.setAttribute('font-family','Arial, sans-serif')}
    if(d.attrs.id) ids.set(d.attrs.id,el);
    parent.appendChild(el);
    d.children.forEach(child=>build(child,el));
 };
 build(tree,stage);
 if(window.sceneTimeline)window.sceneTimeline.kill();
 const tl=window.sceneTimeline=gsap.timeline({paused:true});
 for(const [id,state] of Object.entries(initial))gsap.set(ids.get(id),{...state,transformOrigin:"50% 50%"});
 for(const {id,at,...props} of moves){
    const target=ids.get(id);
    tl.to(target,{...props,transformOrigin:'50% 50%',lazy:false},at)
 }
}"""
FRAME = """async ([t,alpha])=>{
 const svg=document.querySelector('svg');
 window.sceneTimeline.time(t,false);
 const url=URL.createObjectURL(new Blob([new XMLSerializer().serializeToString(svg)],{type:'image/svg+xml'}));
 try{
    const img=new Image();img.src=url;await img.decode();
    const c=document.createElement('canvas');c.width=720;c.height=1280;
    const ctx=c.getContext('2d');ctx.globalAlpha=alpha;ctx.drawImage(img,0,0);
    return c.toDataURL().split(',')[1];
 }finally{URL.revokeObjectURL(url)}
}"""


@contextmanager
def overlay(film):
    if not film.events:
        yield lambda t: None
        return
    from backend.core.optional_deps import safe_import_optional

    sync_playwright = safe_import_optional(
        "playwright.sync_api", attr="sync_playwright", reason="AutoMotion overlay"
    )
    if sync_playwright is None:
        raise ImportError("AutoMotion overlay requires Playwright")

    sdk = Path(__file__).resolve().parents[3] / "assets/automotion_sdk/gsap.min.js"
    with sync_playwright() as api:
        browser = api.chromium.launch(channel="chrome", chromium_sandbox=True)
        try:
            page = browser.new_page(
                offline=True,
                service_workers="block",
                viewport={"width": 720, "height": 1280},
            )
            page.route("**/*", lambda route: route.abort())
            page.set_content(HTML)
            page.evaluate(
                "(code)=>{const s=document.createElement('script');s.nonce='runtime';s.textContent=code;document.head.appendChild(s)}",
                sdk.read_text(encoding="utf8"),
            )
            current = None

            def draw(t):
                nonlocal current
                e = next((e for e in film.events if e.start <= t < e.end), None)
                if e is None:
                    return None
                if current is not e:
                    tree, _ = checked_tree(e.svg, takeover=e.takeover)
                    page.evaluate(
                        BUILD,
                        {
                            "tree": tree,
                            "initial": getattr(e, "initial", {}),
                            "moves": [m.model_dump(exclude_none=True) for m in e.moves],
                        },
                    )
                    current = e
                data = page.evaluate(
                    FRAME,
                    [
                        t - e.start,
                        1
                        if e.macro
                        else min(
                            1,
                            1 if getattr(e, "linked", False) else (t - e.start) / 0.18,
                            1
                            if getattr(e, "continuing", False)
                            else (e.end - t) / 0.18,
                        ),
                    ],
                )
                image = Image.open(io.BytesIO(base64.b64decode(data))).convert("RGBA")
                if e.macro:
                    from .texture import finish

                    return finish(image, t - e.start, e.end - e.start)
                return image

            yield draw
        finally:
            browser.close()
