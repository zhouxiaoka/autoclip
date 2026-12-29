"""Shot cut detection, frame extraction, and YuNet ONNX face/mouth observation."""
from __future__ import annotations

import statistics
import subprocess
from pathlib import Path
from typing import Any

from backend.services.studio.framing_parts.geometry import (
    crop_x_for_center,
    segment_track,
)
from backend.utils.ffmpeg_utils import get_ffmpeg_path

CUT_THRESHOLD = 0.20
MIN_SHOT = 0.4
MAX_SHOTS = 120
CUT_MARGIN = 0.3
LONG_SHOT = 6.0
PAIR_GAP = 0.25
FRAME_WIDTH = 480
MOTION_THRESHOLD = 4.0
MIN_FACE = 0.035
NOSE_OUTSIDE = 0.09
NOSE_OPEN = 0.13
OPEN_EYE = 0.30
FRONTAL_EYE_MIN = 0.15
MIN_SCORE = 0.72
TRACK_SCORE = 0.6
WIDE_SCORE = 0.45
PERSON_MIN = 0.02
SAMPLE_INTERVAL = 1.0
TAIL_SHOT = 0.15
DISSOLVE_STEP = 0.25
DISSOLVE_WINDOW = 1.0
DISSOLVE_DRIFT = 0.22
MAX_FACE = 0.55
EDGE_FACE = 0.22


def _framing():
    from backend.services.studio import framing

    return framing


def _hard_cuts(video: Path, start: float, length: float) -> list[float]:
    """Hard cuts inside [start, start+length) as seconds relative to `start`."""
    from backend.services import render_limits

    f = _framing()
    # For long clips (>=20s), sample at 4fps before scene-change detection to cut
    # CPU decode load ~7.5x on low-end Windows CPUs and avoid 120s auto-frame timeouts;
    # keep full-framerate exact timestamps on short clips (<20s).
    fps_prefix = "fps=4," if length >= 20.0 else ""
    cmd = [get_ffmpeg_path(), "-v", "info", "-nostats", *render_limits.input_args(), "-ss", f"{start:.3f}", "-t", f"{length:.3f}", "-i", str(video),
           "-an", "-vf", f"{fps_prefix}scale=320:-2,select='gt(scene,{CUT_THRESHOLD})',showinfo", *render_limits.output_args(), "-f", "null", "-"]
    cmd, priority = render_limits.low_priority(cmd)
    try:
        proc = f.subprocess.run(
            cmd, stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=max(60, length * 4), check=False, **priority,
        )
    except subprocess.TimeoutExpired:
        return []
    cuts = []
    for line in (proc.stderr or "").splitlines():
        if "pts_time:" not in line:
            continue
        try:
            cuts.append(float(line.split("pts_time:")[1].split()[0]))
        except (IndexError, ValueError):
            continue
    return cuts


def _pixel_distance(left, right) -> float:
    """Mean absolute difference of two gray frames, 0 for a match and 1 for a full invert."""
    from backend.core.optional_deps import safe_import_optional

    np = safe_import_optional("numpy", reason="dissolve_pixel_distance")
    if np is None:
        return 0.0
    before = np.asarray(left)
    after = np.asarray(right)
    if before.shape != after.shape or before.size == 0:
        return 0.0
    return float(np.abs(before.astype(np.int16) - after.astype(np.int16)).mean()) / 255.0


def dissolve_times(frames: list, times: list[float]) -> list[float]:
    """Ends of gradual transitions. A single hard jump is left to the scene detector.

    `times` are seconds on the same clock as `frames`. A window whose picture drifts into a
    different frame, without one step doing all of the change, is a crossfade. Histogram
    distance is not used: a flat wall sits on a bin edge and a small fade looks like a cut.
    """
    marks = []
    for index, end in enumerate(times):
        start_index = index
        while start_index > 0 and end - times[start_index - 1] <= DISSOLVE_WINDOW + 1e-6:
            start_index -= 1
        if end - times[start_index] < 0.6:
            continue
        if _pixel_distance(frames[start_index], frames[index]) < DISSOLVE_DRIFT:
            continue
        steps = [_pixel_distance(frames[i], frames[i + 1]) for i in range(start_index, index)]
        if not steps or max(steps) >= DISSOLVE_DRIFT:
            continue
        if sum(1 for step in steps if step >= 0.05) < 2:
            continue
        marks.append(end)
    kept: list[float] = []
    for mark in marks:
        if kept and mark - kept[-1] < MIN_SHOT:
            kept[-1] = mark
            continue
        kept.append(mark)
    return kept


def _dissolve_cuts(video: Path, start: float, length: float) -> list[float]:
    """Crossfades the hard-cut detector misses, as seconds relative to `start`."""
    if length < 0.8:
        return []
    from backend.core.optional_deps import safe_import_optional
    np = safe_import_optional("numpy", reason="framing_dissolve_cuts")
    if np is None:
        return []
    f = _framing()
    width, height = 96, 54
    rate = f"{1 / DISSOLVE_STEP:.4g}"
    cmd = [get_ffmpeg_path(), "-v", "error", "-ss", f"{start:.3f}", "-t", f"{length:.3f}", "-i", str(video),
           "-an", "-vf", f"fps={rate},scale={width}:{height}", "-f", "rawvideo", "-pix_fmt", "gray", "pipe:1"]
    try:
        proc = f.subprocess.run(cmd, capture_output=True, timeout=max(30, length * 2), check=False)
    except subprocess.TimeoutExpired:
        return []
    raw = proc.stdout or b""
    size = width * height
    count = len(raw) // size
    if proc.returncode != 0 or count < 4:
        return []
    frames = []
    times = []
    for index in range(count):
        frames.append(np.frombuffer(raw, dtype=np.uint8, count=size, offset=index * size).copy())
        times.append(index * DISSOLVE_STEP)
    return dissolve_times(frames, times)


def detect_cuts(video: Path, start: float, length: float) -> list[float]:
    """Hard cuts and crossfades inside [start, start+length), seconds relative to `start`."""
    cuts = _hard_cuts(video, start, length)
    try:
        cuts.extend(_dissolve_cuts(video, start, length))
    except (OSError, ValueError):
        pass
    return sorted(set(round(cut, 2) for cut in cuts))


def split_shots(length: float, cuts: list[float], min_shot: float = MIN_SHOT, max_shots: int = MAX_SHOTS) -> list[tuple[float, float]]:
    """Turn cut times into (start, end) shots; cuts too close together collapse into one shot.

    A final fragment shorter than MIN_SHOT still stands alone when it is at least TAIL_SHOT,
    so a close-up in the last third of a second is not left on the previous crop.
    """
    bounds = [0.0]
    for cut in sorted(cuts):
        if cut - bounds[-1] < min_shot or length - cut < TAIL_SHOT:
            continue
        bounds.append(cut)
    if len(bounds) > max_shots:
        step = len(bounds) / max_shots
        bounds = [bounds[int(i * step)] for i in range(max_shots)]
    return [(bounds[i], bounds[i + 1] if i + 1 < len(bounds) else length) for i in range(len(bounds))]


def sample_offsets(start: float, end: float) -> list[float]:
    """Where to look inside one shot: every SAMPLE_INTERVAL, clear of the cut frames.

    A shot shorter than 0.8 s is one look at its middle, including a final fragment under a second.
    """
    length = end - start
    if length <= 0:
        return [start]
    if length < 0.8:
        return [start + length / 2]
    margin = min(CUT_MARGIN, (length - PAIR_GAP) / 2)
    first, last = start + margin, end - margin - PAIR_GAP
    if last <= first:
        return [(start + end) / 2]
    count = int((last - first) // SAMPLE_INTERVAL) + 1
    if count <= 1:
        return [(first + last) / 2]
    return [first + SAMPLE_INTERVAL * i for i in range(count)]


def _grab_shot(video: Path, abs_start: float, abs_end: float, times: list[float], folder: Path, key: str):
    """Decode one shot once and pair frames for each sample time.

    `times` are absolute seconds. A separate seek per sample is what made framing about
    three times slower on a long source. The fps filter walks forward from a single seek.
    """
    from backend.services import render_limits

    if not times:
        return []
    f = _framing()
    length = max(PAIR_GAP, abs_end - abs_start)
    pattern = folder / f"{key}-%04d.jpg"
    rate = f"{1 / PAIR_GAP:.4g}"
    # The fps filter walks the shot on a PAIR_GAP grid. Only the two grid frames of each
    # sample (and the last few) are scaled and written; select drops the rest.
    wanted_set: set[int] = set()
    for at in times:
        first = max(0, round(max(0.0, at - abs_start) / PAIR_GAP))
        wanted_set.update((first, first + 1))
    # The last grid frames are kept too: a sample past the end of a short shot pairs with
    # whatever frame the shot really ends on, as it did when every grid frame was written.
    tail = max(0, round(length / PAIR_GAP) - 2)
    wanted = sorted(index for index in wanted_set if index < tail)
    pick = "+".join([f"eq(n\\,{index})" for index in wanted] + [f"gte(n\\,{tail})"])
    cmd = [get_ffmpeg_path(), "-v", "error", *render_limits.input_args(),
           "-ss", f"{max(0.0, abs_start):.3f}", "-t", f"{length:.3f}", "-i", str(video),
           "-an", "-vf", f"fps={rate},select={pick},scale={FRAME_WIDTH}:-2",
           # Preserve small eye and nose landmarks used to follow a speaker across the shot.
           "-fps_mode", "passthrough", "-q:v", "2", "-y", str(pattern)]
    cmd, priority = render_limits.low_priority(cmd)
    try:
        f.subprocess.run(cmd, check=True, capture_output=True, timeout=max(30, length * 2), **priority)
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired):
        return [(at, None) for at in times]
    frames: dict[int, Path] = {}
    for path in folder.glob(f"{key}-*.jpg"):
        try:
            written = int(path.stem.rsplit("-", 1)[-1]) - 1
        except ValueError:
            continue
        # Files are numbered in output order: the wanted grid frames, then the tail from `tail` on.
        if written < 0:
            continue
        frames[wanted[written] if written < len(wanted) else tail + written - len(wanted)] = path
    if not frames:
        return [(at, None) for at in times]
    paired = []
    for at in times:
        rel = max(0.0, at - abs_start)
        index = min(frames, key=lambda i: abs(i * PAIR_GAP - rel))
        first = frames[index]
        second = frames.get(index + 1, first)
        paired.append((at, (first, second)))
    return paired


def _model_bytes() -> bytes:
    """Read YuNet ONNX weights via Python's Unicode-safe Path API, cached by stat signature."""
    f = _framing()
    stat = f.MODEL.stat()
    sig = (str(f.MODEL), stat.st_mtime_ns, stat.st_size)
    cached = f._model_bytes_cache
    if cached is not None and cached[0] == sig:
        return cached[1]
    data = f.MODEL.read_bytes()
    f._model_bytes_cache = (sig, data)
    return data


def create_detector(cv2: Any, width: int, height: int, score: float = TRACK_SCORE) -> Any:
    """Create a YuNet detector from in-memory ONNX bytes.

    OpenCV's C++ file-path loader opens paths with the narrow ANSI codepage on Windows,
    so `FaceDetectorYN.create(str(MODEL), ...)` raises `cv2.error` when the install path
    contains non-ASCII characters (PYTHON-FASTAPI-68). Loading bytes through Python avoids
    C++ path encoding altogether.
    """
    f = _framing()
    model_bytes = _model_bytes()
    try:
        return cv2.FaceDetectorYN.create(
            "onnx", model_bytes, b"", (width, height),
            score_threshold=float(score), nms_threshold=0.3, top_k=50,
        )
    except TypeError:
        return cv2.FaceDetectorYN.create(
            str(f.MODEL), "", (width, height),
            score_threshold=float(score), nms_threshold=0.3, top_k=50,
        )


def _detector(cv2: Any, width: int, height: int, score: float = TRACK_SCORE) -> Any:
    """One YuNet instance per frame size and score floor. Caller holds _detector_lock."""
    f = _framing()
    key = (width, height, round(float(score), 3))
    if key not in f._detectors:
        f._detectors[key] = create_detector(cv2, width, height, score)
    return f._detectors[key]


def is_frontal(face) -> bool:
    """True when YuNet's landmarks read as a face looking at the camera.

    Eye-span alone moves with scale, so a real frontal face can sit anywhere from about 0.22 to
    0.43 of the box. The stable reject is a nose outside the eye span, plus a collapsed eye span
    and a landmark order that is not eyes-then-nose-then-mouth. A turned head or the back of a
    head fails this and must not become a crop centre.
    """
    try:
        width = float(face[2])
        height = float(face[3])
        if width <= 1 or height <= 1:
            return False
        right_x, right_y = float(face[4]), float(face[5])
        left_x, left_y = float(face[6]), float(face[7])
        nose_x, nose_y = float(face[8]), float(face[9])
        mouth_y = (float(face[11]) + float(face[13])) / 2
    except (TypeError, ValueError, IndexError):
        return False
    if len(face) > 14:
        try:
            if float(face[14]) < MIN_SCORE:
                return False
        except (TypeError, ValueError):
            return False
    eye_ratio = abs(left_x - right_x) / width
    if eye_ratio < FRONTAL_EYE_MIN:
        return False
    eye_left, eye_right = (right_x, left_x) if right_x < left_x else (left_x, right_x)
    if nose_x < eye_left:
        outside = eye_left - nose_x
    elif nose_x > eye_right:
        outside = nose_x - eye_right
    else:
        outside = 0.0
    outside_ratio = outside / width
    # 0.082 is a three-quarter face. A turned head with collapsed eyes stays rejected above 0.09.
    if outside_ratio > NOSE_OPEN or (outside_ratio > NOSE_OUTSIDE and eye_ratio < OPEN_EYE):
        return False
    eye_y = (right_y + left_y) / 2
    return eye_y < nose_y < mouth_y + 0.1 * height


def _box_parts(face, frame_w: int) -> tuple[float, float, float] | None:
    try:
        x, box_w = float(face[0]), float(face[2])
        score = float(face[14]) if len(face) > 14 else 1.0
    except (TypeError, ValueError, IndexError):
        return None
    if frame_w <= 0 or box_w <= 0:
        return None
    return score, x, box_w


def _person_box(face, frame_w: int) -> bool:
    """True for anyone in the shot, including a small face a wide view would otherwise drop.

    A large box still needs MIN_SCORE, so a 0.64 back-of-head or an edge-stuck false face does
    not become a person. A small box may sit between WIDE_SCORE and MIN_SCORE.
    """
    parts = _box_parts(face, frame_w)
    if parts is None:
        return False
    score, x, box_w = parts
    norm = box_w / frame_w
    if norm < PERSON_MIN or norm > MAX_FACE:
        return False
    if norm >= 0.08 and score < MIN_SCORE:
        return False
    if score < WIDE_SCORE:
        return False
    return not (box_w >= EDGE_FACE * frame_w and (x <= 1 or x + box_w >= frame_w - 1))


def _reliable_box(face, frame_w: int) -> bool:
    """A box good enough to centre a crop on: close-up score, not huge, not stuck to the edge."""
    parts = _box_parts(face, frame_w)
    if parts is None:
        return False
    score, x, box_w = parts
    if score < MIN_SCORE:
        return False
    if box_w < MIN_FACE * frame_w or box_w > MAX_FACE * frame_w:
        return False
    return not (box_w >= EDGE_FACE * frame_w and (x <= 1 or x + box_w >= frame_w - 1))


def _mouth_motion(cv2, face, grey_a, grey_b, width: int, height: int) -> float:
    if grey_b is None:
        return 0.0
    box_w, box_h = float(face[2]), float(face[3])
    mx1, my1, mx2, my2 = face[10], face[11], face[12], face[13]
    left = int(max(0, min(mx1, mx2) - box_w * .1))
    right = int(min(width, max(mx1, mx2) + box_w * .1))
    top = int(max(0, min(my1, my2) - box_h * .12))
    bottom = int(min(height, max(my1, my2) + box_h * .2))
    if right <= left or bottom <= top:
        return 0.0
    return float(abs(grey_a[top:bottom, left:right].astype("int16") - grey_b[top:bottom, left:right].astype("int16")).mean())


def _read_bgr_image(cv2: Any, path: Path) -> Any:
    """Decode a frame image from bytes so non-ASCII temp paths never hit C++ cv2.imread."""
    try:
        raw = Path(path).read_bytes()
    except OSError:
        return None
    if not raw:
        return None
    if hasattr(cv2, "imdecode"):
        from backend.core.optional_deps import safe_import_optional

        np = safe_import_optional("numpy", reason="framing_imdecode")
        if np is not None:
            return cv2.imdecode(np.frombuffer(raw, dtype=np.uint8), cv2.IMREAD_COLOR)
    return cv2.imread(str(path))


def _frontal_in_pair(face, others, width: int) -> bool:
    if not is_frontal(face):
        return False
    if others is None:
        return True
    x = (float(face[0]) + float(face[2]) / 2) / width
    nearest, best = None, 0.12
    for other in others:
        other_x = (float(other[0]) + float(other[2]) / 2) / width
        dist = abs(other_x - x)
        if dist < best:
            nearest, best = other, dist
    return nearest is None or is_frontal(nearest)


def _observe_pair(pair: tuple[Path, Path]) -> dict[str, list[dict[str, float]]] | None:
    """Frontal and turned faces in one sample, each `{x, w, motion, area}` in frame fractions.

    None when the detector or the frame is missing. An empty detection is a real look with nobody
    in it, which is different from a failed read.
    """
    f = _framing()
    cv2 = f.load_cv2()
    if cv2 is None:
        return None  # broken/missing component: keep the default framing, no Sentry noise
    first = _read_bgr_image(cv2, pair[0])
    second = _read_bgr_image(cv2, pair[1]) if len(pair) > 1 else None
    if first is None or getattr(first, "size", 1) == 0:
        return None
    height, width = first.shape[:2]
    if width <= 0 or height <= 0:
        return None

    def _score_of(face) -> float:
        try:
            return float(face[14]) if len(face) > 14 else 1.0
        except (TypeError, ValueError):
            return 1.0

    def _item(face, motion: float) -> dict[str, float]:
        box_w = float(face[2])
        return {
            "x": float((float(face[0]) + box_w / 2) / width),
            "w": box_w / width,
            "top": max(0.0, float(face[1]) / height),
            "bottom": min(1.0, (float(face[1]) + float(face[3])) / height),
            "motion": motion,
            "area": box_w * float(face[3]),
            "score": _score_of(face),
        }

    # The DNN holds mutable input/output buffers. Concurrent renders must not
    # overwrite another video's input while its inference is still running.
    with f._detector_lock:
        _, faces = f._detector(cv2, width, height, TRACK_SCORE).detect(first)
        faces = faces.copy() if faces is not None else None
        other = None
        if second is not None and second.shape == first.shape:
            _, other = f._detector(cv2, width, height, TRACK_SCORE).detect(second)
            other = other.copy() if other is not None else None
        tracking = [face for face in (faces if faces is not None else []) if _person_box(face, width)]
        wide_rows = None
        # The 0.45 net runs only when tracking still looks like one or two people, and its
        # boxes never become a crop centre. YuNet drops anything under its create() threshold,
        # so the tracking net stays at 0.6 and cannot see these faces itself.
        if len(tracking) < 3:
            _, wide_rows = f._detector(cv2, width, height, WIDE_SCORE).detect(first)
            wide_rows = wide_rows.copy() if wide_rows is not None else None
    frontal: list[dict[str, float]] = []
    turned: list[dict[str, float]] = []
    wide: list[dict[str, float]] = []
    grey_a = cv2.cvtColor(first, cv2.COLOR_BGR2GRAY)
    if (faces is None or len(faces) == 0) and (wide_rows is None or len(wide_rows) == 0):
        from .evidence import slide_text_regions
        slide_regs = slide_text_regions(cv2, grey_a)
        return {"frontal": frontal, "turned": turned, "wide": wide, **({"regions": slide_regs} if slide_regs else {})}
    grey_b = cv2.cvtColor(second, cv2.COLOR_BGR2GRAY) if second is not None and second.shape == first.shape else None
    from .evidence import text_regions
    regions = text_regions(cv2, grey_a)
    for face in tracking:
        motion = _mouth_motion(cv2, face, grey_a, grey_b, width, height)
        # A head that is frontal in only one frame of the pair is mid-turn. Do not crop to it.
        (frontal if _frontal_in_pair(face, other, width) else turned).append(_item(face, motion))
    if wide_rows is not None:
        for face in wide_rows:
            if _score_of(face) >= TRACK_SCORE or not _person_box(face, width):
                continue
            wide.append(_item(face, 0.0))
    return {"frontal": frontal, "turned": turned, "wide": wide, **({"regions": regions} if regions else {})}


def _speaker_center(pair: tuple[Path, Path]) -> float | None:
    """Normalised x-centre of the frontal face that is talking; the largest frontal face otherwise.

    A turned-away head is not a candidate, even when it is larger or its mouth region moves more.
    """
    observed = _framing()._observe_pair(pair)
    if not observed or not observed["frontal"]:
        return None
    talking = [face for face in observed["frontal"] if face["motion"] >= MOTION_THRESHOLD]
    if talking:
        best = max(talking, key=lambda face: face["motion"])
    else:
        best = max(observed["frontal"], key=lambda face: face["area"])
    return float(best["x"])


def frame_shot(samples: list[tuple[float, float | None]], shot_start: float, shot_length: float, fraction: float) -> list[dict[str, Any]]:
    """Track points for one shot from (offset-in-shot, speaker centre | None) samples.

    Most samples without a usable face → the shot is a card/slide/empty frame: show it whole (`fit`).
    Otherwise centre on the speaker; long shots may switch speaker inside via segment_track.
    """
    seen = [(t, crop_x_for_center(c, fraction)) for t, c in samples if c is not None]
    if not samples or len(seen) * 2 < len(samples):
        return [{"start": round(shot_start, 2), "crop_x": .5, "mode": "fit"}]
    if shot_length <= LONG_SHOT or len(seen) < 3:
        return [{"start": round(shot_start, 2), "crop_x": round(statistics.median(x for _, x in seen), 3), "mode": "crop"}]
    return [{"start": round(shot_start + p["start"], 2), "crop_x": p["crop_x"], "mode": "crop"} for p in segment_track(seen)]
