# Editing a cloned style

A clone revision is a StyleDocument. Version 2 contains settings and one caption
style. The settings hold presentation metadata and non-caption options. The
caption style owns the seven caption axes. A revision contains no input video,
frame paths, prompts, credentials, or job history.

## Editing contract

- The vision pipeline can still calibrate a legacy StyleBlueprint before the
  first revision. Jobs retain documents only. The API projects a fresh blueprint
  for old clients. Generated JavaScript and YAML are build outputs.
- Controls and language refinements use StyleDocument.apply. An omitted field
  preserves the current value. Explicitly set backdrop.mode to none to remove
  a box. Legacy full responses are compared with the current projection. When
  both representations change the same field, the changed nested field wins.
- Line and word presets follow the accent. An explicit backdrop color detaches
  the color. Set follow_accent to true to link it again. A registered font face
  identifies a specific weight. Choose the corresponding face to change weight.
- Save includes style-source.json. POST /templates/{template_id}/edit-copy under
  the Studio router starts an independent job from that document. Poll, refine,
  undo and save via the existing job endpoints. Rendered previews are regenerated.
  The original stays installed. Missing or unsupported source returns 422.
  Existing compiled templates continue to play without source migration.

## Extending the model

Add independent caption properties to their typed axis and renderer. Only add
a flat alias when an existing client needs one. Test source round trips, unrelated
edits, undo, and preview/export behavior. Bump the document schema for incompatible
changes and provide a reader for previous versions. Keep future time-based
observations separate from the reusable style and target transcript. Motion
tracking, semantic binding and multi-layer layout remain separate work.

## Version 2 transfer pipeline

- V1 sources migrate in memory on reopen. No file is rewritten until the user
  saves a new copy. Documents with unknown versions are refused. For installed
  templates with a source file, select **Edit a copy** in the Clone Style dialog.
  The dialog polls the normal render job and offers the same undo and save controls.
- The visual model identifies dialogue and optional title and kicker roles. Each
  header role appears at most once and binds to the target title or kicker. Never
  persist the original words. Dialogue alignment is part of caption geometry.
  Header positions use normalized centers and widths. The renderer measures text,
  reserves a dialogue band, tries nearby free positions, then hides an auxiliary
  layer if no position fits. It does not detect faces or reconstruct arbitrary graphics.
- For recognized rows, locally decode at most six short windows at 25 fps, up
  to 15 frames each. Compare aligned ink masks, measure width and relative
  baseline tilt, and reject unstable tails, cuts and isolated observations.
  Two compatible entrances are required. Store relative scale and rotation
  samples in caption.motion.curve. Linear interpolation uses elapsed cue time.
  Empty curves use the existing preset. Changing the entry preset should clear
  the measured curve. Source video and sampled words never enter the document.
- Font fitting now re-rasterizes the same words around the estimated size
  (up to five pixels in either direction). Accept a size only when a majority
  of lines improve and the median residual passes both gates. The job's
  fit_error is a pair of before/after normalized mask errors for the initial fit,
  or null without a fit. It is not a quality score for the entire output.
- New clone manifests opt into content_binding. The overlay builder computes
  chunks and focus once on the target timeline. Explicit emphasis wins over
  values, then category matches and general tokens. Exact ASR matches drive
  karaoke timing. Otherwise retain the preset timing. English and Chinese rules
  cover common concepts. This is deterministic local ranking, not a language
  model. If the reference has an emoji slot, the dialog can switch automatic
  suggestions off. Explicit cue emoji have priority. Automatic emoji respect
  the 1.5 second cooldown. Legacy manifests retain their previous binding.
- Test with backend/tests/test_template_cloner_transfer.py and
  frontend/tests/template-edit-copy.test.cjs. Keep controlled timing tests separate
  from real footage assessment. Validate unknown shots and languages independently.
