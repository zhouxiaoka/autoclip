"""Opt-in Studio adapter for the first landscape master, before the caption pass.

The host owns the package registry, current revision, occupancy measurement and
final receipt. Only pass intervals to the layered hook. An empty tuple keeps
the normal live export, including all native decorations.
"""

from __future__ import annotations

from collections.abc import Callable
from collections.abc import Set as AbstractSet
from dataclasses import dataclass
from pathlib import Path

from pydantic import ValidationError

from . import atlas_assembly, atlas_story
from . import atlas_direction as directing
from . import orbital_atlas as atlas
from .director import Context, Direction, Exchange, Kit, prepare_beta, replaceable
from .studio_bridge import CutawayInterval


@dataclass(frozen=True)
class Preparation:
    reason: str
    intervals: tuple[CutawayInterval, ...] = ()
    exchange: Exchange | None = None
    score: directing.Score | atlas_assembly.Film | None = None


def bind_atlas_assets(
    sidecar: dict, *, installed_digest: str, approved_refs: AbstractSet[str]
) -> dict:
    """Before freezing revision, bind only host-approved refs for this package.

    The original sidecar and ZIP stay intact. The host must include the returned
    kit in its revision, since digest alone only identifies the template ZIP.
    """
    if not isinstance(approved_refs, AbstractSet):
        raise TypeError("invalid_registry")
    kit = Kit.model_validate(sidecar)
    if kit.digest != installed_digest:
        raise ValueError("stale_package")
    result = kit.model_dump()
    if kit.motion_policy != "allow_automotion" or "landscape" not in kit.aspects:
        return result
    for item in [
        *atlas.assets(),
        *atlas.assets(directed=True),
        *atlas.assets(canvas=True),
    ]:
        if item["ref"] not in approved_refs:
            continue
        existing = [
            a
            for a in result["assets"]
            if a["id"] == item["id"] or a["ref"] == item["ref"]
        ]
        if existing and existing != [item]:
            raise ValueError("ambiguous_atlas_asset")
        if not existing:
            result["assets"].append(item)
    return result


def _live(shot: str, start: int, end: int) -> dict:
    return {
        "shot": shot,
        "start": start,
        "end": end,
        "mode": "live",
        "asset": None,
        "cue": None,
        "params": {},
        "intent": "preserve",
        "reason": "speaker",
    }


def _plan(ctx: Context, kit: Kit, refs: AbstractSet[str]) -> dict | None:
    registered = {a.id: a.ref for a in kit.assets}
    cues = [c.model_dump() for c in ctx.cues]
    actions = []
    chosen = False
    for shot in ctx.shots:
        insert = None
        if not chosen and replaceable(shot):
            insert = atlas.propose(cues, start=shot.start, end=shot.end)
        if (
            insert is None
            or insert.ref not in refs
            or registered.get("atlas_" + insert.topic) != insert.ref
        ):
            actions.append(_live(shot.id, shot.start, shot.end))
            continue
        if shot.start < insert.start:
            actions.append(_live(shot.id, shot.start, insert.start))
        actions.append(insert.action(shot.id, "atlas_" + insert.topic))
        if insert.end < shot.end:
            actions.append(_live(shot.id, insert.end, shot.end))
        chosen = True
    if not chosen or len(actions) > 128:
        return None
    return {
        "revision": ctx.revision,
        "kit_digest": kit.digest,
        "match": {"ranked": [kit.template], "reason": "host_template"},
        "actions": actions,
    }


def _story_plan(
    ctx: Context, kit: Kit, score: directing.Score | atlas_assembly.Film
) -> dict:
    actions = []
    for shot in ctx.shots:
        cursor = shot.start
        for passage in score.passages:
            if passage.shot != shot.id:
                continue
            if cursor < passage.start:
                actions.append(_live(shot.id, cursor, passage.start))
            item = atlas.AtlasInsert(
                score.topic, passage.start, passage.end, passage.beats[0].cue, passage
            )
            action = item.action(
                shot.id,
                ("canvas_" if passage.side == "canvas" else "directed_") + score.topic,
            )
            action["reason"] = passage.reason
            actions.append(action)
            cursor = passage.end
        if cursor < shot.end:
            actions.append(_live(shot.id, cursor, shot.end))
    return {
        "revision": ctx.revision,
        "kit_digest": kit.digest,
        "match": {"ranked": [kit.template], "reason": "host_template"},
        "actions": actions,
    }


def prepare_atlas(
    *,
    context: dict,
    kit: dict,
    approved_refs: AbstractSet[str],
    measure: Callable[[Direction], list[dict]],
    destination: Path,
    enabled: bool = False,
    director: directing.Director | None = None,
    canvas: bool = False,
    assembly: bool = False,
) -> Preparation:
    """Prepare the whole clip atomically. Never render before checking measured occupancy.

    Pass atlas_direction.vision_director(sheet) or an approved text director
    for registered V2 assets. Set canvas=True for V3 full-frame direction
    with atlas_story.brief and explicit ATLAS_CANVAS registration.
    Additionally set assembly=True to request original 3D geometry and camera
    paths for the installed canvas_assembly renderer only.
    The caller owns the scratch directory for the duration of the splice.
    measure gets the proposed actions to disable decorations during cutaway.
    Return contiguous {start, end, occupied} rows in normalized canvas units.
    Revert to the native template on rejection or if the splice doesn't apply.
    """
    if not enabled:
        return Preparation("disabled")
    if assembly and not canvas:
        return Preparation("no_registered_master")
    try:
        ctx = Context.model_validate(context)
        package = Kit.model_validate(kit)
        if (
            ctx.stage != "layered"
            or ctx.caption_owner != "html_template"
            or not ctx.motion_allowed
            or "cutaway" not in ctx.capabilities
            or package.motion_policy != "allow_automotion"
        ):
            return Preparation("preserve_policy")
        score = None
        if canvas and director is None:
            return Preparation("director_unavailable")
        if director is None:
            plan = _plan(ctx, package, approved_refs)
        else:
            if (
                not isinstance(approved_refs, AbstractSet)
                or (ctx.width, ctx.height) != (1920, 1080)
                or ctx.fps_num != 30 * ctx.fps_den
                or ctx.locked_template not in (None, package.template)
                or ctx.aspect not in package.aspects
                or not ctx.cues
                or not any(replaceable(s) for s in ctx.shots)
            ):
                return Preparation("no_eligible_cutaway")
            registered = {
                a.id: a.ref
                for a in package.assets
                if "cutaway" in a.modes and not a.params
            }
            pool = atlas.ATLAS_CANVAS if canvas else atlas.DIRECTED
            prefix = "canvas_" if canvas else "directed_"
            topics = [
                t
                for t, ref in pool.items()
                if (t == "assembly") == assembly
                and registered.get(prefix + t) == ref
                and ref in approved_refs
            ]
            if not topics:
                return Preparation("no_registered_master")
            if not (
                atlas_assembly.windows(ctx)
                if assembly
                else directing.eligible(ctx, topics)
            ):
                return Preparation("no_eligible_cutaway")
            try:
                brief = atlas_story.brief if canvas else directing.brief
                raw = director(
                    atlas_assembly.brief(ctx) if assembly else brief(ctx, topics)
                )
            except Exception:  # noqa: BLE001 - optional provider boundary
                return Preparation("director_unavailable")
            compile_plan = (
                atlas_story.compile_story if canvas else directing.compile_edit
            )
            score = (
                atlas_assembly.compile_assembly(ctx, raw)
                if assembly
                else compile_plan(ctx, raw, topics)
            )
            if not score.passages:
                return Preparation("director_preserved", score=score)
            plan = _story_plan(ctx, package, score)
        if plan is None:
            return Preparation("no_eligible_cutaway")
        direction = prepare_beta(
            protocol="autoclip.motion/0.1",
            context=context,
            kit=kit,
            plan=plan,
            approved_refs=approved_refs,
        )
        cuts = [a for a in direction.plan.actions if a.mode == "cutaway"]
        if len(cuts) != (len(score.passages) if score else 1):
            return Preparation("preserve_policy")
        registered_refs = {a.id: a.ref for a in direction.kit.assets}
        inserts = [
            atlas.resolve_insert(
                cut.model_dump(),
                registered_ref=registered_refs[cut.asset],
                clock=context,
                passage=score.passages[i] if score else None,
            )
            for i, cut in enumerate(cuts)
        ]
        # Browser adapters can raise their own driver errors. Keep this guard
        # local to the optional callback, outside the main export pipeline.
        try:
            reports = measure(direction.model_copy(deep=True))
        except Exception:  # noqa: BLE001 - isolate optional host driver failures
            return Preparation("measurement_failed")
        exchange = Exchange(
            **direction.model_dump(),
            checks=[
                {
                    **row,
                    "effect_bounds": atlas.effect_bounds(
                        directed=score is not None, canvas=canvas
                    ),
                }
                for row in reports
            ],
            receipt=None,
        )
    except ValidationError as exc:
        code = exc.errors(include_input=False)[0].get("ctx", {}).get("error")
        if str(code) in {
            "collision",
            "unknown_occupancy",
            "missing_checks",
            "check_range",
        }:
            return Preparation(str(code))
        return Preparation("invalid_direction")
    except (ValueError, TypeError, OSError, RuntimeError):
        return Preparation("preflight_failed")

    intervals = []
    try:
        for i, (insert, cut) in enumerate(zip(inserts, cuts, strict=True)):
            path = (
                destination
                if not i
                else destination.with_name(
                    f"{destination.stem}-{i}{destination.suffix}"
                )
            )
            atlas.render_insert(insert, path)
            intervals.append(
                CutawayInterval(
                    insert.start, insert.end, path, cut.shot, insert.ref, f"cut_{i}"
                )
            )
    except (OSError, RuntimeError):
        for iv in intervals:
            iv.video_path.unlink(missing_ok=True)
        return Preparation("atlas_render_failed")
    return Preparation("prepared", tuple(intervals), exchange, score)
