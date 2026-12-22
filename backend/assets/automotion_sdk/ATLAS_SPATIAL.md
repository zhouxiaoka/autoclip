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
