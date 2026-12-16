"""Turn repeated subtitle observations into transferable caption properties."""

from colorsys import rgb_to_hsv
from statistics import median

from PIL import Image, ImageColor, ImageFilter

from .font_fit import detect_script


def _hue(rgb):
    return rgb_to_hsv(*rgb)[0] * 360


def _distance(a, b):
    return abs((a - b + 180) % 360 - 180)


def _accent(path, box):
    if (
        not isinstance(box, list)
        or len(box) != 4
        or not all(type(x) in (int, float) and 0 <= x <= 1000 for x in box)
    ):
        return None
    with Image.open(path) as frame:
        frame.thumbnail((640, 640))
        x, y, right, bottom = [round(n * d / 1000) for n, d in zip(box, frame.size * 2)]
        if right - x < 12 or bottom - y < 5:
            return None
        crop = frame.crop((x, y, right, bottom)).convert("RGB")
    # Only saturated ink next to a dark contour. Ignore small isolated stickers.
    dark = crop.convert("L").filter(ImageFilter.MinFilter(5))
    pixels = [
        (i % crop.width, rgb)
        for i, (rgb, low) in enumerate(zip(crop.getdata(), dark.getdata()))
        if low < 85 and max(rgb) >= 205 and max(rgb) - min(rgb) >= 125
    ]
    if len(pixels) < max(16, crop.width * crop.height * 0.012):
        return None
    if len({x for x, _ in pixels}) < crop.width * 0.14:
        return None
    return tuple(round(median(channel)) for channel in zip(*(p for _, p in pixels)))


def accent_cycle(frames, samples, primary):
    groups, order, seen = [], [], set()
    for item in samples:
        index, text = item.get("frame"), item.get("line")
        if type(index) is not int or not 1 <= index <= len(frames):
            continue
        if not isinstance(text, str) or not text.strip() or text in seen:
            continue
        seen.add(text)
        rgb = _accent(frames[index - 1], item.get("box"))
        if not rgb:
            continue
        group = next((g for g in groups if _distance(_hue(g[0]), _hue(rgb)) < 26), None)
        if group is None:
            group = []
            groups.append(group)
        group.append(rgb)
        order.append(groups.index(group))
    if (
        len(groups) < 2
        or _distance(_hue(groups[0][0]), _hue(ImageColor.getrgb(primary))) > 32
    ):
        return []
    # Sparse stills establish change order, not precise hold lengths.
    cycle = []
    for i in order:
        if len(groups[i]) >= 2 and (not cycle or cycle[-1] != i):
            cycle.append(i)
    if len(cycle) < 3 or cycle[0] != cycle[-1]:
        return []
    colors = ["#" + "".join(f"{round(median(c)):02X}" for c in zip(*g)) for g in groups]
    colors[0] = primary
    return [colors[i] for i in cycle[:-1]]


def enrich(spec, bp, frames, samples, weight, rhythm, sheet):
    samples = (
        sorted(
            [
                s
                for s in samples[:6]
                if isinstance(s, dict)
                and type(s.get("frame")) is int
                and 1 <= s["frame"] <= len(frames)
            ],
            key=lambda s: s["frame"],
        )
        if isinstance(samples, list)
        else []
    )
    data = spec.model_dump()
    if spec.motion.emphasis_mode == "word_color":
        data["fill"]["accent_cycle"] = accent_cycle(
            frames, samples, spec.fill.accent_color
        )
        data["fill"]["follow_row"] = (
            changes_row(sheet, frames[0], data["fill"]["accent_cycle"], bp.caption_y)
            if frames
            else False
        )
    lines = {
        s["line"]
        for s in samples
        if isinstance(s.get("line"), str) and detect_script([s["line"]]) != "latin"
    }
    if lines:
        data["font"]["script"] = detect_script(list(lines))
    if len(lines) >= 2 and not spec.font.family:
        w = weight if weight in (500, 700, 900) and type(weight) is int else 700
        family = "serif" if bp.font_style == "serif" else "sans"
        data["font"].update(family=f"noto{family}sc{w}", weight=w)
    if (
        isinstance(rhythm, dict)
        and type(rhythm.get("transitions")) is int
        and 2 <= rhythm["transitions"] <= 59
    ):
        for name, lo, hi in (
            ("word_pop_ms", 100, 400),
            ("emoji_delay_ms", 0, 600),
            ("emoji_pop_ms", 100, 400),
            ("tilt_delta_deg", -8, 8),
        ):
            value = rhythm.get(name)
            if type(value) in (int, float) and lo <= value <= hi:
                data["motion"][name] = round(value)
        data["motion"].update(temporal_profile(rhythm))
    return type(spec).model_validate(data)


def changes_row(sheet, frame, palette, anchor):
    """Require two stable color runs AND unchanged letter positions across the switch."""
    from io import BytesIO

    if not sheet or len(palette) != 2:
        return False
    with Image.open(frame) as original:
        ratio = 240 / max(original.size)
        w, h = round(original.width * ratio), round(original.height * ratio)
    colors = [ImageColor.getrgb(c) for c in palette]
    if max(abs(a - b) for a, b in zip(*colors)) < 150:
        return False
    previous = None
    with Image.open(BytesIO(sheet)) as image:
        cols = image.width // 240
        for i in range(cols * (image.height // 240)):
            x = i % cols * 240 + 120
            y = i // cols * 240 + 120 + round(h * (anchor - 0.5))
            tile = image.crop(
                (
                    x - int(0.45 * w),
                    y - int(0.10 * h),
                    x + int(0.45 * w),
                    y + int(0.10 * h),
                )
            )
            groups = [[], []]
            bright = set()
            for j, pixel in enumerate(tile.getdata()):
                if max(pixel) < 180:
                    continue
                for k, color in enumerate(colors):
                    if max(abs(a - b) for a, b in zip(color, pixel)) < 75:
                        groups[k].append(j // tile.width)
                if sum(pixel) > 450 or max(pixel) > 235:
                    bright.add(j)
            key = int(len(groups[1]) > len(groups[0]))
            if len(groups[key]) < max(24, 3 * len(groups[1 - key])):
                previous = None
                continue
            row = median(groups[key])
            if previous and previous[0] == key:
                count = previous[1] + 1
                if count == 2 and previous[4]:
                    return True
                swapped = False
            else:
                count = 1
                swapped = (
                    previous
                    and previous[1] >= 2
                    and row - previous[2] > h * 0.025
                    and len(bright & previous[3]) > 0.5 * len(bright | previous[3])
                )
            previous = key, count, row, bright, bool(swapped)
    return False


def _heading_plate(layer, frames):
    """A repeated flat swatch around dark type, bounded vertically by a different picture."""
    hits = []
    for frame in frames[:5]:
        with Image.open(frame) as im:
            im.thumbnail((540, 540))
            w, h = im.size
            y = round(layer.y*h)
            half = max(3, round(layer.size*min(w,h)/1080))
            width = round(w*min(layer.width, .62))
            x = round(w*.5-width/2) if layer.align == "center" else (
                round(w*.08) if layer.align == "left" else round(w*.92-width))
            rgb = im.convert("RGB")
            crop = rgb.crop((x, max(0,y-half), x+width, min(h,y+half)))
            if crop.width < 2 or crop.height < 2:
                continue
            palette = crop.quantize(colors=6, dither=Image.Dither.NONE)
            _, key = max(palette.getcolors())
            color = tuple(palette.getpalette()[3*key:3*key+3])
            if sum(a*b for a,b in zip(color, (.213,.715,.072))) < 160:
                continue
            def coverage(region, target):
                pixels = region.getdata()
                return sum(max(abs(c-t) for c,t in zip(px,target)) < 38 for px in pixels)/max(1,len(pixels))
            if coverage(crop,color) < .39 or coverage(crop,ImageColor.getrgb(layer.color)) < .025:
                continue
            borders = [rgb.crop((x,k,x+width,k+2)) for k in (y-3*half,y+3*half) if 0 <= k < h-1]
            if len(borders) == 2 and all(coverage(b,color) < .3 for b in borders):
                hits.append(color)
    for color in hits:
        similar = [c for c in hits if max(abs(a-b) for a,b in zip(c,color)) < 30]
        if len(similar) >= 2:
            return "#" + "".join(f"{round(median(ch)):02X}" for ch in zip(*similar))
    return None


def heading_outline(layer, frames):
    """Detect repeated white rims on dark headings, excluding bright flat backgrounds."""
    if max(ImageColor.getrgb(layer.color)) > 64 or layer.stroke_px or layer.plate:
        return layer
    plate = _heading_plate(layer, frames)
    if plate:
        return layer.model_copy(update={"plate": plate})
    hits = 0
    for frame in frames[:5]:
        with Image.open(frame) as im:
            im.thumbnail((640, 640))
            w, h = im.size
            y = round(h * layer.y)
            half = round(layer.size * min(w, h) / 1080)
            crop = im.convert("L").crop((0, max(0, y - half), w, min(h, y + half)))
        pixels = crop.tobytes()
        if pixels.count(255) > len(pixels) * 0.6:
            continue
        nearby = crop.filter(ImageFilter.MaxFilter(5)).tobytes()
        if sum(a < 60 and b > 220 for a, b in zip(pixels, nearby)) > 0.015 * len(
            pixels
        ):
            hits += 1
    return (
        layer.model_copy(update={"stroke_px": min(10, round(layer.size * 0.06))})
        if hits >= 3
        else layer
    )


def _events(items, first, last, minimum, maximum):
    """Reject repeats, implausible durations and model-provided out-of-range indices."""
    if not isinstance(items, list):
        return []
    result = []
    end = -1
    for item in items[:60]:
        if not isinstance(item, dict):
            continue
        a, b = item.get(first), item.get(last)
        if (
            type(a) is int
            and type(b) is int
            and end < a <= b < 60
            and minimum <= b - a <= maximum
        ):
            result.append((b - a, item))
            end = b
    return result


def type_events(rhythm):
    """Accept bounded events only. A title still present at the end is censored."""
    data = {}
    if not isinstance(rhythm, dict):
        return data
    for role in ("heading", "kicker"):
        window = rhythm.get(role + "_window")
        if (isinstance(window, list) and len(window) == 2
                and all(type(x) is int for x in window)):
            first, last = window
            if 0 <= first <= last - 5 and last <= 55:
                data[role + "_ms"] = (100 * first, 100 * (last + 1))
    frames = rhythm.get("focus_frames")
    if isinstance(frames, list) and len({x for x in frames if type(x) is int and 1 <= x <= 5}) >= 2:
        family = rhythm.get("focus_font")
        if family in ("sans", "mono", "serif"):
            data["focus_font"] = family
        weight = rhythm.get("focus_weight")
        if type(weight) is int and 100 <= weight <= 900:
            data["focus_weight"] = weight
        if type(rhythm.get("focus_italic")) is bool:
            data["focus_italic"] = rhythm["focus_italic"]
        pops = _events(rhythm.get("focus_pops"), "start", "settled", 1, 4)
        durations = [duration for duration, _ in pops]
        if len(durations) >= 2 and max(durations) - min(durations) <= 1:
            data["focus_pop_ms"] = round(100 * median(durations))
    return data


def temporal_profile(rhythm):
    """Summarize relative times, never transfer reference timestamps to target speech."""
    profile = {}
    if "pops" in rhythm:
        pops = _events(rhythm["pops"], "start", "settled", 1, 4)
        durations = [d for d, _ in pops]
        profile["word_pop_ms"] = 0
        if len(durations) >= 2 and max(durations) - min(durations) <= 1:
            profile["word_pop_ms"] = round(median(durations) * 100)
    if "icons" in rhythm:
        icons = _events(rhythm["icons"], "line", "onset", 0, 6)
        icons = [(d, i) for d, i in icons if i.get("side") in ("above", "below")]
        profile.update(emoji_delay_ms=0)
        if len(icons) < 2:
            profile["emoji_pop_ms"] = 0
            return profile
        delays = [d for d, _ in icons]
        if max(delays) - min(delays) <= 1:
            profile["emoji_delay_ms"] = round(median(delays) * 100)
        heights = [i.get("height") for _, i in icons]
        heights = [h for h in heights if type(h) in (float, int) and 0.025 <= h <= 0.15]
        if len(heights) >= 2 and max(heights) <= min(heights) * 1.6:
            profile["emoji_height"] = round(median(heights), 3)
        sides = [i["side"] for _, i in icons]
        for period in range(1, min(4, len(sides) // 2) + 1):
            if all(s == sides[i % period] for i, s in enumerate(sides)):
                profile["emoji_sides"] = sides[:period]
                break
    return profile


def recurring_heading(layer, frames):
    """Vivid title ink must recur, even if a single inset looks like a nameplate."""
    color = ImageColor.getrgb(layer.color)
    if max(color) - min(color) < 95 or len(frames) < 3:
        return True
    hits = 0
    for frame in frames[:5]:
        with Image.open(frame) as source:
            source.thumbnail((480, 480))
            w, h = source.size
            y = round(h * layer.y)
            half = max(4, round(layer.size * min(w, h) / 1080))
            pixels = source.convert("RGB").crop(
                (0, max(0, y - half), w, min(h, y + half))
            )
        columns = {
            j % w
            for j, p in enumerate(pixels.getdata())
            if max(abs(a - b) for a, b in zip(p, color)) < 65
        }
        if len(columns) >= w * layer.width * 0.1:
            hits += 1
    return hits >= 2


def card_run(layer, accent, sheet, aspect):
    """Verify the accent as a flat title card on the existing 10 Hz timing sheet.

    Reject dark scenery and blank backgrounds. Require a contrasting foreground,
    a bounded strip, and multiple adjacent samples. Do not invent an end at 6 s.
    """
    import io

    from backend.core.optional_deps import safe_import_optional
    np = safe_import_optional("numpy", reason="cloner_rhythm_heading_window")
    if np is None:
        return None

    if not sheet or aspect >= 1 or aspect < 0.3:
        return None
    with Image.open(io.BytesIO(sheet)) as image:
        if image.size != (2400, 1440):
            return None
        w = round(240 * aspect)
        mid = round(240 * layer.y)
        half = max(8, round(layer.size * w / 1080 * 1.45))
        if mid < half + 6 or mid + half + 6 >= 240:
            return None
        tiles = np.asarray(image.convert("RGB")).reshape(6, 240, 10, 240, 3)
        x = (240 - w) // 2
        pad = round(0.10 * w)
        region = tiles[
            :, mid - half - 6 : mid + half + 6, :, x + pad : x + w - pad
        ].transpose(0, 2, 1, 3, 4)
        area = region.reshape(60, 2 * half + 12, w - 2 * pad, 3).astype("int16")
    color = layer.plate or accent
    rgb = np.array(ImageColor.getrgb(color))
    vivid = int(rgb.max() - rgb.min()) > 90
    if not vivid and 32 < rgb.mean() < 224:
        return None
    similar = np.max(np.abs(area - rgb), axis=3) < (64 if vivid else 34)
    stripes = similar.mean(axis=2)
    inside = stripes[:, 6:-6]
    coverage = inside.mean(axis=1)
    edge = np.minimum(stripes[:, :4].mean(axis=1), stripes[:, -4:].mean(axis=1))
    light = area[:, 6:-6].mean(axis=3)
    ink = (light < 115 if rgb.mean() > 145 else light > 175).mean(axis=(1, 2))
    bounded = (coverage - edge > 0.13) | (
        vivid & (inside.max(axis=1) - inside.min(axis=1) > 0.48)
    )
    support = (
        (coverage > (0.2 if vivid else 0.28))
        & (ink > 0.01)
        & (inside.max(axis=1) > 0.48)
        & bounded
    )
    runs = []
    for i, hit in enumerate(support):
        if hit:
            if runs and i - runs[-1][1] <= 2:
                runs[-1][1] = i
            else:
                runs.append([i, i])
    if not runs:
        return None
    a, b = max(runs, key=lambda pair: pair[1] - pair[0])
    if b - a < 7 or support[a : b + 1].mean() < 0.8:
        return None
    window = (
        (a * 100, (b + 1) * 100)
        if b <= 55 and not support[b + 1 :].any() and not support[:a].any()
        else None
    )
    return color, window
