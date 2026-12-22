"""AutoMotion 0.1 boundary for the existing Studio engine.

The host supplies frozen context, kit and actual measurements. The director may
propose a Plan only. A valid request is not evidence of a successful render.
"""

from __future__ import annotations

from collections.abc import Set as AbstractSet
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from ..composition_protocol import (
    OccupiedRectKind,
    OccupiedRectsStatus,
    ProtectedRegionKind,
    ProtectedRegionSource,
)

ID = Annotated[str, Field(pattern=r"^[a-zA-Z0-9_-]{1,80}$")]
Frame = Annotated[int, Field(ge=0)]
Unit = Annotated[float, Field(ge=0, le=1)]
Mode = Literal["live", "overlay", "shared", "cutaway"]
Aspect = Literal["portrait", "landscape"]
Owner = Literal["html_template", "classic_burn", "automotion"]
Policy = Literal["self_contained", "allow_motion_v3", "allow_automotion"]


class Record(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)


class Span(Record):
    start: Frame
    end: Frame

    @model_validator(mode="after")
    def valid_span(self):
        if self.end <= self.start:
            raise ValueError("empty_span")
        return self


class Rect(Record):
    x: Unit
    y: Unit
    w: Unit
    h: Unit

    @model_validator(mode="after")
    def in_bounds(self):
        if min(self.w, self.h) <= 0 or max(self.x + self.w, self.y + self.h) > 1.000001:
            raise ValueError("invalid_canvas_rect")
        return self


class Region(Rect):
    kind: ProtectedRegionKind
    confidence: Unit
    source: ProtectedRegionSource


class Slot(Rect):
    kind: OccupiedRectKind
    slot: str


class Report(Record):
    status: OccupiedRectsStatus
    has_rendered_layers: bool
    rects: list[Slot]


class Cue(Span):
    id: ID
    text: str = Field(min_length=1, max_length=2048)


class Shot(Span):
    id: ID
    source_start_us: Frame
    source_end_us: Frame
    track_ref: ID
    manual: bool
    people_count: Literal["none", "solo", "duo", "group"]
    shot_scale: Literal["wide", "medium", "closeup", "extreme_closeup"]
    narrative_role: Literal["speaking", "reaction", "demo", "establishing"]
    primary_subject: Literal["face", "body", "object", "text", "chart"]
    speaker_confidence: Literal["high", "medium", "low", "unknown"]
    speaker_id: ID | None
    protection_known: bool
    protected_regions: list[Region]


class Context(Record):
    revision: ID
    aspect: Aspect
    width: int = Field(gt=0)
    height: int = Field(gt=0)
    fps_num: int = Field(gt=0)
    fps_den: int = Field(gt=0)
    frames: int = Field(gt=0)
    stage: Literal["packaged", "layered"]
    capabilities: list[Mode]
    plate_ref: ID
    matte_ref: ID | None
    caption_owner: Owner
    caption_enabled: bool
    motion_allowed: bool
    locked_template: ID | None
    timing: Literal["word", "cue", "none"]
    cues: list[Cue]
    shots: list[Shot] = Field(min_length=1)


class Range(Record):
    low: float
    high: float
    unit: Literal["ratio", "deg", "px"]


class Asset(Record):
    id: ID
    ref: ID
    modes: list[Literal["overlay", "shared", "cutaway"]] = Field(min_length=1)
    anchor_x: Unit
    anchor_y: Unit
    params: dict[ID, Range]


class Kit(Record):
    template: ID
    package_version: str = Field(pattern=r"^\d+\.\d+\.\d+([-.][a-zA-Z0-9.]+)?$")
    digest: str = Field(pattern=r"^[a-f0-9]{64}$")
    aspects: list[Aspect] = Field(min_length=1)
    motion_policy: Policy
    assets: list[Asset]


class Action(Span):
    shot: ID
    mode: Mode
    cue: ID | None
    asset: ID | None
    params: dict[ID, float]
    intent: Literal[
        "preserve", "contrast", "mechanism", "sequence", "scale", "location"
    ]
    reason: str = Field(min_length=1, max_length=300)


class Match(Record):
    ranked: list[ID] = Field(min_length=1, max_length=3)
    reason: str = Field(min_length=1, max_length=300)


class Plan(Record):
    revision: ID
    kit_digest: str = Field(pattern=r"^[a-f0-9]{64}$")
    match: Match
    actions: list[Action] = Field(min_length=1, max_length=128)


class Check(Span):
    occupied: Report
    effect_bounds: list[Rect]


class Receipt(Record):
    revision: ID
    requested_template: ID
    actual_template: ID
    caption_owner: Owner
    outcome: Literal["applied", "preserved", "fallback", "failed"]
    reason: ID
    elapsed_ms: Frame


def require(ok, code):
    if not ok:
        raise ValueError(code)


def unique(records):
    index = {x.id: x for x in records}
    require(len(index) == len(records), "duplicate_id")
    return index


def partition(rows, length):
    cursor = 0
    for row in rows:
        require(row.start == cursor, "gap_or_overlap")
        cursor = row.end
    require(cursor == length, "wrong_duration")


def overlaps(a, b):
    return a.x < b.x + b.w and b.x < a.x + a.w and a.y < b.y + b.h and b.y < a.y + a.h


class Direction(Record):
    protocol: Literal["autoclip.motion/0.1"]
    context: Context
    kit: Kit
    plan: Plan

    @model_validator(mode="after")
    def validate_direction(self):
        c, k, p = self.context, self.kit, self.plan
        require("live" in c.capabilities, "missing_live")
        require(all(q.text.strip() for q in c.cues), "empty_cue")
        require(c.revision == p.revision and p.kit_digest == k.digest, "stale_input")
        require(
            c.aspect in k.aspects
            and c.width != c.height
            and (c.width > c.height) == (c.aspect == "landscape"),
            "aspect",
        )
        require(
            p.match.ranked[0] == k.template
            and len(set(p.match.ranked)) == len(p.match.ranked),
            "choice",
        )
        require(c.locked_template in (None, k.template), "manual_style")
        partition(c.shots, c.frames)
        partition(p.actions, c.frames)
        shots, assets, cues = unique(c.shots), unique(k.assets), unique(c.cues)
        require(
            all(s.source_start_us < s.source_end_us for s in c.shots), "source_window"
        )
        require(
            all(q.end <= c.frames for q in c.cues)
            and bool(cues) == (c.timing != "none"),
            "cue_clock",
        )
        require(
            all(x.low <= x.high for a in k.assets for x in a.params.values()), "range"
        )
        for a in p.actions:
            s = shots.get(a.shot)
            require(s and s.start <= a.start < a.end <= s.end, "shot_clock")
            if a.mode == "live":
                require(
                    a.asset is None
                    and a.cue is None
                    and not a.params
                    and a.intent == "preserve",
                    "live_only",
                )
                continue
            require(
                a.mode in c.capabilities
                and c.motion_allowed
                and k.motion_policy == "allow_automotion",
                "policy",
            )
            require(not s.manual and s.protection_known, "locked_or_unknown")
            require(a.mode == "overlay" or c.stage == "layered", "need_layers")
            require(a.mode != "shared" or c.matte_ref, "need_matte")
            cue = cues.get(a.cue)
            require(
                cue
                and cue.start < a.end
                and a.start < cue.end
                and a.intent != "preserve",
                "missing_evidence",
            )
            asset = assets.get(a.asset)
            require(
                asset and a.mode in asset.modes and set(a.params) == set(asset.params),
                "asset_mismatch",
            )
            for key, v in a.params.items():
                require(
                    asset.params[key].low <= v <= asset.params[key].high,
                    "parameter_out_of_range",
                )
            if a.mode == "cutaway":
                require(replaceable(s), "native_content")
        return self


def replaceable(shot: Shot) -> bool:
    return (
        not shot.manual
        and shot.protection_known
        and shot.narrative_role == "speaking"
        and shot.primary_subject in ("face", "body")
        and all(
            r.kind == "face" and r.source != "manual" for r in shot.protected_regions
        )
    )


# Closed registry of host-rendered, opaque replacements. Only these assets
# remove the speaker pixels. A kit or a model cannot declare its own opacity.
ATLAS_CANVAS = {
    "assembly": "autoclip_atlas_assembly_v1",
    "seismic": "autoclip_atlas_seismic_v3",
    "flow": "autoclip_atlas_flow_v4",
    "orbit": "autoclip_atlas_orbit_v3",
    "optics": "autoclip_atlas_optics_v3",
}


def _opaque_insert(a: Action, assets: dict[str, Asset]) -> bool:
    if a.mode != "cutaway" or not a.asset:
        return False
    item = assets[a.asset]
    return (
        item.modes == ["cutaway"]
        and not item.params
        and any(
            a.asset == "canvas_" + key and item.ref == ref
            for key, ref in ATLAS_CANVAS.items()
        )
    )


class Exchange(Direction):
    # Only the compositor can supply measured checks and a final receipt.
    model_config = ConfigDict(
        json_schema_extra={"$schema": "https://json-schema.org/draft/2020-12/schema"}
    )

    checks: list[Check]
    receipt: Receipt | None

    @model_validator(mode="after")
    def validate_render(self):
        c, k, r = self.context, self.kit, self.receipt
        shots = unique(c.shots)
        assets = unique(k.assets)
        intervals = [(a, shots[a.shot]) for a in self.plan.actions if a.mode != "live"]
        cursor = 0
        for a, s in intervals:
            # Direction already rejects manual protection, slides, nameplates
            # and unknown regions. All visible template slots still collide.
            removed_face = _opaque_insert(a, assets) and replaceable(s)
            visible = [] if removed_face else s.protected_regions
            start = a.start
            while start < a.end:
                require(cursor < len(self.checks), "missing_checks")
                h = self.checks[cursor]
                require(
                    h.start == start and h.end <= a.end and h.effect_bounds,
                    "check_range",
                )
                report = h.occupied
                require(
                    report.status == "reported"
                    and bool(report.rects) == report.has_rendered_layers,
                    "unknown_occupancy",
                )
                obstacles = [*visible, *report.rects]
                require(
                    not any(overlaps(b, t) for b in h.effect_bounds for t in obstacles),
                    "collision",
                )
                start = h.end
                cursor += 1
        require(cursor == len(self.checks), "unexpected_checks")
        if r:
            require(
                (r.actual_template == "none") == (r.outcome == "failed"),
                "missing_output",
            )
            require(
                r.revision == c.revision and r.requested_template == k.template,
                "receipt_revision",
            )
            if r.outcome in ("applied", "preserved"):
                require(
                    r.caption_owner == c.caption_owner
                    and r.actual_template == k.template
                    and (r.outcome == "applied") == bool(intervals),
                    "false_success",
                )
        return self


def prepare_beta(
    *,
    protocol: str,
    context: dict,
    kit: dict,
    plan: dict,
    approved_refs: AbstractSet[str],
) -> Direction:
    """Compile against the host's current snapshot. Never trust a model-supplied kit.

    Reject stale/malformed plans. Preserve individual valid actions that cannot
    run on this device. This beta supports no overlays or matte-dependent shots.
    """
    require(isinstance(approved_refs, AbstractSet), "invalid_registry")
    ctx = Context.model_validate(context)
    package = Kit.model_validate(kit)
    proposed = Plan.model_validate(plan)
    require(
        ctx.revision == proposed.revision and package.digest == proposed.kit_digest,
        "stale_input",
    )
    shots = unique(ctx.shots)
    assets = unique(package.assets)
    actions = []
    for action in proposed.actions:
        shot = shots.get(action.shot)
        require(
            shot and shot.start <= action.start < action.end <= shot.end, "shot_clock"
        )
        if action.mode == "live":
            actions.append(action)
            continue
        asset = assets.get(action.asset)
        require(asset and action.mode in asset.modes, "asset_mismatch")
        if (
            action.mode == "cutaway"
            and ctx.stage == "layered"
            and ctx.motion_allowed
            and "cutaway" in ctx.capabilities
            and package.motion_policy == "allow_automotion"
            and replaceable(shot)
            and ctx.cues
        ):
            require(asset.ref in approved_refs, "unregistered_asset")
            actions.append(action)
        else:
            actions.append(
                Action(
                    shot=shot.id,
                    start=action.start,
                    end=action.end,
                    mode="live",
                    asset=None,
                    cue=None,
                    params={},
                    intent="preserve",
                    reason="beta_preserve",
                )
            )
    return Direction(
        protocol=protocol,
        context=ctx,
        kit=package,
        plan=Plan(
            revision=proposed.revision,
            kit_digest=proposed.kit_digest,
            match=proposed.match,
            actions=actions,
        ),
    )
