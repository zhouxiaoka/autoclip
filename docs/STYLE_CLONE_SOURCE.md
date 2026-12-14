# Editing a cloned style

A clone revision is a StyleDocument. Version 1 contains settings and one caption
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
