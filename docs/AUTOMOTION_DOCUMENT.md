# MotionDocument prototype

Independent experiment. No new default, Labs toggle, export hook or file migration.
The current v11 post-packaging path remains in place. This module does not replace
the editorial recipes in #1101 or require that branch.

## Integration contract

1. After selecting Studio scenes, call `plan_studio_motion(scenes, packaging.cues, style=style, reserved=windows)`.
   Pass the matching checkout's validated StyleDocument. The adapter reuses the frame-aligned
   Studio timeline. It omits partial source cues and maps repeats into separate output intervals.
   Reservations are half-open clip milliseconds supplied by the caller.
2. Keep the returned clip cues with the draft. Persist the plan with
   `model_dump_json()` and reopen via `MotionDocument.model_validate_json(...)`.
   Replan after a recut, cue change or new style selection. The cue digest detects changed
   cue inputs on compile. Reusing stale cue arrays cannot detect a changed draft.
3. The editable document stores timings, reference indices, enabled state, cuts, reservations
   and a validated accent. It does not accept caller-written graphic markup or counter values.
   Declaration order follows the timeline. A visible event must start in its source cue.
   At most one graphic owns the stage at a time. Explicit overlapping edits fail validation.
4. `compile_motion(doc, cues)` reconstructs v11 beats from the source. `render_motion_html`
   takes the local bundled GSAP URI, an existing StyleKit and a target aspect. It emits only
   a transparent graphic layer. No approved events returns None. Studio owns dialogue captions.
   Do not run both the old automatic planner and this one on the same export.

## Draft-bound Studio adapter

Use the opt-in adapter for preview and export. The low-level API above only binds
cues. This adapter also checks the source revision, the full Studio draft including
crop tracks, the selected style and kit, and the effective schedule.

```python
from backend.services.studio.automotion.studio_motion import (
    StudioMotionPlan, prepare_motion, compile_plan,
)

context = dict(source_revision=media_revision, style=style, kit=kit,
               fill=resolved_fill, reserved=other_clip_windows, questions=True)
saved = prepare_motion(draft, **context).model_dump_json()
plan = StudioMotionPlan.model_validate_json(saved)
layer = compile_plan(plan, draft, **context)
```

- The caller supplies a stable media revision and a resolved portrait or landscape
  draft. Refresh context from current inputs before compiling a saved plan. Only
  timing and enabled state are editable. Replan on a revision mismatch.
- Supply the final HTML fill when available. The adapter can derive a default
  v2 fill. It reserves glosses and number holds in output frames, and conservatively
  reserves speaker plates and enabled tags using Studio's source-time mapping.
  Other graphics still require explicit clip windows.
- Pass the same layer HTML to preview and export. Seek via `window.seekTo(seconds)`
  for preview and use `render_html_to_alpha_mov` with the layer's width, height
  and duration in seconds for capture. Empty plans yield no HTML. Keep generated
  HTML local since it references bundled GSAP. Persist the plan only.
- Whole percentages and marked phrases take priority. The optional question pass
  selects at most one short question only when those yielded no events. It groups
  up to three adjacent subtitle pages within one scene and respects speaker labels
  when present. Each page enters on its own timestamp. Approximation and comparison
  guards are lexical and cannot resolve arbitrary context across pages.

## Limits

This remains a Python experiment. Studio UI, draft storage and the normal export
route do not invoke it. Missing speaker labels, incomplete sentences, face clearance,
caption collisions and arbitrary native graphics still require review. No general
chart synthesis or speaker recognition is implemented here. Only the accent is
inherited from the cloned style.

Run `python -m pytest -q backend/tests/test_motion_document.py backend/tests/test_studio_motion.py`
for timeline, evidence, revision, reservation and replay checks.
