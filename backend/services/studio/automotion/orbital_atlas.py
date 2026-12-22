"""Frame-addressable science inserts for Studio. No captions, network or source edits."""

from __future__ import annotations

import os
import re
import tempfile
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from .atlas_assembly import Scene
from .atlas_direction import VIEWS, Passage
from .director import ATLAS_CANVAS
from .v11.html_overlay import _render_movie, _script_json

Topic = Literal["flow", "optics", "seismic", "orbit", "assembly"]
DIRECTED = {topic: f"autoclip_atlas_{topic}_v2" for topic in VIEWS}
ASSETS: dict[Topic, str] = {
    "flow": "autoclip_atlas_airfoil_v1",
    "optics": "autoclip_atlas_interferometer_v1",
    "seismic": "autoclip_atlas_seismic_v1",
}
# A topic mention alone is insufficient. Require the relationship in the same passage.
_RELATIONS: dict[Topic, tuple[str, str]] = {
    "flow": (r"\bair ?speed\b", r"\bwings?\b"),
    "optics": (r"\b(?:laser beams?|interferometers?)\b", r"\bright angles?\b"),
    "seismic": (r"\bbody waves?\b", r"\bsurface waves?\b"),
}
_WIDTH, _HEIGHT, _FPS = 1920, 1080, 30


@dataclass(frozen=True)
class AtlasInsert:
    topic: Topic
    start: int
    end: int
    cue: str
    passage: Passage | None = None

    def __post_init__(self):
        if (
            (
                self.topic not in (DIRECTED if self.passage else ASSETS)
                and self.topic != "assembly"
            )
            or (self.topic == "assembly") != isinstance(self.passage, Scene)
            or (
                isinstance(self.passage, Scene)
                and (
                    self.passage.side != "canvas" or len(self.passage.design.shots) != 1
                )
            )
            or type(self.start) is not int
            or type(self.end) is not int
        ):
            raise ValueError("invalid atlas insert")
        if (
            self.start < 0
            or not (45 if self.passage else 90) <= self.end - self.start <= 270
        ):
            raise ValueError("invalid atlas duration")

    @property
    def ref(self) -> str:
        if self.passage and self.passage.side == "canvas":
            return ATLAS_CANVAS[self.topic]
        return (DIRECTED if self.passage else ASSETS)[self.topic]

    def action(self, shot_id: str, asset_id: str) -> dict:
        return {
            "shot": shot_id,
            "start": self.start,
            "end": self.end,
            "mode": "cutaway",
            "cue": self.cue,
            "asset": asset_id,
            "params": {},
            "intent": "mechanism",
            "reason": "illustrate_" + self.topic,
        }


def assets(*, directed: bool = False, canvas: bool = False) -> list[dict]:
    """Return sidecar entries for the host to register before freezing the kit revision."""
    # V2 is a full-screen composition. The director places the specimen on
    # either side, so its registration anchor is the center of the canvas.
    x, y, w, h = (0, 0, _WIDTH, _HEIGHT) if directed or canvas else _BOXES[1]
    return [
        {
            "id": ("canvas_" if canvas else "directed_" if directed else "atlas_")
            + topic,
            "ref": ref,
            "modes": ["cutaway"],
            "anchor_x": (x + w / 2) / _WIDTH,
            "anchor_y": (y + h / 2) / _HEIGHT,
            "params": {},
        }
        for topic, ref in (
            ATLAS_CANVAS if canvas else DIRECTED if directed else ASSETS
        ).items()
    ]


def propose(cues: Sequence[dict], *, start: int, end: int) -> AtlasInsert | None:
    """One proposal inside a host-selected shot. Host must still approve the plan.

    First edition targets English speech on a 30 fps landscape clock. Reject
    sparse or distant evidence instead of putting a generic plate on screen.
    """
    local = sorted(
        (c for c in cues if start <= c["start"] < c["end"] <= end),
        key=lambda c: c["start"],
    )
    for i, cue in enumerate(local):
        for topic, (anchor, relation) in _RELATIONS.items():
            if not re.search(anchor, cue["text"], re.IGNORECASE):
                continue
            first = cue["start"]
            for other in local[i:]:
                if other["start"] - first >= 240:
                    break
                if re.search(relation, other["text"], re.IGNORECASE):
                    last = min(end - 15, first + 270, max(first + 180, other["end"]))
                    if last - first >= 90 and last > other["start"]:
                        return AtlasInsert(topic, first, last, cue["id"])
    return None


# Conservative clip envelopes for the two foreground layers. Paper is a full bleed background.
_BOXES = ((70, 156, 478, 626), (1290, 94, 590, 752))


# Full-bleed atmosphere, with both foreground groups clipped in canvas space.
_DIRECTED_BOXES = ((0, 48, 548, 810), (1290, 48, 630, 810))


def effect_bounds(*, directed: bool = False, canvas: bool = False) -> list[dict]:
    if canvas:
        return [{"x": 0, "y": 0, "w": 1, "h": 888 / _HEIGHT}]
    return [
        {"x": x / _WIDTH, "y": y / _HEIGHT, "w": w / _WIDTH, "h": h / _HEIGHT}
        for x, y, w, h in (_DIRECTED_BOXES if directed else _BOXES)
    ]


# Only installed subjects can supply code. The director controls poses, never paths.
_SPATIAL_SUBJECTS = {"flow": "atlas_flight.js", "assembly": "atlas_assembly.js"}


def atlas_html(insert: AtlasInsert) -> str:
    scene = {
        "topic": insert.topic,
        "frames": insert.end - insert.start,
        "fps": _FPS,
        "boxes": [{"x": x, "y": y, "w": w, "h": h} for x, y, w, h in _BOXES],
    }
    if insert.passage:
        if isinstance(insert.passage, Scene):
            scene["design"] = insert.passage.design.model_dump(by_alias=True)
        scene["origin"] = insert.start
        scene["side"] = insert.passage.side
        if insert.passage.side == "canvas":
            scene["safeBottom"] = round(effect_bounds(canvas=True)[0]["h"] * _HEIGHT)
        scene["beats"] = [
            {**b.model_dump(exclude={"cue"}), "frame": b.frame - insert.start}
            for b in insert.passage.beats
        ]
        scene["boxes"] = [
            dict(zip(("x", "y", "w", "h"), box, strict=True)) for box in _DIRECTED_BOXES
        ]
    sdk = Path(__file__).resolve().parents[3] / "assets" / "automotion_sdk"
    scripts = ["atlas_edition.js" if insert.passage else "orbital_atlas.js"]
    subject = _SPATIAL_SUBJECTS.get(insert.topic)
    if subject and scene.get("side") == "canvas":
        scripts[:0] = ["atlas_spatial.js", subject]
    return (
        '<!doctype html><meta charset="utf-8"><style>body{margin:0;overflow:hidden}</style>'
        '<canvas width="1920" height="1080"></canvas><script>const scene='
        + _script_json(scene)
        + ";\n"
        + "\n".join((sdk / name).read_text(encoding="utf-8") for name in scripts)
        + "</script>"
    )


def resolve_insert(
    action: dict, *, registered_ref: str, clock: dict, passage: Passage | None = None
) -> AtlasInsert:
    """Bind one host-approved cut to its installed renderer. No external code or paths.

    Call only after checking the whole direction against the current revision,
    native regions, shot, permissions and kit in prepare_beta.
    """
    if (clock["width"], clock["height"]) != (_WIDTH, _HEIGHT) or (
        clock["fps_den"] <= 0 or clock["fps_num"] != _FPS * clock["fps_den"]
    ):
        raise ValueError("unsupported atlas canvas or clock")
    if (
        action["mode"] != "cutaway"
        or action["end"] > clock["frames"]
        or action["params"] != {}
    ):
        raise ValueError("invalid atlas action")
    if passage:
        full = passage.side == "canvas"
        for topic, ref in (ATLAS_CANVAS if full else DIRECTED).items():
            if (
                registered_ref == ref
                and action["asset"] == ("canvas_" if full else "directed_") + topic
                and (passage.shot, passage.start, passage.end, passage.beats[0].cue)
                == (action["shot"], action["start"], action["end"], action["cue"])
            ):
                return AtlasInsert(
                    topic, action["start"], action["end"], action["cue"], passage
                )
        raise ValueError("atlas direction mismatch")
    for topic, ref in ASSETS.items():
        if registered_ref == ref and action["asset"] == "atlas_" + topic:
            return AtlasInsert(topic, action["start"], action["end"], action["cue"])
    raise ValueError("atlas asset mismatch")


def render_insert(insert: AtlasInsert, destination: Path) -> None:
    """Materialize a silent asset for the layered hook, never touch the live plate."""
    if destination.exists():
        raise FileExistsError(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    frames = insert.end - insert.start
    with tempfile.TemporaryDirectory(prefix="atlas-", dir=destination.parent) as tmp:
        folder = Path(tmp)
        page = folder / "index.html"
        page.write_text(atlas_html(insert), encoding="utf-8")
        out = folder / "silent.mp4"
        if not _render_movie(
            page,
            out,
            frames,
            width=_WIDTH,
            height=_HEIGHT,
            fps=_FPS,
            opaque_canvas=True,
        ):
            raise RuntimeError("atlas_capture_failed")
        # The job may have finished elsewhere during capture. Publish within
        # the same volume only if the target is still free.
        os.link(out, destination)
