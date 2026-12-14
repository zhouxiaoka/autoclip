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

## Limits

Only a single unsigned whole percentage per line or a directly highlighted phrase is eligible.
No general chart synthesis, semantic inference, speaker recognition, automatic reservation
discovery or new timeline controls. The accent is the only cloned style token applied so far.
The renderer still needs visual review over actual footage for contrast and face collisions.
Before connecting to normal exports, bind revisions to the source draft, derive occupied
intervals from the composition, and give preview and export one shared compiled plan.

Run `python -m pytest -q backend/tests/test_motion_document.py` to cover source binding, empty
plans, edit validation, repeated scenes, cut boundaries, and both canvas sizes.
