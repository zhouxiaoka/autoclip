"""Offline replay of six-frame clone observations through the exported HTML template."""

import argparse
import hashlib
import json
import re
import tempfile
from pathlib import Path
from statistics import median

import cv2
import numpy as np
from playwright.sync_api import sync_playwright

from backend.services.studio.templates import cloner


def line_score(frame, box, alpha):
    """Fixed-scale edge correlation near an observed line, allowing translation only."""
    if len(box) != 4 or not all(
        type(x) in (float, int) and 0 <= x <= 1000 for x in box
    ):
        return None
    left, top, right, bottom = box
    if left >= right or top >= bottom:
        return None
    h, w = frame.shape[:2]
    x, y, tw, th = cv2.boundingRect((alpha > 96).astype("uint8"))
    if tw < 4 or th < 3:
        return None
    cx = round((left + right) * w / 2000)
    cy = round((top + bottom) * h / 2000)
    a = max(0, cx - tw // 2 - 12)
    b = max(0, cy - th // 2 - 12)
    region = frame[b : min(h, cy + th // 2 + 13), a : min(w, cx + tw // 2 + 13)]
    if region.shape[0] < th or region.shape[1] < tw:
        return 0.0

    def edges(img):
        return cv2.magnitude(
            cv2.Sobel(img, cv2.CV_32F, 1, 0), cv2.Sobel(img, cv2.CV_32F, 0, 1)
        )

    reference = edges(cv2.cvtColor(region, cv2.COLOR_BGR2GRAY))
    target = edges(alpha)[y : y + th, x : x + tw].copy()
    if target.std() < 1:
        return None
    return round(
        float(cv2.matchTemplate(reference, target, cv2.TM_CCOEFF_NORMED).max()), 4
    )


def render(page, text, mask=False):
    page.evaluate(
        """text=>{
      window.setData({audience_language:'en',aspect:innerWidth>innerHeight?'landscape':'portrait',
        moments:[{t0:0,t1:2,zh:[{s:text}]}]});
      window.renderFrame(.8);
    }""",
        text,
    )
    if mask:
        page.evaluate("""()=>{
              const svg=document.querySelector('svg');
              svg.querySelectorAll('rect,path,image,filter,use').forEach(n=>n.remove());
              svg.querySelectorAll('text').forEach(n=>{n.style.filter='none';n.style.stroke='none';n.style.fill='white'});
            }""")
    # A new viewport or a CJK fallback can trigger a second asynchronous
    # font load after navigation. Wait for layout before sampling pixels.
    page.evaluate("""async () => {
        document.querySelector('svg').getBoundingClientRect();
        await document.fonts.ready;
        await new Promise(done => requestAnimationFrame(() => requestAnimationFrame(done)));
    }""")
    return cv2.imdecode(
        np.frombuffer(page.screenshot(omit_background=True), np.uint8),
        cv2.IMREAD_UNCHANGED,
    )


def replay(folder, page, out):
    files = [folder / f"frame_{i:02d}.jpg" for i in range(1, 7)]
    source = folder / "response.json"
    fingerprint = hashlib.sha256()
    for file in [source, *files]:
        fingerprint.update(hashlib.sha256(file.read_bytes()).digest())
    raw = json.loads(source.read_text())
    bp = cloner.infer_blueprint(frames=files, vision_caller=lambda _: raw)
    spec = bp.resolved_caption_spec()
    out.mkdir(parents=True, exist_ok=True)
    lines = []
    with tempfile.TemporaryDirectory() as tmp:
        dest = cloner.synthesize_template_dir("bench", bp, Path(tmp) / "bench")
        page.goto((dest / "index.html").as_uri())
        page.evaluate("""async () => {
            await Promise.all(Array.from(document.fonts, face => face.load()));
            await document.fonts.ready;
        }""")
        page.add_style_tag(
            content="html,body,#stage{background:transparent!important} svg{width:100vw;height:100vh}"
        )
        for entry in (raw.get("letter_samples") or [])[:6]:
            if not isinstance(entry, dict):
                continue
            index = entry.get("frame")
            text = entry.get("line")
            if (
                type(index) != int
                or index not in range(1, 7)
                or not isinstance(text, str)
                or not 1 <= len(text) <= 64
            ):
                continue
            frame = cv2.imread(str(files[index - 1]))
            w, h = (360, 640) if frame.shape[0] > frame.shape[1] else (640, 360)
            page.set_viewport_size({"width": w, "height": h})
            # Use the generated SVG at its native resolution. Scale only the viewport.
            img = render(page, text, mask=True)
            score = None
            box = entry.get("box")
            if img.shape[2] == 4 and isinstance(box, list):
                score = line_score(cv2.resize(frame, (w, h)), box, img[:, :, 3])
            lines.append({"frame": index, "score": score})
        page.set_viewport_size({"width": 360, "height": 640})
        transfer = render(
            page,
            "找到真正的重点"
            if bp.caption_script == "cjk"
            else "Make every second count",
        )
        if not cv2.imwrite(str(out / "transfer.png"), transfer):
            raise OSError("capture failed")
    scores = [x["score"] for x in lines if x["score"] is not None]
    return {
        "input_sha256": fingerprint.hexdigest(),
        "face": spec.font.family,
        "size": spec.font.size_px,
        "weight": spec.font.weight,
        "matched": bp.matched_frames,
        "fit": bp.fit_error,
        "lines": lines,
        "edge_median": median(scores) if scores else None,
    }


def verify_groups(cases, groups):
    """Do not count familiar creators, reposts or reused edits as unseen cases."""
    if set(groups) != set(cases):
        raise ValueError("Every case needs a group record")
    assigned = {}
    for key, split in cases.items():
        row = groups[key]
        for field in ("creator", "source", "edit_family"):
            value = row.get(field)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{key} lacks {field}")
            group = field, value.strip().casefold()
            if assigned.setdefault(group, split) != split:
                raise ValueError(f"{key} shares {field} across splits")
        if split == "holdout" and row.get("used_for_tuning") is not False:
            raise ValueError(f"{key} is not an untouched holdout")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("corpus", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--channel", default="chrome")
    parser.add_argument("--groups", type=Path, help="JSON keyed by case with creator, source, edit_family and used_for_tuning")
    args = parser.parse_args()
    cases = json.loads((args.corpus / "split.json").read_text())
    if args.groups:
        groups = json.loads(args.groups.read_text())
        verify_groups(cases, groups)
    elif "holdout" in cases.values():
        print("WARNING: unverified creator overlap; treat as replay only", flush=True)
    args.output.mkdir(parents=True, exist_ok=False)
    if args.groups:
        (args.output / "groups.json").write_text(json.dumps(groups, sort_keys=True, indent=2))
    failed = 0
    with sync_playwright() as engine:
        browser = engine.chromium.launch(channel=args.channel)
        page = browser.new_page()
        page.route(
            "**/*",
            lambda r: r.continue_() if r.request.url.startswith("file:") else r.abort(),
        )
        for key, split in cases.items():
            if not re.fullmatch("[a-zA-Z0-9_-]+", key) or split not in (
                "dev",
                "holdout",
                "control",
            ):
                raise ValueError("invalid case or split")
            out = args.output / key
            try:
                result = replay(args.corpus / key, page, out)
            except Exception as exc:  # noqa: BLE001 - record the failed case and exit nonzero after replay
                result = {"error": type(exc).__name__}
                failed += 1
            out.mkdir(exist_ok=True)
            (out / "metrics.json").write_text(
                json.dumps(dict(split=split, **result), indent=2)
            )
            print(key, result.get("error", result.get("edge_median")), flush=True)
        browser.close()
    return int(failed > 0)


if __name__ == "__main__":
    raise SystemExit(main())
