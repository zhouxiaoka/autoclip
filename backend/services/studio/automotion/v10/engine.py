"""AutoMotion v10.1 Production Engine (`AutoMotionV10Engine`).

Bridges ``studio_bridge.apply_automotion_post_packaging`` to the 4-layer v10
plugin kernel (ProfileRegistry -> BlockRegistry -> TimelineSignals ->
AutoMotionOrchestrator -> FFmpeg Compositor).

Strict portable-Python contract: zero top-level ``numpy``, ``PIL``, or ``cv2``
imports. Missing optional runtimes raise ``ModuleNotFoundError`` inside
``run_clip`` so ``studio_bridge`` catches it cleanly as ``runtime_missing``.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
import re
import tempfile
from typing import Any

from backend.services.studio.automotion.v10.compositor import composite_timeline
from backend.services.studio.automotion.v10.orchestrator import AutoMotionOrchestrator
from backend.services.studio.automotion.v10.profile import ProfileRegistry
from backend.services.studio.automotion.v10.registry import (
    GLOBAL_BLOCK_REGISTRY,
    AspectMode,
    BlockContext,
    BlockSpec,
    LayerArtifact,
)
from backend.services.studio.automotion.v10.signals import (
    AsrCue,
    TimelineSignals,
    extract_signals_from_video,
)

_SRT_TIME_RE = re.compile(
    r"(\d{1,2}):(\d{2}):(\d{2})[,.](\d{1,3})\s*-->\s*(\d{1,2}):(\d{2}):(\d{2})[,.](\d{1,3})"
)


def _to_seconds(h: str, m: str, s: str, ms: str) -> float:
    return int(h) * 3600.0 + int(m) * 60.0 + int(s) + int(ms.ljust(3, "0")[:3]) / 1000.0


def parse_srt_to_asr_cues(srt_path: Path | None) -> list[AsrCue]:
    """Parse an SRT file into ``AsrCue`` entries using pure stdlib."""
    if srt_path is None:
        return []
    path = Path(srt_path)
    if not path.is_file():
        return []
    try:
        raw = path.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return []

    cues: list[AsrCue] = []
    for block in re.split(r"\r?\n\s*\r?\n", raw.strip()):
        lines = [ln.strip() for ln in block.splitlines() if ln.strip()]
        if len(lines) < 2:
            continue
        match_idx = -1
        match_obj = None
        for idx, line in enumerate(lines):
            m = _SRT_TIME_RE.search(line)
            if m:
                match_idx = idx
                match_obj = m
                break
        if match_obj is None:
            continue
        start = _to_seconds(*match_obj.groups()[:4])
        end = _to_seconds(*match_obj.groups()[4:])
        text = " ".join(lines[match_idx + 1 :]).strip()
        if text and end > start:
            cues.append(AsrCue(start=start, end=end, text=text))
    return cues


def _infer_aspect(width: int, height: int) -> AspectMode:
    if height > width:
        return "9:16"
    if abs(width - height) <= max(16, int(width * 0.08)):
        return "1:1"
    return "16:9"


def _select_profile_id(signals: TimelineSignals, requested: str | None) -> str:
    if requested:
        return requested
    if signals.is_single_camera_static and signals.duration_sec >= 25.0:
        return "interview"
    return "explainer"


def build_default_proposals(
    signals: TimelineSignals,
    *,
    title: str = "",
) -> list[BlockSpec]:
    """Synthesize conservative, pure-local visual block proposals from title & ASR.

    Never hardcodes external B-Roll file paths; external B-Roll is only used when
    explicitly provided via ``proposed_specs`` with a valid ``broll_path``.
    """
    dur = signals.duration_sec
    if dur < 6.0:
        return []

    proposals: list[BlockSpec] = []
    headline = (title or "").strip()
    if not headline and signals.asr_cues:
        headline = signals.asr_cues[0].text[:48].strip()
    if not headline:
        headline = "KEY INSIGHT"

    # 1. Opening in-frame thesis card (pure local, face-aware OTS / crown-safe)
    card_start = min(1.5, max(0.4, dur * 0.05))
    card_end = min(dur - 1.0, card_start + 3.6)
    if card_end - card_start >= 1.5:
        proposals.append(
            BlockSpec(
                kind="inframe_card",
                start=round(card_start, 2),
                end=round(card_end, 2),
                params={
                    "tag": "KEY TAKEAWAY",
                    "title": headline[:48],
                    "accent_rgb": (245, 184, 58),
                },
            )
        )

    # 2. Mid-clip editorial quote highlight when ASR cues exist and clip is long enough
    if dur >= 14.0 and signals.asr_cues:
        mid_t = dur * 0.45
        mid_cue = min(signals.asr_cues, key=lambda c: abs((c.start + c.end) * 0.5 - mid_t))
        quote = mid_cue.text.strip()
        if len(quote) >= 8:
            doc_start = max(card_end + 1.2, min(dur - 4.2, mid_cue.start))
            doc_end = min(dur - 1.2, doc_start + 3.2)
            if doc_end - doc_start >= 1.8:
                highlight = quote[: max(6, min(18, len(quote) // 2))].strip()
                proposals.append(
                    BlockSpec(
                        kind="doc_highlight",
                        start=round(doc_start, 2),
                        end=round(doc_end, 2),
                        params={
                            "source": "EDITORIAL QUOTE",
                            "headline": (title or "").strip()[:48],
                            "quote": quote[:120],
                            "highlight": highlight,
                        },
                    )
                )

    # 3. Closing face-first punch-in (pure local camera zoom)
    if dur >= 12.0:
        last_end = proposals[-1].end if proposals else 0.0
        cut_start = max(last_end + 1.2, dur * 0.72)
        cut_end = min(dur - 0.5, cut_start + 3.0)
        if cut_end - cut_start >= 1.5:
            proposals.append(
                BlockSpec(
                    kind="clean_face_cut",
                    start=round(cut_start, 2),
                    end=round(cut_end, 2),
                    params={"zoom": 1.08},
                )
            )

    return proposals


_PENDING_BROLL_SENTINEL = "__pending_generative_broll__"


def _hydrate_generative_broll_specs(
    specs: list[BlockSpec],
    *,
    aspect: AspectMode,
    provider_id: str,
    budget: Any | None = None,
    cache_dir: Path | None = None,
) -> list[BlockSpec]:
    """Resolve ONLY planning-eligible ``broll_prompt`` specs through VideoGenRouter.

    Never hardcodes any vendor; uses the router's persistent cache when ``cache_dir``
    is None. Drops any unresolved B-Roll spec cleanly so pure-local blocks still render.
    """
    import backend.services.video_gen.providers  # noqa: F401, PLC0415
    from backend.services.studio.automotion.v10.semantic_director import has_banned_abstract_cliche  # noqa: PLC0415
    from backend.services.video_gen import VideoGenRouter  # noqa: PLC0415

    router = VideoGenRouter()
    hydrated: list[BlockSpec] = []
    for spec in specs:
        if spec.kind != "dynamic_broll" or spec.params.get("broll_path") != _PENDING_BROLL_SENTINEL:
            hydrated.append(spec)
            continue
        prompt = str(spec.params.get("broll_prompt") or "").strip()
        if not prompt or has_banned_abstract_cliche(prompt):
            continue
        duration_sec = max(4, min(10, int(round(spec.duration))))
        broll_path = router.try_generate_broll(
            prompt,
            duration_sec=duration_sec,
            ratio=aspect,
            resolution=str(spec.params.get("broll_resolution") or "768p"),
            provider_id=provider_id,
            model=spec.params.get("broll_model"),
            cache_dir=cache_dir,
            budget=budget,
        )
        if broll_path is None:
            continue
        next_params = dict(spec.params)
        next_params["broll_path"] = str(broll_path)
        hydrated.append(
            BlockSpec(
                kind=spec.kind,
                start=spec.start,
                end=spec.end,
                params=next_params,
                j_cut_lead_sec=spec.j_cut_lead_sec,
                l_cut_lag_sec=spec.l_cut_lag_sec,
            )
        )
    return hydrated


@dataclass
class AutoMotionV10RunResult:
    approved_artifacts: list[LayerArtifact] = field(default_factory=list)
    output_mp4_path: str = ""
    profile_id: str = "explainer"
    guardrail_log: list[dict[str, Any]] = field(default_factory=list)
    sfx_budget_used: int = 0


class AutoMotionV10Engine:
    """Production AutoMotion v10.1 engine with zero top-level native deps."""

    def __init__(
        self,
        *,
        profile_registry: ProfileRegistry | None = None,
        orchestrator: AutoMotionOrchestrator | None = None,
    ) -> None:
        self._profile_registry = profile_registry or ProfileRegistry()
        self._orchestrator = orchestrator or AutoMotionOrchestrator(GLOBAL_BLOCK_REGISTRY)

    def run_clip(
        self,
        video_path: Path | str,
        srt_path: Path | str | None = None,
        output_mp4_path: Path | str | None = None,
        work_dir: Path | str | None = None,
        title: str = "",
        language: str = "",
        render_timeline_sheet: bool = False,
        burn_captions: bool = True,
        profile_id: str | None = None,
        proposed_specs: list[BlockSpec] | None = None,
        broll_provider_id: str | None = None,
        broll_budget: Any | None = None,
    ) -> AutoMotionV10RunResult:
        del language, render_timeline_sheet  # reserved for interface parity

        # Register all 5 production visual blocks (pure Python, zero numpy/PIL/cv2 imports)
        import backend.services.studio.automotion.v10.blocks  # noqa: F401, PLC0415

        src = Path(video_path)
        if not src.is_file():
            raise FileNotFoundError(f"AutoMotion v10 input video not found: {src}")

        out_path = Path(output_mp4_path) if output_mp4_path else src.with_suffix(".v10.mp4")
        resolved_work_dir = (
            Path(work_dir)
            if work_dir is not None
            else Path(tempfile.mkdtemp(prefix="automotion_v10_", dir=str(out_path.parent)))
        )
        resolved_work_dir.mkdir(parents=True, exist_ok=True)

        asr_cues = parse_srt_to_asr_cues(Path(srt_path) if srt_path else None)
        signals = extract_signals_from_video(src, asr_cues=asr_cues)
        aspect = _infer_aspect(signals.width, signals.height)

        selected_profile_id = _select_profile_id(signals, profile_id)
        if selected_profile_id not in self._profile_registry.list_ids():
            selected_profile_id = "explainer"
        profile = self._profile_registry.get(selected_profile_id)

        specs = (
            list(proposed_specs)
            if proposed_specs is not None
            else build_default_proposals(signals, title=title)
        )
        if broll_provider_id:
            # Preflight planning guards BEFORE paid generation so dropped/sacred-window
            # B-Roll specs never trigger unnecessary provider calls.
            preflight_specs = [
                BlockSpec(
                    kind=s.kind,
                    start=s.start,
                    end=s.end,
                    params={**s.params, "broll_path": _PENDING_BROLL_SENTINEL},
                    j_cut_lead_sec=s.j_cut_lead_sec,
                    l_cut_lag_sec=s.l_cut_lag_sec,
                )
                if (s.kind == "dynamic_broll" and not s.params.get("broll_path") and s.params.get("broll_prompt"))
                else s
                for s in specs
            ]
            plan = self._orchestrator.plan(profile, signals, preflight_specs, aspect=aspect)
            plan.accepted_specs = _hydrate_generative_broll_specs(
                plan.accepted_specs,
                aspect=aspect,
                provider_id=broll_provider_id,
                budget=broll_budget,
                cache_dir=None,
            )
        else:
            plan = self._orchestrator.plan(profile, signals, specs, aspect=aspect)
        if not plan.accepted_specs:
            return AutoMotionV10RunResult(
                approved_artifacts=[],
                output_mp4_path="",
                profile_id=profile.id,
                guardrail_log=plan.guardrail_log,
                sfx_budget_used=0,
            )

        ctx = BlockContext(
            width=signals.width,
            height=signals.height,
            aspect=aspect,
            fps=signals.fps,
            signals=signals,
            profile=profile,
            source_video=src,
            work_dir=resolved_work_dir,
        )
        artifacts = self._orchestrator.render_artifacts(ctx, plan)
        rendered_artifacts = [
            a for a in artifacts if a.mode == "camera_zoom" or (a.path is not None and a.path.is_file())
        ]
        if not rendered_artifacts:
            return AutoMotionV10RunResult(
                approved_artifacts=[],
                output_mp4_path="",
                profile_id=profile.id,
                guardrail_log=plan.guardrail_log,
                sfx_budget_used=plan.sfx_budget_used,
            )

        srt_file = Path(srt_path) if srt_path else None
        burn_srt = srt_file if (burn_captions and srt_file is not None and srt_file.is_file()) else None
        final_path = composite_timeline(ctx, rendered_artifacts, out_path, burn_srt_path=burn_srt)
        return AutoMotionV10RunResult(
            approved_artifacts=rendered_artifacts,
            output_mp4_path=str(final_path),
            profile_id=profile.id,
            guardrail_log=plan.guardrail_log,
            sfx_budget_used=plan.sfx_budget_used,
        )
