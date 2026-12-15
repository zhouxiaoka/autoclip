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

## Graphic and camera experiment

Run from the checkout root with a local, constant-frame-rate edit, its matching
Studio draft, a validated StyleDocument and a new output directory.

```sh
python -m scripts.preview_direction plate.mp4 draft.json style-source.json review
```

The input video must already match the edit timeline and canvas. Apply this pass
before the normal caption layer. It is an alternative to the HTML graphics pass.
Do not apply both passes or use this path to override user-edited motion. The
preview tool requires OpenCV, Pillow, NumPy, FFmpeg and the Studio detector assets.
It writes a local direction.json and, only for nonempty plans, preview.mp4.
Optional `--words words.json` maps clip cue indices to arrays of pairs containing
the word onset in output seconds and its text, including punctuation. For example,
`{"0": [[1.0,"We"],[1.15," saw"],[1.55," 25%"]]}`. Word times must reconstruct
the complete cue and lie inside it. Recompile after changing plate, timing or draft.

- `direct` rechecks the plan against current evidence. Its output is an in-memory
  render description. The JSON is for inspection only and is never executed.
- Explicit dates, durations, shares, numeric changes, counts and alternatives drive
  different drawings. A count uses one mark per person, with independent layouts.
  Do not compare the physical area of two different dot grids.
- `scan_plate` uses frame differences and sampled YuNet detections. Stable single
  faces can anchor a push during speech. Camera moves end at shot boundaries.
  Declare existing burned captions in packaging to disable camera cropping.
- `frame_at` is stateless. Both seeking and sequential rendering use the same
  source frame and absolute time. Insets retain the complete source rectangle.

This is a conservative rule-based prototype. There is no general visual reasoning,
screen-content detection, speaker attribution or automatic verification of ASR.
Scene detection is approximate. Embedded graphics can become too small and
coarse or mistranscribed cues can suppress a drawing or change its meaning.
Review source and output together. No new paid service or desktop switch is used.

### Opt-in multimodal direction experiment

Run `python -m scripts.preview_direction plate.mp4 draft.json style.json new_output_dir --vision`
on a clean constant-frame-rate edit aligned to the draft. Use only material approved for
the configured vision provider. This flag sends six sampled JPEGs and timed cue text
to that provider and may incur charges. Omit it for local direction. Desktop export
does not enable this experiment. A failed request or invalid response fails the preview.

The model can abstain or propose up to two cue-bound moves. Local code renders
convergence, branching, pulses, camera moves or an existing evidence-backed diagram.
It checks shot boundaries and reserved intervals and can discard suggestions, e.g.
a push without a stable focus. Face position alone cannot guarantee clearance of
hands or props. Review the rendered frames before using a result.

### Full-edit choreography

Use `--compose` in place of `--vision` to request a single score for a cut up to
600 seconds with 1–240 cues. It sends up to six JPEGs, timed cue text, shot times,
face anchor coordinates and orientation to the configured vision provider. The
optional `--lens-pass` permits another paid text-only request with the proposed
concept, occupied intervals, speech and stable anchors when the first score
contains no camera travel. Avoid it for burned captions. Use a model with enough
output capacity for the full JSON score. No cloud requests are enabled by default.

Each passage binds to a cue and contains polylines or filled polygons with
time-varying origin, scale, angle, opacity and stroke reveal. Points use short-edge
units around a normalized origin. The camera interpolates normalized anchors and
bounded zoom. The renderer accepts no scripts, external assets or custom text.
A local cut, reservation or unsafe lens move can veto the proposal. The person
mask is evaluated on active frames. Seven sample frames per graphic passage
check visible ink before rendering. This is a legibility heuristic and cannot
assess semantic accuracy, fine gestures or overlap with arbitrary screen UI.

Review the local direction.json and preview.mp4. Empty plans produce only the
report. Scores include provider-written descriptions and should stay local.
This CLI experiment does not modify Studio defaults or desktop exports.

### Scene integration and proofing

Add `--proof` to `--compose` to allow one additional vision review. For each retained
passage (up to eight), the configured provider receives the intent, timing, material,
peak zoom and one JPEG showing original and composited frames at three times.
This may incur charges. No review request is sent for empty scores. Use authorized
footage only. Keep direction.json local. It contains the pre-review score,
provider comments and final score. Network and invalid-response errors fail the run.

The score supports opaque flat artwork, projected light with spill, surface pigment
and refractive glass. Depth offsets camera motion relative to the person. Stable
windows permit zoom up to 1.23. Hard subtitles still veto camera travel. A reviewer
may replace geometry within the existing passage, adjust gain, placement and travel
or remove a graphic independently of the camera. Revised passages go through the
local cut, reservation, focus and visibility checks again. Sparse proofs cannot
establish temporal smoothness or guarantee that cropping preserves logos.

### Portrait scene direction

Use `--scenes` instead of `--compose` for a clean 9:16 CFR plate, aligned draft
and style. This experimental CLI mode edits the existing picture. No vector
overlays are generated. It can work without spoken cues.

* With approved public or consented footage, one vision request sends up to six
  contact sheets showing three moments in each of up to 18 sampled shots, plus
  overlapping cue text. Optional `--pair-pass` permits a second billable request
  with the same evidence to select earlier/current visual comparisons.
* The plan binds evidence and editorial purpose to shot indices. Reframing moves
  between estimated subject positions. It does not track objects frame by frame.
  Directional joins use live frames around the cut with a short local time warp.
  Paired views replay a silent earlier detail above the current action. The
  audio timeline is unchanged. Paired views take precedence over competing
  joins or crops on the same shot.
* Burned-caption drafts skip the model. Reserved times, explicit cut boundaries
  and detected stable face anchors constrain edits. Face and text detection
  are incomplete. Review each result for clipped graphics or hands. Empty plans
  produce direction.json only. Use a smaller preview plate if transition
  handles exceed the cache budget. Keep reports and media local.

### Source-grounded director preview

Use the existing preview command with `--director` on a locked portrait CFR edit up to 600 seconds. This experimental mode leaves Studio exports unchanged. It sends up to six contact sheets (up to 18 shots, three samples each) and aligned cue excerpts to the configured vision provider. Use cleared footage only. Requests may incur charges. Mark burned captions in the draft to skip direction and frame transmission in this mode.

The director records a story, visible evidence and purpose per sampled beat. Each shot can retain its framing or use one camera move, an earlier-shot comparison or a vector explanation. Drawing time is relative to its shot. Protected ranges, cuts, detected faces and competing joins constrain compilation. The existing visibility check applies to drawings. This is sparse sampling and can miss text, action or occlusion.

Optional `--proof` sends up to seven additional original/rendered contact sheets and editorial context in one review request when edits survive. Review can remove edits only. An invalid review or transport failure aborts preview. Review samples cannot establish temporal quality or replace human viewing. Inspect `direction.json` for source hash, sampled IDs, proposal, pre-review IDs, rejection reasons and final compiled tracks. No surviving edit means no preview MP4.

In `--director`, a camera edit can set `travel` with `start_scale`, `depart` and `arrive`. The latter two are fractions of shot duration separated by at least 0.35. The existing `scale` is the final magnification. For example, a move from 1.32 to 1.0 between 0.1 and 0.9 reveals context and holds the final view. The compiler limits peak zoom speed to 0.24 scale units per second by moving the initial scale closer to the landing. Review samples the start, midpoint and end of the move with a small margin at shot boundaries. Director proposals without travel start from full frame subject to that limit. Legacy `--scenes` edits without travel retain their original motion.

### Long-form editorial experiment

`short_story.plan_short` takes full ASR rows (consecutive integer index, start/end seconds, text), one highlight start/end in seconds, a caller-supplied text planning function and a draft ID. On explicit invocation the function receives transcript excerpts from up to 25 seconds before and 24 seconds after the candidate as well as the candidate itself. A cloud callback can incur charges. Only use authorized sources. No default workflow calls it.

The result contains a Studio Draft in source time and an ordered visual outline in output time. Each beat links a range of original rows to one anchor row. The compiler requires chronological, distinct ranges, 24–48 seconds of material and at least half of that duration inside the highlight. Adjacent ASR overlaps up to 250 ms are trimmed at the second range. Titles and insights are editorial suggestions. Check meaning, sentence boundaries, timing and framing against the original recording. The outline still requires a renderer. No visuals or captions are generated by this adapter.

### Source-linked diagrams and cutaways

For a local landscape video with an audio track and matching JSON transcript (ordered rows with consecutive integer index, start and end in seconds, and text) run from the checkout with FFmpeg and a configured visual model.

```sh
python -m scripts.preview_short video.mp4 transcript.json new-output-dir --send-to-model
```

This opt-in experiment sends up to 14 sampled 85-second transcript windows for selection. The next request includes selected dialogue and up to 20 ranked excerpt descriptions with three sampled frames each. Each proposed insert can trigger one extra comparison using the cutaway and up to 14 original dialogue rows with frames. These calls may incur charges. Only use cleared sources. No automatic upload of output files. Keep the ledger and previews private.

The local compiler bounds model paths, colors, timing and coordinates. It rejects missing shots and overlapping cutaways. Matching uses transcript terms, so it can miss silent B-roll. A second visual check can reject an insert or align it to a spoken row within that beat. The alternate shot replaces video only. Compare control.mp4 with motion.mp4 and inspect evidence.json for sampled matches and decisions. Fixed portrait layout, estimated caption timing and small diagram labels require human review. Source-embedded captions can duplicate transcript text. This experiment does not change Studio defaults.

### Selective staging

Add `--adaptive` to the experimental `scripts.preview_short` invocation to compare the fixed diagram version (control.mp4) with the adaptive version (motion.mp4). This opts into one more vision request including sampled source shots, proposed diagrams, dialogue and verified cutaway metadata. The local staging.json records observations, decisions, protected horizontal spans, burned-caption flags and the events actually allowed through.

Original means no explanatory overlay or cutaway. Portrait reframing and subtitles can still apply. One primary intervention at most per beat, confidence at least 0.75, with diagram durations between 3 and 8 seconds. Inserts must come from the previous verified list and reuse its timing. A shot's protected span constrains cropping, a diagram temporarily opens space above or below, and embedded dialogue captions suppress additional captions. Source colors diffuse outward and tint transparent diagrams. No persistent headline or summary is painted on the adaptive output.

This is a post-selection filter. Generating rejected diagrams still costs model time. Confidence is self-reported. Sparse visual sampling can miss fast cuts, movement or burned text. More than 36 detected shots disables interventions and uses the full source width. Check the two exports before sharing.

### Detail review (experimental preview only)

The evidence search mixes transcript matches with visually distinct candidates sampled from the same source. Visual similarity proposes shots, it does not establish relevance. Inspect candidate origins and actual insert times separately. The first staging pass can leave a beat untouched. Diagram colors can follow the source and compositions can use an off-center focus.

Use `--details` to enable adaptive staging plus a second pass over free intervals. With a hosted model this can send additional sampled frames from up to 12 shots, verified insert sheets and dialogue to the provider, then up to four extra requests for clean and numbered frames. Use only with consent. The second pass may add a verified insert or a detail outside primary events. A pointer requires a confirmed feature and a continuous local optical flow track. Missing confirmation or a short track suppresses the label. See tracking and details in staging.json. This is not object segmentation. Check for drift, occlusion and misleading labels before using the output.

### Photographic preview

Use `--photographic` with the opt-in short preview to compare the fixed diagrams with a portrait cut driven by real footage. It enables adaptive staging and sends the configured provider one more request with three frames per shot (up to 36 shots), speech evidence and eligible title windows. With `--details`, accepted feature tracks drive a short camera push instead of an arrow. No external artwork is fetched.

The second framing pass can narrow the initial crop. Burned-text shots retain the adaptive framing. An approved diagram window may carry a short title or stay quiet. Titles with new numeric tokens are dropped. Review paraphrases and crops manually, especially moving subjects, unmarked baked captions and wide scenes. Enlarging the 720 × 404 preview cannot recover fine texture. The preview is experimental and does not change Studio exports.

### Spatial preview

The optional `--spatial` flag enables photographic mode plus another provider request with sampled shot triptychs and speech. With consent, use it to explore slow portrait pans, simultaneous crops of distinct subjects and a rotating metal ring for a confirmed part of a whole. The percentage must also match the approved headline and spoken evidence. The model determines the semantics, so check the denominator and do not rely on numeric matching alone.

Look for camera instructions in compiled frames and fractions in staging events. Existing tracked shots and burned text are excluded from the camera pass. Closely spaced pairs, short splits and fast pans fall back to photographic framing. Motion between sampled frames can still clip subjects. The split uses two crops of live footage, with no depth estimation or reconstructed background.

### Foreground preview on macOS

Add `--depth` to enable spatial mode and local person segmentation on macOS 12+ with Clang and a matching macOS SDK. This compiles the bundled Objective-C helper in the preview temporary directory. The additional segmentation step sends no frames over the network. The underlying spatial preview still requires provider consent. Use `--details` as well for a focal accent during verified macro moves.

Only eligible title intervals are sampled. A contiguous usable run must cover at least 80% of the interval and last at least 38 frames at 25 fps. Otherwise the previous layout remains. Inspect compiled frame depth ranges and event focus flags in staging.json. Masks are transient. Check the face and hair boundary, moving props and crop at the bottom. The mask represents people, not scene depth. A missing compiler or failed segmentation helper stops this opt-in preview. Omit the flag to use the previous path.

## Selected clip packaging pilot

Run from the repository root with the backend dependencies, OpenCV, bundled
fonts and FFmpeg installed. This opt-in service takes a selected clip before
packaging. It leaves the current template matcher and desktop defaults intact.
Use a local 16:9 constant-frame-rate MP4 up to ten minutes with MP4-compatible
audio, a UTF-8 JSON array of caption cues in clip seconds and a fresh output
directory. Each cue contains only start, end and text.

```json
[{"start":0,"end":2.4,"text":"What changed?"}]
```

```sh
python -m scripts.automotion_clip source.mp4 cues.json first --send-to-model
python -m scripts.automotion_clip source.mp4 cues.json repeat --replay first/plan.json
```

The first command sends up to 36 sampled frames in one contact sheet and all cue
text to the configured vision provider. Charges may apply. The second uses a
saved plan locally. Keep the original inputs paired with their plan. The schema
checks timing and numeric tokens against overlapping speech, but cannot verify
meaning or establish that a replay belongs to the same clip. Review before use.

The backend entry point is `automotion.clip_package.package`. It saves the
validated plan and the finished 720×1280 clip. A failed job may leave partial
working files in its new directory. The source is read only.

The director receives 24 evenly spaced samples plus up to 12 potential cut
frames with timestamps. It designs up to 48 shots. Each starts at a time in
clip seconds and ends at the next start or clip end. Path keys specify relative
time, source-space center x and y, and visible height in source-height units.
Interpolation eases into each key. Shot boundaries cut immediately. A second
path places two simultaneous views of the same frame in a vertical stack.
The renderer bounds crops, preserves aspect and uses soft background extension
for views taller than the source. The model positions dialogue captions per shot.
The same request designs up to five timed graphic sequences. An empty list
is valid. Paths can trace, fill and interpolate between matching sets of vertices.
The frame coordinate space places marks on the final canvas. The source space
projects labels and geometry through the same crop, pan and background extension
as the video. Source graphics must remain inside one single-view shot. Existing
top and bottom designs and static plates remain replayable.

A single-view shot can request a protected source rectangle. The crop widens
and shifts to keep that area visible. The renderer joins small jumps between
adjacent paths and stabilizes nearby caption baselines. This does not detect
text, remove burned-in captions or track independently moving objects. Check
legibility and graphics against the actual video before sharing. Use fixed-frame-rate input. Variable frame rates are not
detected and may drift against the audio.

Do not layer this pass over existing Studio captions or the v11 overlay.

For a controlled comparison, use the same input, speech, language, title, deck and
audio. Use Studio speaker framing on the template side for a camera comparison. To measure graphic value, replay a copy of the same design with only the scenes list emptied. Keep the original plan frozen. Resolve the baseline with the current media recommendation and template
choice, render with prepare_overlay, and reject fallback. Record missing word
timing and the resolved template. Randomize playback order before looking at
results. Score publication preference separately from exceptional visual quality.
Frame sampling alone cannot establish the quality of motion or rhythm.

### Optional visual review

Add `--finish-with-model` to either mode to request a paid visual pass on
the actual first render. For example, to finish an existing shot plan and
replay that result offline, run these commands in sequence.

```sh
python -m scripts.automotion_clip source.mp4 cues.json refined --replay first/plan.json --finish-with-model
python -m scripts.automotion_clip source.mp4 cues.json local --replay refined/finished.json
```

When there are graphic sequences, the extra request sends five frames per
sequence, overlapping speech and editorial intent to the configured vision
provider. A shot plan with no sequences skips that request and produces only
the regular output. Static legacy plans do not support visual review.
The initial render remains in `first.mp4` if review fails. A successful pass
stores `finished.json` and renders `clip.mp4` from the original source. Review
can replace or omit the illustrations. It keeps the camera, dialogue and
scene intervals fixed. It also blends the crop edges into the vertical matte.
Parts share translation, rotation, scale and opacity keys. Labels remain
upright. The review sees sampled frames and cannot verify continuous movement
or detect every conflict with source text.

### Experimental free animation (CLI only)

For a selected 16:9 CFR clip with timed captions, use a camera plan with shots.
The new path replaces the graphics pass and keeps the camera and dialogue.
It needs Playwright and locally installed Google Chrome with sandbox support
for animated events. No remote assets or model-authored scripts run.

```sh
python -m scripts.automotion_clip input.mp4 cues.json draft --replay camera.json --free-design
python -m scripts.automotion_clip input.mp4 cues.json repeat --replay draft/plan.json --free-replay draft/free.json
```

Only the second command is fully offline. Instead of replaying camera JSON,
`--send-to-model` requests camera direction separately. Even with a local camera
plan, `--free-design` sends a sheet of 24 portrait frames, captions, shot timing
and scene ideas to the configured vision model. Allow sufficient output tokens
for SVG. Optional `--review-free` sends 24 rendered samples, captions and event
reasons for a second decision when graphics exist. These calls may incur fees.
The review may remove whole events, including all of them. Replay the reviewed
version with `approved.json` instead of `free.json`. Inspect the final video for
timing, semantics and occlusion. Failed validation stops export without silently
switching templates. Use a new output directory per attempt.

The model supplies SVG geometry and tween values for up to four events (24 s
combined). Local code reconstructs allowed nodes, drives vendored GSAP with
the clip clock and composites beneath captions. No object tracking or depth
masking is implied. Rendering depends on local browser and font versions.

Use `--boost-free` to add supporting beats. Even with local replay, this
opts into one additional model request if there is room. It includes the
24 projected samples, caption text, shot timing, creative intent and event
reasons. Preserve the primary design in `primary.json`. A gap planner
prioritizes the opening and divides long waits into up to four opportunities.
The model may leave a window quiet. Existing events cannot be moved.
Combined replay accepts up to eight events within the original 24 s budget.
Replay the resulting `free.json` without boost or review to stay offline.
The input clip sets the final cut. Check the last spoken words against
the audio before packaging, since caption end times can be inaccurate.
On a replay that already has five or more events, another explicit boost
targets only gaps longer than 11 seconds, centered on the middle of the gap.
No second request is triggered automatically.

### Explainer direction (experimental CLI)

Use `--replay camera.json --explain` for an additional vision request
(24 projected frames, 16 lower source strips, speech and scene context).
Only use this with permission to share the media with the configured provider.
This mode is separate from free design and boost. It can leave a clip quiet,
add an explanatory cutaway, or reserve intervals for existing dialogue.
Native intervals are half-open in clip seconds. The renderer suppresses
generated captions in those intervals, including during short silences.
Inspect for missed lines, cropping and language mismatch before publication.
The decision is sampled and model-dependent, not per-frame OCR.

Existing camera shots that stack a speaker above an infographic can use
a stable vertical separator and flat right-hand panel to fit the chart.
This heuristic does not handle arbitrary layouts. Inspect the result.
An optional `--retain-art approved.json` loads trusted local artwork from
the same cut and camera plan. Conflicting or over-budget events are skipped.
For a fully local replay use `--replay camera.json --free-replay free.json`
without any cloud flags. The feature is not enabled by default in Studio.

### Optional macro illustration pass

Use `--redesign-cutaways` with `--explain` or a saved `--free-replay`
film to replace only full-screen illustrations. When there are cutaways
this flag sends 24 portrait samples, captions, cutaway timings and
rationales to the configured vision model, including on local replay.
This is an additional potentially billable request. The original film is
saved as `before_art.json`. The pass preserves timing and other overlays,
disallows text in replacement drawings, and adds a time-based lens push,
paper grain and shading behind dialogue. Full-screen artwork allows 240
nodes. Ordinary overlays keep their 150-node limit. Replay the resulting
`free.json` without this flag to avoid requesting another design.
Review the physical explanation and caption contrast at phone size.
