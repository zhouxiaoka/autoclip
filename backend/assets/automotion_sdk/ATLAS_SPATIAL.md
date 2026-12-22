# Spatial Atlas subjects

Use this path when a change of viewpoint explains a spatial relationship. Preserve live video when it already shows the evidence. A map, equation or quote may be clearer in the existing 2D path.

## Contract

1. The director proposes a story. The host checks speech anchors, ordering, source permissions and composition, then freezes the score. A renderer upgrade must be testable with that same score. Keep source IDs, frame literals from a particular clip and generated code out of subject modules.
2. Register a versioned, host-owned canvas asset in `director.ATLAS_CANVAS` and an installed script in `orbital_atlas._SPATIAL_SUBJECTS`. Change its ref when changing visual output. Regenerate host approval against the new kit. Old directed and legacy assets keep their original paths.
3. The subject exports `window.createAtlasSubject(api, canvas)`. Create one GPU stage, cache static meshes by physical object, and return a render function. Return null when WebGL 2 is unavailable. Keep the existing Canvas 2D illustration functional. A capture error goes through Studio's existing preservation path. Inspect `window.atlasRenderer` during capture to distinguish the two renderers.
4. `atlas_edition.js` supplies the interpolated center in pixels, zoom, pose, speed-integrated time in seconds, normalized progress of the current view, caption boundary, label visibility and short names. Use absolute time for moving matter and progress for camera travel. No frame-history state. Recompute an earlier subject from the same physical parameters when the director requests a comparison.
5. Author surfaces with `Mesh.patch` in Y-up space. Materials use RGB and gloss. Start a new surface at hard edges. Pass geometry probes and an allowed rectangle to `camera`. It fits projected bounds as the lens moves. Use its `point` for attached labels. Keep world-space motion separate from screen-space reference marks. Reserve the host caption band throughout.
6. Keep the explanatory relationship visible even when the hero model changes. The flight subject reuses one airfoil profile for both scales. Matched wind comparisons share a camera and airspeed premise. Wind and ground vectors are qualitative, with no inferred quantities. Streamlines are illustrative, not a fluid simulation.

## Evidence required for another subject

- Run `AUTOCLIP_TEST_SPATIAL=1 python -m pytest -q backend/tests/test_atlas_spatial.py` with Node and Studio Chromium. Exercise out-of-order seeks, paired views, extreme stage positions and missing WebGL.
- Render a complete public clip through the layered hook with the previous score, identical audio, caption track and live plate. Verify actual rendering path, each edit boundary, output frame count, audio digest and caption ownership.
- Judge explanatory clarity separately from visual preference. Test reuse on a held-out clip and a second subject before extending coverage. Keep review media outside the repository.

## Model-authored assemblies

For a subject without an installed specimen the host can explicitly bind
`ATLAS_CANVAS["assembly"]` and call `prepare_atlas` with `enabled=True`,
`canvas=True`, `assembly=True` and an approved director. The default canvas path
never requests a generated assembly. Keep template permission, source-frame
consent, host measurement, receipt validation and the native fallback unchanged.
An empty preparation means the host keeps the native template.

The director sees six source frames and cue-bound windows from eligible shots.
It defines reusable parts once for the film. A lathe uses a custom axial profile,
a tube uses a curved path with optional pulse travel, and solids can be rounded
rectangular sections or ellipsoids. Each take selects parts by ID, rotates or
translates them and supplies two or three lens poses. A host-controlled shader
and shared depth buffer draw the assembly. No provider code, URLs, executable
expressions, fonts, textures or extra caption text enter the renderer.

- Keep the returned design with the plate, kit and clock revision. Recompile on
  timeline changes. Each compiled scene preserves the requested window in
  `design.shots[0].window` and the effective cut in `resolved_window`.
- Only overlong same-shot requests can contract to an earlier cue end. Keep
  the entrance and at least 70% of the interval. Other invalid, overlapping or
  over-budget proposals are rejected. Limits include 22 definitions, 80
  instances, 192 pulse repetitions, three takes and 65% of clip time.
- An assembly needs WebGL 2. Capture failure leaves no approved inserts.
  The installed flight renderer retains its own planar alternative.
- Compare the native template and layered result on the same footage, captions
  and source audio. Inspect the first visible change, the longest unillustrated
  interval, whether revisiting an object teaches something new, and the accuracy
  of causal direction. Schema checks cannot establish scientific accuracy.
- Run the tests in both `backend/tests/test_atlas_direction.py` and
  `backend/tests/test_atlas_spatial.py` with `AUTOCLIP_TEST_SPATIAL=1`.
