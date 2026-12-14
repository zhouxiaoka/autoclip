"""Transcript speaker cues, speaker binding, and shot-level framing stabilization."""
from __future__ import annotations

import html
import itertools
import re
import statistics
from typing import Any

from backend.services.studio.framing_parts.detection import MIN_SCORE, MOTION_THRESHOLD
from backend.services.studio.framing_parts.geometry import MIN_JUMP, crop_x_for_subject

PAN_EASE = 0.45
REVERSAL_GAP = 0.8
CLUSTER_RADIUS = 0.18
MIN_SEGMENT = 1.2

_EXPLICIT_SPEAKER = re.compile(
    r"^\s*(?:>>\s*)?(?:\[(?P<bracket>[^\[\]\n]{1,40})\]|(?P<label>[A-Za-z][A-Za-z0-9_-]{0,31})\s*[:：])"
)
# Words that start an English sentence and are followed by a colon. They are not speaker names.
_STOP_NAMES = frozenset("""
look wait note okay ok yes no oh well so and but here there now then please hey hi wow
right left one two first next this that what why how when where who if or because also
just maybe really actually basically listen watch see remember imagine consider anyway
meanwhile however therefore plus update warning important example question answer title
summary today yesterday tomorrow folks everyone somebody something nothing thanks thank
welcome hello goodbye sorry yeah yep nope fine great good bad new old big small
""".split())
_NAME = re.compile(r"^[A-Z][A-Za-z][A-Za-z0-9_-]{0,30}$")


def _as_seconds(value) -> float:
    if isinstance(value, (int, float)):
        return float(value)
    from backend.pipeline.quality import to_seconds
    return to_seconds(str(value))


def _entry_bounds(entry: dict) -> tuple[float, float]:
    if "start" in entry and "end" in entry and not isinstance(entry.get("start"), str):
        return float(entry["start"]), float(entry["end"])
    start = entry["start"] if "start" in entry else entry["start_time"]
    end = entry["end"] if "end" in entry else entry["end_time"]
    return _as_seconds(start), _as_seconds(end)


def _body(text: str) -> str:
    return re.sub(r"^(?:>>\s*)+", "", text or "").strip()


def _rolls(previous: str, new: str) -> bool:
    """True when `new` is the same YouTube caption window grown by a few words."""
    old_words = _body(previous).lower().split()
    new_words = _body(new).lower().split()
    if not old_words or not new_words:
        return False
    old_text, new_text = " ".join(old_words), " ".join(new_words)
    if new_text.startswith(old_text) or old_text.startswith(new_text):
        return True
    shared = 0
    for left, right in zip(old_words, new_words):
        if left != right:
            break
        shared += 1
    shorter = min(len(old_words), len(new_words))
    return shorter >= 4 and shared >= max(4, int(shorter * 0.6))


def _caption_text(text: str) -> str:
    """Unescape `&gt;&gt;` and collapse a rolling line that repeats its own `>>` mark."""
    cleaned = html.unescape(str(text or "")).replace("\n", " ")
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    if ">>" not in cleaned:
        return cleaned
    parts = [part.strip() for part in re.split(r"\s*>>\s*", cleaned) if part.strip()]
    if not parts:
        return cleaned
    kept = parts[0]
    for part in parts[1:]:
        if _rolls(kept, part):
            kept = part if len(part) >= len(kept) else kept
        else:
            kept = part
    return ">> " + kept


def _explicit_name(text: str) -> tuple[str, str] | None:
    """`(kind, name)` for a bracket label or a capitalised `Name:`. `Look:` is not a name."""
    match = _EXPLICIT_SPEAKER.match(text)
    if not match:
        return None
    bracket = (match.group("bracket") or "").strip()
    if bracket:
        return ("bracket", bracket)
    label = (match.group("label") or "").strip()
    if not _NAME.match(label) or label.lower() in _STOP_NAMES:
        return None
    return ("name", label)


def _fold_rolls(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Consecutive rolling captions are one cue. A new sentence that also starts with `>>` is kept."""
    folded: list[dict[str, Any]] = []
    for row in rows:
        if folded and row["text"].lstrip().startswith(">>") and _rolls(folded[-1]["text"], row["text"]):
            if len(_body(row["text"])) >= len(_body(folded[-1]["text"])):
                folded[-1]["text"] = row["text"]
            folded[-1]["end"] = max(folded[-1]["end"], row["end"])
            continue
        folded.append(dict(row))
    return folded


def cues_from_entries(entries) -> list[dict[str, Any]]:
    """Speaker cues, or plain cues when the transcript never names a speaker.

    Bracket labels always win. A capitalised `Name:` wins only when that same name labels
    at least two cues, so one `Guest:` or `Look:` does not rename the transcript.
    Every remaining `>>` is a new turn. A transcript with neither labels nor `>>` is left
    unlabelled, so framing follows the frontal talking face instead of binding one person.
    """
    parsed = []
    for entry in entries or []:
        if not isinstance(entry, dict):
            continue
        try:
            start, end = _entry_bounds(entry)
        except (TypeError, ValueError, KeyError):
            continue
        if end <= start:
            continue
        parsed.append({"start": start, "end": end, "text": _caption_text(entry.get("text") or "")})
    parsed = _fold_rolls(parsed)
    found = [_explicit_name(row["text"]) for row in parsed]
    name_counts: dict[str, int] = {}
    for item in found:
        if item and item[0] == "name":
            name_counts[item[1]] = name_counts.get(item[1], 0) + 1
    names = []
    for item in found:
        if item is None:
            names.append(None)
        elif item[0] == "bracket" or name_counts.get(item[1], 0) >= 2:
            names.append(item[1])
        else:
            names.append(None)
    if any(names):
        current = None
        cues = []
        for row, speaker in zip(parsed, names):
            if speaker:
                current = speaker
            if current:
                cues.append({**row, "speaker": current})
            else:
                cues.append(dict(row))
        return cues
    if not any(row["text"].lstrip().startswith(">>") for row in parsed):
        return parsed
    cues = []
    turn = 0
    started = False
    labels = ("speaker_a", "speaker_b")
    for row in parsed:
        if row["text"].lstrip().startswith(">>") and started:
            turn = 1 - turn
        cues.append({**row, "speaker": labels[turn]})
        started = True
    return cues


def speaker_at(cues, t: float) -> str | None:
    """Speaker of the cue that contains `t`. A gap between cues has no speaker."""
    found = None
    for cue in cues or []:
        try:
            if float(cue["start"]) <= t < float(cue["end"]):
                found = cue.get("speaker")
        except (KeyError, TypeError, ValueError):
            continue
    return found or None


def _vote_x(frontals: list[dict[str, float]]) -> float | None:
    """One frontal face, or the single mouth that is moving, or the clearly louder of two talkers."""
    if len(frontals) == 1:
        return frontals[0]["x"]
    talking = [face for face in frontals if face["motion"] >= MOTION_THRESHOLD]
    if len(talking) == 1:
        return talking[0]["x"]
    if len(talking) >= 2:
        ordered = sorted(talking, key=lambda face: face["motion"], reverse=True)
        if ordered[0]["motion"] >= ordered[1]["motion"] * 1.5:
            return ordered[0]["x"]
    return None


def bind_speakers(samples: list[dict[str, Any]], cues) -> dict[str, float]:
    """Map each cue speaker to a stable horizontal place.

    Votes come only from frontal faces. Once a speaker has a place, a later vote farther than
    CLUSTER_RADIUS is ignored, so a louder listener cannot steal the binding.
    """
    votes: dict[str, list[float]] = {}
    ordered = sorted(samples, key=lambda sample: float(sample.get("t", 0)))
    for sample in ordered:
        speaker = speaker_at(cues, float(sample.get("t", 0)))
        if not speaker:
            continue
        chosen = _vote_x(sample.get("frontal") or [])
        if chosen is None:
            continue
        existing = votes.get(speaker)
        if existing and abs(chosen - statistics.median(existing)) > CLUSTER_RADIUS:
            continue
        votes.setdefault(speaker, []).append(chosen)
    return {speaker: float(statistics.median(xs)) for speaker, xs in votes.items()}


def _span(faces: list[dict[str, float]]) -> tuple[float, float]:
    left = min(face["x"] - face["w"] / 2 for face in faces)
    right = max(face["x"] + face["w"] / 2 for face in faces)
    return left, right


def _fits(faces: list[dict[str, float]], fraction: float) -> bool:
    if len(faces) < 2:
        return True
    left, right = _span(faces)
    return right - left <= fraction + 1e-6


def _unique_talker(faces: list[dict[str, float]], fraction: float) -> float | None:
    """The one mouth that is moving, or the clearly louder of two, when that face fits the window."""
    talking = [face for face in faces if float(face.get("motion", 0)) >= MOTION_THRESHOLD and face["w"] <= fraction]
    if len(talking) == 1:
        return talking[0]["x"]
    if len(talking) >= 2:
        ordered = sorted(talking, key=lambda face: float(face["motion"]), reverse=True)
        if ordered[0]["motion"] >= ordered[1]["motion"] * 1.5:
            return ordered[0]["x"]
    return None


def _center_for(sample: dict[str, Any], binding: dict[str, float], cues, fraction: float) -> float | None:
    """Normalised centre for one sample, or None when the shot should fit the whole frame.

    Three or more people who do not fit the window stay together (a group photo or a wide shot),
    even when a cue overlaps and even when only one of them cleared the close-up score. A small
    low-score face still counts as another person, so a wide shot is not a single-face punch-in.
    A bound speaker who has turned into profile stays the centre. They are not replaced by
    someone else. With no binding, the face whose mouth is moving wins over a silent frontal
    face, including a side profile YuNet did not call frontal. Two frontal faces with no unique
    speaker are kept when they do not fit, and centred as a pair when they do. None means show
    the whole frame: there is no face to put in the window.
    """
    frontals = list(sample.get("frontal") or [])
    turned = list(sample.get("turned") or [])
    people = frontals + turned + list(sample.get("wide") or [])
    # Three or more people who cannot share the window are a group, even when only one
    # of them cleared the close-up score. A wide shot is not a single-face punch-in.
    if len(people) >= 3 and not _fits(people, fraction):
        return None
    if len(frontals) >= 3 and not _fits(frontals, fraction):
        return None
    # Two people where the other face only cleared the wide-shot score: still not one person.
    low_score = [face for face in people if float(face.get("score", 1.0)) < MIN_SCORE]
    if len(people) >= 2 and low_score and not _fits(people, fraction):
        return None
    speaker = speaker_at(cues, float(sample.get("t", 0))) if cues else None
    bound = binding.get(speaker) if speaker else None
    if bound is not None:
        near = [face for face in frontals if abs(face["x"] - bound) <= CLUSTER_RADIUS and face["w"] <= fraction]
        if near:
            return min(near, key=lambda face: abs(face["x"] - bound))["x"]
        # The named person is in profile. Stay on that head instead of the listener facing camera.
        turned_near = [face for face in turned if abs(face["x"] - bound) <= CLUSTER_RADIUS and face["w"] <= fraction]
        if turned_near:
            return min(turned_near, key=lambda face: abs(face["x"] - bound))["x"]
        # The bound person is off screen. One remaining frontal face is who is actually there.
        if len(frontals) == 1 and frontals[0]["w"] <= fraction:
            return frontals[0]["x"]
        return None
    # A talking profile next to a silent frontal guest is the speaker. Checking the single
    # frontal face first used to crop the guest and leave the profile out of the window.
    talker = _unique_talker(frontals + turned, fraction)
    if talker is not None:
        return talker
    wide = [face for face in frontals if face["w"] > fraction]
    if len(frontals) == 1 and wide:
        return None
    if len(frontals) == 1:
        return frontals[0]["x"]
    talking = [face for face in frontals if face["motion"] >= MOTION_THRESHOLD]
    if len(frontals) == 2 and len(talking) == 1 and talking[0]["w"] <= fraction:
        return talking[0]["x"]
    if len(frontals) >= 2 and not _fits(frontals, fraction):
        return None
    if len(frontals) >= 2 and _fits(frontals, fraction):
        left, right = _span(frontals)
        return (left + right) / 2
    return None


def _stabilize(samples: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """One-off boxes drop. A place that is frontal in most looks stays frontal for the whole shot."""
    if len(samples) < 4:
        return samples
    clusters: list[dict[str, Any]] = []
    for index, sample in enumerate(samples):
        for kind in ("frontal", "turned"):
            for face in sample.get(kind) or []:
                placed = False
                for cluster in clusters:
                    if abs(face["x"] - statistics.median(cluster["xs"])) <= CLUSTER_RADIUS:
                        cluster["xs"].append(face["x"])
                        cluster["members"].append((index, kind, face))
                        placed = True
                        break
                if not placed:
                    clusters.append({"xs": [face["x"]], "members": [(index, kind, face)]})
    rebuilt = [{
        "offset": sample["offset"], "t": sample["t"], "frontal": [], "turned": [],
        "wide": [dict(face) for face in (sample.get("wide") or [])],
    } for sample in samples]
    for row, sample in zip(rebuilt, samples):
        if "voice" in sample:
            row["voice"] = sample["voice"]
    for cluster in clusters:
        hits = {index for index, _kind, _face in cluster["members"]}
        if len(hits) < 2:
            continue
        frontal_n = sum(1 for _index, kind, _face in cluster["members"] if kind == "frontal")
        total = len(cluster["members"])
        # Only a clear two-thirds majority renames the whole shot. A tie, or a speaker who
        # faces the camera for half a long shot, keeps each look's own label. Promoting a
        # slight majority turns a real frontal run into the back of a head.
        if frontal_n * 3 >= total * 2:
            forced = "frontal"
        elif frontal_n * 3 <= total:
            forced = "turned"
        else:
            forced = None
        for index, kind, face in cluster["members"]:
            label = forced or kind
            if any(abs(other["x"] - face["x"]) <= 0.05 for other in rebuilt[index][label]):
                continue
            rebuilt[index][label].append(face)
    return rebuilt


def _absorb_short(points: list[dict[str, Any]], shot_start: float, shot_length: float) -> list[dict[str, Any]]:
    """Drop a crop/fit change that lasts under MIN_SEGMENT. A shot that is itself that short stays."""
    if shot_length < MIN_SEGMENT or len(points) <= 1:
        return points
    shot_end = shot_start + shot_length
    points = [dict(point) for point in points]
    for _ in range(12):
        if len(points) <= 1:
            break
        short = None
        for index, point in enumerate(points):
            end = points[index + 1]["start"] if index + 1 < len(points) else shot_end
            if end - point["start"] < MIN_SEGMENT - 1e-6:
                short = index
                break
        if short is None:
            break
        if short == 0:
            adopted = dict(points[1])
            adopted["start"] = points[0]["start"]
            points = [adopted, *points[2:]]
        else:
            points = [*points[:short], *points[short + 1:]]
    return points


def _steady(points: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Drop duplicate framing and a reversal that lands inside the jitter window."""
    kept: list[dict[str, Any]] = []
    for point in points:
        if not kept:
            kept.append(point)
            continue
        if point["mode"] == "fit" and kept[-1]["mode"] == "fit":
            continue
        if point["mode"] == "crop" and kept[-1]["mode"] == "crop" and abs(point["crop_x"] - kept[-1]["crop_x"]) < MIN_JUMP:
            continue
        if len(kept) >= 2 and point["mode"] == "crop" and kept[-1]["mode"] == "crop" and kept[-2]["mode"] == "crop":
            before = kept[-1]["crop_x"] - kept[-2]["crop_x"]
            after = point["crop_x"] - kept[-1]["crop_x"]
            if before * after < 0 and point["start"] - kept[-1]["start"] < REVERSAL_GAP:
                continue
        kept.append(point)
    return kept


def _with_ease(points: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The first point of a shot is a cut. A later crop-to-crop move eases."""
    eased = []
    for point in points:
        item = {key: value for key, value in point.items() if key != "ease"}
        if eased and item["mode"] == "crop" and eased[-1]["mode"] == "crop" and abs(item["crop_x"] - eased[-1]["crop_x"]) >= MIN_JUMP:
            item["ease"] = PAN_EASE
        eased.append(item)
    return eased


def _placed_crop(subject: dict[str, float] | None, fraction: float) -> float | None:
    """crop_x for one look, or None when that look should show the whole frame."""
    if not subject or float(subject.get("w", 0)) > fraction:
        return None
    return crop_x_for_subject(float(subject["x"]), float(subject.get("w", 0)), fraction)


def _same_vote(previous: dict[str, float] | None, subject: dict[str, float] | None, fraction: float) -> bool:
    prev = _placed_crop(previous, fraction)
    nxt = _placed_crop(subject, fraction)
    if prev is None or nxt is None:
        return prev is None and nxt is None
    return abs(prev - nxt) < MIN_JUMP


def _points_from_votes(votes: list[tuple[float, dict[str, float] | None]], shot_start: float, shot_length: float,
                       fraction: float) -> list[dict[str, Any]]:
    """One point per run of agreeing looks. A fit run is kept, not dropped for lack of crop votes."""
    if not votes:
        return [{"start": round(shot_start, 2), "crop_x": .5, "mode": "fit"}]
    runs: list[list[Any]] = []
    for offset, subject in votes:
        if runs and _same_vote(runs[-1][1], subject, fraction):
            if _placed_crop(subject, fraction) is not None:
                runs[-1][2].append(subject)
            continue
        runs.append([offset, subject, [subject] if _placed_crop(subject, fraction) is not None else []])
    points = []
    for index, (offset, _subject, subjects) in enumerate(runs):
        start = shot_start if index == 0 else shot_start + offset
        if not subjects:
            points.append({"start": round(start, 2), "crop_x": .5, "mode": "fit"})
            continue
        center = float(statistics.median(float(item["x"]) for item in subjects))
        width = float(statistics.median(float(item.get("w", 0)) for item in subjects))
        if width > fraction:
            points.append({"start": round(start, 2), "crop_x": .5, "mode": "fit"})
            continue
        points.append({
            "start": round(start, 2),
            "crop_x": round(crop_x_for_subject(center, width, fraction), 3),
            "mode": "crop",
        })
    return points


def _subject_for_center(faces: list[dict[str, float]], center: float) -> dict[str, float]:
    """The face at `center`, or a zero-width marker when `center` is a pair midpoint."""
    exact = [face for face in faces if abs(float(face["x"]) - center) <= 0.02]
    if len(exact) == 1:
        return exact[0]
    return {"x": center, "w": 0.0, "motion": 0.0}


def _dominant_talker(samples: list[dict[str, Any]], fraction: float) -> float | None:
    """Horizontal place of the person who does the talking, when the votes agree.

    Needs at least three talking looks, and a cluster that holds at least half of them inside
    CLUSTER_RADIUS. Two people who split the scene (the middle of the votes sits outside that
    radius) return None, so each shot can still follow its own talker.
    """
    votes: list[float] = []
    for sample in samples:
        if not isinstance(sample, dict):
            continue
        faces = list(sample.get("frontal") or []) + list(sample.get("turned") or [])
        chosen = _unique_talker(faces, fraction)
        if chosen is not None:
            votes.append(chosen)
    if len(votes) < 3:
        return None
    best_n = 0
    best_x = None
    for x in votes:
        near = [vote for vote in votes if abs(vote - x) <= CLUSTER_RADIUS]
        if len(near) > best_n:
            best_n = len(near)
            best_x = float(statistics.median(near))
    if best_x is None or best_n * 2 < len(votes):
        return None
    if abs(float(statistics.median(votes)) - best_x) > CLUSTER_RADIUS:
        return None
    return best_x


def _track_face(sample: dict[str, Any], binding: dict[str, float], cues, fraction: float,
                dominant: float | None) -> dict[str, float] | None:
    """Face box to crop, or None to show the whole frame.

    Groups stay together: `_center_for` already returns None for them. When the scene has one
    unlabeled talker, a silent face far from that place is the listener and is not punched in.
    A different face that is actually talking still takes the window. Two people in frame keep
    the talker when that person is also visible, instead of cropping the listener.
    """
    center = _center_for(sample, binding, cues, fraction)
    faces = list(sample.get("frontal") or []) + list(sample.get("turned") or [])
    near = []
    if dominant is not None:
        near = [face for face in faces if abs(float(face["x"]) - dominant) <= CLUSTER_RADIUS and face["w"] <= fraction]
    # A profile close-up often has no frontal box and little mouth motion. `_center_for`
    # then has nothing to return, but the face is still the person the scene is following.
    # A group or a two-shot that already voted fit is left alone: one face only.
    if center is None:
        if len(faces) == 1 and near:
            return near[0]
        return None
    subject = _subject_for_center(faces, center)
    if dominant is None or abs(center - dominant) <= CLUSTER_RADIUS:
        return subject
    people = faces + list(sample.get("wide") or [])
    if near and len(people) <= 2:
        return min(near, key=lambda face: abs(float(face["x"]) - dominant))
    if float(subject.get("motion", 0)) < MOTION_THRESHOLD:
        return None
    return subject


def _shot_has_subject(samples: list[dict[str, Any]], dominant: float | None) -> bool:
    """True when some look has a face worth cropping, including a talking or followed profile."""
    for sample in samples:
        if sample.get("frontal"):
            return True
        for face in sample.get("turned") or []:
            if float(face.get("motion", 0)) >= MOTION_THRESHOLD:
                return True
            if dominant is not None and abs(float(face["x"]) - dominant) <= CLUSTER_RADIUS:
                return True
    return False


def _unreliable_closeup(samples, point, fraction):
    """Veto a whole-shot close-up when mouth movement is unrelated to speech.

    Compare the same seat during speech and pauses. WebRTC suppresses motion
    in silent windows, so use only partially voiced windows as controls. Never
    infer that the other person must be speaking from this negative evidence.
    """
    center = point["crop_x"] * (1 - fraction) + fraction / 2
    speech, pauses = [], []
    for sample in samples:
        voice = sample.get("voice")
        faces = (sample.get("frontal") or []) + (sample.get("turned") or [])
        if voice is None or len(faces) != 2 or sample.get("wide") or _fits(faces, fraction):
            continue
        subject, other = sorted(faces, key=lambda face: abs(face["x"] - center))
        if abs(subject["x"] - center) > CLUSTER_RADIUS:
            continue
        if .08 <= voice < .4:
            pauses.append(subject["motion"])
        elif voice >= .6:
            speech.append((subject["motion"], other["motion"]))
    if len(pauses) < 4 or len(speech) < 4:
        return False
    baseline = statistics.median(pauses)
    return (baseline >= MOTION_THRESHOLD
            and baseline >= statistics.median(x for x, _ in speech)
            and sum(y >= MOTION_THRESHOLD for _, y in speech) >= 2)


def _voiced_consensus(samples, votes, fraction):
    """Resolve a continuous voiced run by persistence, not peak lip movement.

    Split on gaps, camera motion or a change in seating. A silent audience can
    share a shot with a speaker, but multiple active faces require a wide view.
    """
    def resolve(rows):
        if len(rows) < 3:
            return
        tracks = list(zip(*(faces for _, faces in rows)))
        motion = [[f["motion"] for f in track] for track in tracks]
        if len(tracks) == 2:
            if samples[rows[-1][0]]["offset"] - samples[rows[0][0]]["offset"] > .65 * (len(rows)-1):
                return
            # Require a sustained advantage, or continuous articulation against
            # isolated reactions. Two successive silent beats permit a handoff.
            for side in (0, 1):
                a, b = motion[side], motion[1-side]
                wins = [x > y and x >= MOTION_THRESHOLD for x, y in zip(a, b)]
                if any(x < 2 and y < 2 for x, y in itertools.pairwise(a)):
                    continue
                if (sum(wins) * 3 >= 2 * len(a) and max(b) < MOTION_THRESHOLD
                        or sum(wins) >= .75 * len(a)
                        or (min(a) >= 2 and max(a) >= MOTION_THRESHOLD and
                            sum(x >= MOTION_THRESHOLD for x in b) <= len(a) / 2)):
                    break
            else:
                return
        else:
            candidates = [i for i, values in enumerate(motion)
                          if sum(x >= MOTION_THRESHOLD for x in values) >= max(3, len(rows)/2)]
            if len(candidates) != 1:
                return
            side = candidates[0]
            if any(max(m) >= MOTION_THRESHOLD for i, m in enumerate(motion) if i != side):
                return
        for i, faces in rows:
            votes[i] = (samples[i]["offset"], faces[side])

    rows = []
    for i, sample in enumerate(samples):
        faces = sorted(sample.get("frontal") or [], key=lambda face: face["x"])
        valid = (sample.get("voice", 0) >= .6 and len(faces) in (2, 3)
                 and not sample.get("turned") and not sample.get("wide") and not _fits(faces, fraction)
                 and all(f.get("score", 1) >= MIN_SCORE and f["w"] <= fraction for f in faces))
        if rows and (not valid or len(rows[-1][1]) != len(faces)
                     or sample["offset"] - samples[i-1]["offset"] > 1.1
                     or any(abs(a["x"] - b["x"]) > CLUSTER_RADIUS
                            for a, b in zip(rows[-1][1], faces))):
            resolve(rows)
            rows = []
        if valid:
            rows.append((i, faces))
    resolve(rows)


def _steady_pair(samples, votes, fraction):
    """Only hold a well separated, continuously visible pair within this shot.

    Require two consecutive mouth-motion wins to change sides. An ambiguous look
    may borrow a nearby confirmed vote, but never across an occlusion or group.
    """
    switches = set()
    side = previous = last = None
    run_start = 0
    for i, sample in enumerate(samples):
        faces = sorted(sample.get("frontal") or [], key=lambda face: face["x"])
        at = sample["offset"]
        if (len(faces) != 2 or sample.get("turned") or sample.get("wide")
                or _fits(faces, fraction)
                or any(x.get("score", 1) < MIN_SCORE or x["w"] > fraction for x in faces)):
            side = previous = last = None
            run_start = i+1
            continue
        if i > run_start and (at - samples[i-1]["offset"] > 1.6 or
                  any(abs(a["x"] - b["x"]) > CLUSTER_RADIUS
                      for a, b in zip(faces, sorted(samples[i-1]["frontal"], key=lambda face: face["x"])))):
            side = previous = last = None
            run_start = i
        x = _unique_talker(faces, fraction)
        winner = None if x is None else int(x == faces[1]["x"])
        # A quiet onset counts only in retrospect: the other mouth must have
        # stopped, and the next voiced sample must strongly confirm the reply.
        if (side is not None and winner is not None and winner != side
                and previous is None and i > run_start and at - samples[i-1]["offset"] <= .6
                and min(sample.get("voice", 0), samples[i-1].get("voice", 0)) >= .6
                and faces[winner]["motion"] >= 2*MOTION_THRESHOLD):
            prior = sorted(samples[i-1]["frontal"], key=lambda face: face["x"])
            if prior[side]["motion"] < 1 and prior[winner]["motion"] >= 1.5:
                previous = winner
        if winner is not None and winner == previous:
            if i == run_start + 2 and votes[run_start][1] is None:
                intro = sorted(samples[run_start]["frontal"], key=lambda face: face["x"])
                votes[run_start] = (votes[run_start][0], intro[winner])
            if side is not None and side != winner and at - samples[i-1]["offset"] <= .6:
                switches.add(round(samples[i-1]["offset"], 2))
            side = winner
            prior = sorted(samples[i-1]["frontal"], key=lambda face: face["x"])
            votes[i-1] = (votes[i-1][0], prior[side])
        if side is not None:
            if winner == side:
                last = at
            if at - last <= 3.0:
                votes[i] = (at, faces[side])
            else:
                side = last = None
        previous = winner
    return switches


def frame_observed(samples: list[dict[str, Any]], shot_start: float, shot_length: float, fraction: float,
                   cues, binding: dict[str, float], dominant: float | None = None) -> list[dict[str, Any]]:
    """Track points for one shot from observed faces.

    Looks that vote fit become a fit segment when that run lasts at least MIN_SEGMENT.
    They are not discarded just because fewer than three looks voted for a crop. A shot
    with no frontal face and no talking profile is shown whole. A crop never continues
    across looks that found no face to centre on. `dominant` is the scene's unlabeled
    talker; pass None when cues already bound speakers, or when the votes do not agree.
    """
    samples = _stabilize(samples)
    if not samples or not _shot_has_subject(samples, dominant):
        return [{"start": round(shot_start, 2), "crop_x": .5, "mode": "fit"}]
    votes = [(float(sample["offset"]), _track_face(sample, binding, cues, fraction, dominant)) for sample in samples]
    switches = set()
    if not binding and fraction < 0.5:
        switches = _steady_pair(samples, votes, fraction)
        _voiced_consensus(samples, votes, fraction)
    points = _points_from_votes(votes, shot_start, shot_length, fraction)
    # A confirmed reply at a cut need not meet the minimum for an interior
    # edit. Keep the minimum everywhere else to avoid camera ping-pong.
    tail = None
    if len(points) > 1:
        offset = round(points[-1]["start"] - shot_start, 2)
        if (offset in switches and .8 <= shot_length - offset < MIN_SEGMENT
                and points[-1]["mode"] == points[-2]["mode"] == "crop"
                and points[-1]["start"] - points[-2]["start"] >= MIN_SEGMENT):
            tail = points.pop()
            shot_length = offset
    stable = _absorb_short(points, shot_start, shot_length)
    track = _with_ease(_steady(stable + ([tail] if tail else [])))
    if (not binding and fraction < .5 and len(track) == 1 and track[0]["mode"] == "crop"
            and _unreliable_closeup(samples, track[0], fraction)):
        return [{"start": round(shot_start, 2), "crop_x": .5, "mode": "fit"}]
    # A pan between disjoint windows briefly shows neither guest.
    for prev, curr in itertools.pairwise(track):
        if abs(prev["crop_x"] - curr["crop_x"]) * (1 - fraction) >= fraction:
            curr.pop("ease", None)
    return track
