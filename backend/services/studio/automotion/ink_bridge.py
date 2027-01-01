"""Side-effect free preflight and direction. Only render() creates media."""

from __future__ import annotations

import hashlib
import json
import logging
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
logger = logging.getLogger("backend.services.studio.automotion.ink_bridge")
DEFAULT_INK_BUDGET_SEC = 40.0
_REPAIR_MIN_REMAINING_SEC = 12.0
_NON_REPAIRABLE_PARSE_DETAILS = frozenset({
    "duplicate_key",
    "unfinished_reasoning",
    "large_response",
    "incomplete",
    "refused",
    "non_text",
    "invalid_message",
    "invalid_response",
})
_REPAIR_HINTS: dict[str, str] = {
    "invalid_json": "Output one valid JSON object only with no extra text.",
    "schema_validation_error": "Match the exact JSON schema: scenes[].{window, kind, relation, beats:[{cue, label}], reason}.",
    "missing_quote": "Every beat.label MUST be an exact contiguous substring copied verbatim from its cited cue (for bilingual cues, copy from ONE language only — either English OR Chinese, never mix or paraphrase).",
    "wrong_cue": "Cite the exact cue ID where beat.label begins.",
    "too_verbose": "Keep each beat.label to 1-4 English words or at most 8 Chinese characters.",
    "incomplete_label": "Use complete standalone phrases (no pronouns like 'this'/'这个', no list markers, no trailing prepositions).",
    "echo": "Extract a concise key phrase rather than repeating the entire subtitle sentence.",
    "bad_relation": "Switch to a legal kind/relation pair with matching beat count: contrast/pair (exact 2 beats), process/parts or sequence (2-3 beats), or metric/focus (1-2 beats with a real number).",
    "missing_metric": "If the cue has no explicit number+unit, DO NOT use kind='metric'; switch to kind='contrast' (relation='pair', 2 verbatim beats) or kind='process' (relation='parts', 2-3 verbatim beats).",
    "missing_negation": "Preserve negations (e.g. 'not', '没有', '不是') from the cue in beat.label.",
    "missing_limit": "Preserve numeric qualifiers (e.g. 'about', 'up to', '约', '超过') adjacent to numbers.",
    "missing_unit": "Include the unit (e.g. '%', 'million', '亿') right after the number.",
    "insufficient_read_time": "Pick beats from label_cues earlier in the window so viewers have time to read them.",
    "missing_anchor": "When recalling an earlier cue, include a beat anchored in the window's first cue.",
    "crowded": "If using 2 scenes, separate their windows by at least 4 seconds, or output 1 scene.",
    "repeated": "Do not repeat the same beat label across scenes.",
}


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
    detail_reason: str | None = None
    candidate_windows: int = 0
    repair_attempted: bool = False
    repair_succeeded: bool = False

    def to_dict(self) -> dict:
        out = asdict(self)
        if out.get("detail_reason") is None:
            out.pop("detail_reason", None)
        return out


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

    def render(
        self,
        *,
        measure,
        folder,
        render_mode: str = "cutaway_fullscreen",
        overlay_boxes: dict | None = None,
        overlay_box_solver=None,
        style_override: dict | None = None,
    ) -> ink_render.Prepared:
        """Explicit worker step. Measure actual HTML layers before rendering."""
        if self._plan is None:
            return ink_render.Prepared(self.receipt.reason)
        return ink_render._materialize(
            self._plan,
            self._theme,
            measure,
            folder,
            render_mode=render_mode,
            overlay_boxes=overlay_boxes,
            overlay_box_solver=overlay_box_solver,
            style_override=style_override,
        )


@dataclass
class _Progress:
    # One worker writes once before dispatch. The deadline path can read
    # this snapshot without waiting for an unresponsive provider.
    candidate_windows: int = 0
    repair_attempted: bool = False


def _prepare(c, tokens, llm_call, start, deadline, progress):
    revision = digest = theme = None

    def done(
        status,
        reason,
        result=None,
        *,
        detail_reason: str | None = None,
        repair_attempted: bool = False,
        repair_succeeded: bool = False,
    ):
        receipt = RenderReceipt(
            status,
            reason,
            int((monotonic() - start) * 1000),
            revision,
            c.template_id,
            digest,
            detail_reason=detail_reason,
            candidate_windows=progress.candidate_windows,
            repair_attempted=repair_attempted,
            repair_succeeded=repair_succeeded,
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
    if not ctx.motion_allowed:
        return done("kept_live", "disabled", detail_reason="motion_disallowed")
    if ctx.timing == "none":
        return done("kept_live", "disabled", detail_reason="timing_none")
    if not ctx.cues:
        return done("kept_live", "no_cues", detail_reason="no_overlapping_cues")
    if not any(map(replaceable, ctx.shots)):
        reason = "no_window"
        detail = None
        if any(s.manual for s in ctx.shots):
            reason = "manual_preserved"
        elif any(s.narrative_role == "demo" or s.protected_regions for s in ctx.shots):
            reason = "demo_preserved"
        else:
            detail = am._classify_no_window(ctx, c.budget, blocked)
        return done("kept_live", reason, detail_reason=detail)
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
    error_detail: str | None = None
    calls_made = 0
    last_decision_obj = None

    def _run_director_call(prompt_text, data):
        nonlocal error, error_detail, calls_made, last_decision_obj
        error = None
        error_detail = None
        calls_made += 1
        progress.candidate_windows = len(data["windows"])
        try:
            from backend.core import llm_usage

            llm_usage.set_last_finish_reason(None)
        except Exception:  # noqa: BLE001
            llm_usage = None  # type: ignore[assignment]
        try:
            raw = ink_provider.invoke(llm_call, prompt_text, data, deadline)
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
                finish_reason = llm_usage.last_finish_reason() if llm_usage is not None else None
                if finish_reason in ("length", "max_tokens"):
                    error = "schema_invalid"
                    error_detail = "incomplete"
                elif finish_reason in ("content_filter", "safety", "recitation", "refusal"):
                    error = "schema_invalid"
                    error_detail = "refused"
                else:
                    try:
                        parsed = ink_provider.decision(raw)
                        last_decision_obj = parsed
                        return parsed
                    except (
                        ValueError,
                        TypeError,
                        KeyError,
                        AttributeError,
                        RecursionError,
                    ) as exc:
                        error = "schema_invalid"
                        if isinstance(exc, json.JSONDecodeError):
                            error_detail = "invalid_json"
                        else:
                            msg = str(exc).strip()
                            error_detail = msg[:80] if msg else type(exc).__name__
                        logger.info(
                            "AutoMotion ink decision parse rejected: template=%s detail=%s",
                            template,
                            error_detail,
                        )
        return {"scenes": []}

    result = am.direct(
        context=ctx.model_dump(),
        kit=kit,
        approved_refs={am.ASSET},
        director=_run_director_call,
        enabled=True,
        budget=c.budget,
        context_only=blocked,
        repair=True,
    )

    # Tier 2: budget-gated single self-healing retry ONLY on repairable schema_invalid
    # when caller opted into max_calls >= 2 and >= 12s budget remains.
    repair_attempted = bool(result.repaired)
    if repair_attempted:
        progress.repair_attempted = True
    repair_succeeded = bool(result.repaired) if result.status == "planned" else False
    is_repairable_failure = (
        (error == "schema_invalid" and (error_detail or "") not in _NON_REPAIRABLE_PARSE_DETAILS)
        or (error is None and result.status == "invalid_design")
    )
    if (
        is_repairable_failure
        and calls_made == 1
        and c.llm_policy.max_calls >= 2
        and (deadline - monotonic()) >= _REPAIR_MIN_REMAINING_SEC
    ):
        fail_code = error_detail if error == "schema_invalid" else (result.detail_reason or "schema_validation_error")
        hint = _REPAIR_HINTS.get(str(fail_code or ""), _REPAIR_HINTS["schema_validation_error"])
        fail_ctx = am.last_failure_context()
        offending_label = (
            str(fail_ctx.get("label") or "").strip()
            if fail_ctx.get("code") == fail_code
            else ""
        )
        prev_snippet = ""
        if last_decision_obj is not None:
            try:
                prev_snippet = json.dumps(last_decision_obj, ensure_ascii=False, separators=(",", ":"))[:800]
            except Exception:  # noqa: BLE001
                prev_snippet = ""
        repair_attempted = True
        progress.repair_attempted = True

        def _repair_director(prompt_text, data):
            extra_parts = [f"REPAIR REQUIRED: Previous output was rejected ({fail_code})."]
            if offending_label:
                extra_parts.append(f"Offending label: {offending_label!r}.")
            if prev_snippet:
                extra_parts.append(f"Previous rejected JSON: {prev_snippet}")
            extra_parts.append(f"{hint} Fix ONLY the offending label(s)/field(s) or drop that scene. Output ONLY the fixed JSON object.")
            repair_prompt = f"{prompt_text}\n\n" + "\n".join(extra_parts)
            return _run_director_call(repair_prompt, data)

        result = am.direct(
            context=ctx.model_dump(),
            kit=kit,
            approved_refs={am.ASSET},
            director=_repair_director,
            enabled=True,
            budget=c.budget,
            context_only=blocked,
            repair=True,
        )
        if not error and result.status == "planned":
            repair_succeeded = True

    if error:
        return done(
            "kept_live" if error == "llm_timeout" else "fallback",
            error,
            detail_reason=error_detail,
            repair_attempted=repair_attempted,
            repair_succeeded=False,
        )
    if result.status == "planned":
        return done(
            "enhanced",
            "ok",
            result,
            detail_reason=result.detail_reason,
            repair_attempted=repair_attempted,
            repair_succeeded=repair_succeeded,
        )
    if result.status in ("keep_live", "no_window", "preserve_policy"):
        return done(
            "kept_live",
            "no_cutaway_needed" if result.status == "keep_live" else result.status,
            detail_reason="model_kept_live" if result.status == "keep_live" else result.detail_reason,
            repair_attempted=repair_attempted,
            repair_succeeded=False,
        )
    detail = result.detail_reason or result.status
    logger.info(
        "AutoMotion ink design rejected: template=%s status=%s detail=%s",
        template,
        result.status,
        detail,
    )
    return done(
        "fallback",
        "schema_invalid",
        detail_reason=detail,
        repair_attempted=repair_attempted,
        repair_succeeded=False,
    )


def prepare_ink_cutaways(
    clip_context, design_tokens, llm_call, budget_sec=DEFAULT_INK_BUDGET_SEC
) -> InkPreparation:
    """Plan once, with a hard caller deadline. No browser, disk IO or host writes."""
    start = monotonic()

    progress = _Progress()

    def stop(status, reason):
        return InkPreparation(
            RenderReceipt(
                status,
                reason,
                int((monotonic() - start) * 1000),
                candidate_windows=progress.candidate_windows,
                repair_attempted=progress.repair_attempted,
                repair_succeeded=False,
            )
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
    deadline = start + min(DEFAULT_INK_BUDGET_SEC, budget_sec, c.llm_policy.timeout_s)
    if monotonic() >= deadline:
        return stop("kept_live", "llm_timeout")
    if not _slots.acquire(blocking=False):
        return stop("kept_live", "busy")
    future = Future()

    def run():
        try:
            future.set_result(
                _prepare(c, design_tokens, llm_call, start, deadline, progress)
            )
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
