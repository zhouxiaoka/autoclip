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

from . import orbital_atlas as atlas
from .director import Context, Direction, Exchange, Kit, prepare_beta, replaceable
from .studio_bridge import CutawayInterval


@dataclass(frozen=True)
class Preparation:
    reason: str
    intervals: tuple[CutawayInterval, ...] = ()
    exchange: Exchange | None = None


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
    for item in atlas.assets():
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


def prepare_atlas(
    *,
    context: dict,
    kit: dict,
    approved_refs: AbstractSet[str],
    measure: Callable[[Direction], list[dict]],
    destination: Path,
    enabled: bool = False,
) -> Preparation:
    """Prepare at most one insert. Never render before checking measured occupancy.

    measure gets the proposed actions to disable decorations during cutaway.
    Return contiguous {start, end, occupied} rows in normalized canvas units.
    Revert to the native template on rejection or if the splice doesn't apply.
    """
    if not enabled:
        return Preparation("disabled")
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
        plan = _plan(ctx, package, approved_refs)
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
        if len(cuts) != 1:
            return Preparation("preserve_policy")
        cut = cuts[0]
        ref = next(a.ref for a in direction.kit.assets if a.id == cut.asset)
        insert = atlas.resolve_insert(
            cut.model_dump(), registered_ref=ref, clock=context
        )
        # Browser adapters can raise their own driver errors. Keep this guard
        # local to the optional callback, outside the main export pipeline.
        try:
            reports = measure(direction.model_copy(deep=True))
        except Exception:  # noqa: BLE001 - isolate optional host driver failures
            return Preparation("measurement_failed")
        exchange = Exchange(
            **direction.model_dump(),
            checks=[{**row, "effect_bounds": atlas.effect_bounds()} for row in reports],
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

    try:
        atlas.render_insert(insert, destination)
    except (OSError, RuntimeError):
        return Preparation("atlas_render_failed")
    interval = CutawayInterval(insert.start, insert.end, destination, cut.shot, ref)
    return Preparation("prepared", (interval,), exchange)
