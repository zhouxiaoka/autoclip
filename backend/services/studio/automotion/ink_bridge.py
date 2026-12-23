"""Side-effect free preflight and direction. Only render() creates media."""

from __future__ import annotations

import hashlib
import json
import math
from concurrent.futures import Future
from contextvars import copy_context
from dataclasses import asdict, dataclass, field
from threading import BoundedSemaphore, Thread
from time import monotonic
from typing import Literal

from . import infographic as am
from . import ink_provider, ink_render
from .director import replaceable
from .ink_context import ClipContext, freeze

# A hung third-party synchronous callback cannot be forcibly interrupted.
# Bound orphan work and never let a late response create files or a receipt.
_slots = BoundedSemaphore(4)


@dataclass(frozen=True)
class RenderReceipt:
    """Preparation only. The Studio hook remains the sole final export authority."""

    status: Literal["enhanced", "kept_live", "fallback"]
    reason: str
    elapsed_ms: int
    revision: str | None = None
    template_id: str | None = None
    tokens_digest: str | None = None
    phase: Literal["prepare"] = "prepare"

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass(frozen=True)
class InkPreparation:
    receipt: RenderReceipt
    _plan: am.Result | None = field(default=None, repr=False)
    _theme: dict | None = field(default=None, repr=False)

    @property
    def windows(self):
        return (
            tuple((cut.window.start, cut.window.end) for cut in self._plan.cuts)
            if self._plan
            else ()
        )

    def render(self, *, measure, folder) -> ink_render.Prepared:
        """Explicit worker step. Measure actual HTML layers before rendering."""
        if self._plan is None:
            return ink_render.Prepared(self.receipt.reason)
        return ink_render._materialize(self._plan, self._theme, measure, folder)


def _prepare(c, tokens, llm_call, start, deadline):
    revision = digest = theme = None

    def done(status, reason, result=None):
        receipt = RenderReceipt(
            status,
            reason,
            int((monotonic() - start) * 1000),
            revision,
            c.template_id,
            digest,
        )
        return InkPreparation(receipt, result, theme if result else None)

    if (
        not c.llm_policy.allow_cloud_llm
        or not c.llm_policy.max_calls
        or not c.budget.max_cutaways
    ):
        return done("kept_live", "disabled")
    ctx, blocked = freeze(c)
    if ctx.stage != "layered":
        return done("kept_live", "packaged_stage_preserved")
    if not ctx.motion_allowed or ctx.timing == "none" or not ctx.cues:
        return done("kept_live", "disabled")
    if not any(map(replaceable, ctx.shots)):
        reason = "no_window"
        if any(s.manual for s in ctx.shots):
            reason = "manual_preserved"
        elif any(s.narrative_role == "demo" or s.protected_regions for s in ctx.shots):
            reason = "demo_preserved"
        return done("kept_live", reason)
    portrait = ctx.aspect == "portrait"
    if (ctx.width, ctx.height) != ((1080, 1920) if portrait else (1920, 1080)):
        return done("kept_live", "unsupported_canvas")
    template = c.template_id
    expected = "landscape" if template == "editorial_landscape" else "portrait"
    if template not in ink_render.THEMES or ctx.aspect != expected:
        return done("kept_live", "unsupported_template")

    try:
        if isinstance(tokens, dict) and "design_tokens" in tokens:
            tokens = tokens["design_tokens"]
            if tokens is None:
                return done("fallback", "invalid_design_tokens")
        safe = c.caption_safe_rect.model_dump() if c.caption_safe_rect else None
        theme = ink_render._theme(template, portrait, tokens, safe)
    except (KeyError, TypeError, ValueError, OverflowError):
        return done("fallback", "invalid_design_tokens")
    digest = theme["digest"]
    payload = [
        ctx.model_dump(),
        template,
        c.template_digest,
        digest,
        safe,
        c.budget.model_dump(),
    ]
    if blocked:
        payload.append(sorted(blocked))
    revision = hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    ctx.revision = revision
    kit = {
        "template": template,
        "package_version": "1.0.0",
        "digest": c.template_digest,
        "aspects": [ctx.aspect],
        "motion_policy": "allow_automotion",
        "assets": [
            {
                "id": "ink",
                "ref": am.ASSET,
                "modes": ["cutaway"],
                "anchor_x": 0.5,
                "anchor_y": 0.4,
                "params": {},
            }
        ],
    }
    error = None

    def direct(prompt, data):
        nonlocal error
        try:
            raw = ink_provider.invoke(llm_call, prompt, data, deadline)
        except TimeoutError:
            error = "llm_timeout"
        except TypeError:
            # Never misclassify Python/SDK signature TypeErrors (e.g. duplicate 'timeout' kwarg) as network llm_timeout.
            error = "llm_error"
        except Exception as exc:  # noqa: BLE001 - upstream SDK boundary
            if getattr(exc, "code", None) == "llm_not_configured":
                error = "llm_not_configured"
                return {"scenes": []}
            from backend.core.upstream_errors import (
                UpstreamErrorType,
                classify_exception,
            )

            error = {
                UpstreamErrorType.TIMEOUT: "llm_timeout",
                UpstreamErrorType.INSUFFICIENT_QUOTA: "llm_quota_exceeded",
            }.get(classify_exception(exc).error_type, "llm_error")
        else:
            if monotonic() >= deadline:
                error = "llm_timeout"
            else:
                try:
                    return ink_provider.decision(raw)
                except (
                    ValueError,
                    TypeError,
                    KeyError,
                    AttributeError,
                    RecursionError,
                ):
                    error = "schema_invalid"
        return {"scenes": []}

    result = am.direct(
        context=ctx.model_dump(),
        kit=kit,
        approved_refs={am.ASSET},
        director=direct,
        enabled=True,
        budget=c.budget,
        context_only=blocked,
    )
    if error:
        return done("kept_live" if error == "llm_timeout" else "fallback", error)
    if result.status == "planned":
        return done("enhanced", "ok", result)
    if result.status in ("keep_live", "no_window", "preserve_policy"):
        return done(
            "kept_live",
            "no_cutaway_needed" if result.status == "keep_live" else result.status,
        )
    return done("fallback", "schema_invalid")


def prepare_ink_cutaways(
    clip_context, design_tokens, llm_call, budget_sec=25.0
) -> InkPreparation:
    """Plan once, with a hard caller deadline. No browser, disk IO or host writes."""
    start = monotonic()

    def stop(status, reason):
        return InkPreparation(
            RenderReceipt(status, reason, int((monotonic() - start) * 1000))
        )

    if type(budget_sec) not in (int, float) or (
        isinstance(budget_sec, float) and not math.isfinite(budget_sec)
    ):
        return stop("fallback", "invalid_budget")
    if budget_sec <= 0:
        return stop("kept_live", "llm_timeout")
    try:
        c = ClipContext.model_validate(clip_context)
    except (ValueError, TypeError):
        return stop("fallback", "invalid_context")
    deadline = start + min(25.0, budget_sec, c.llm_policy.timeout_s)
    if monotonic() >= deadline:
        return stop("kept_live", "llm_timeout")
    if not _slots.acquire(blocking=False):
        return stop("kept_live", "busy")
    future = Future()

    def run():
        try:
            future.set_result(_prepare(c, design_tokens, llm_call, start, deadline))
        except Exception:  # noqa: BLE001 - never leak private worker exceptions to the host
            future.set_result(stop("fallback", "invalid_context"))
        finally:
            _slots.release()

    try:
        Thread(
            target=copy_context().run, args=(run,), daemon=True, name="ink-director"
        ).start()
    except RuntimeError:
        _slots.release()
        return stop("fallback", "worker_unavailable")
    try:
        output = future.result(timeout=max(0.0, deadline - monotonic()))
        if monotonic() < deadline:
            return output
    except TimeoutError:
        pass
    return stop("kept_live", "llm_timeout")
