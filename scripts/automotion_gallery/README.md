# AutoMotion scene studies

These twelve authored scene factories exercise the production Design validator
and geometry renderer. They are fixed demonstrations, not evidence that a model
selected them or that a desktop user can apply them to a clip. The example
values, globe routes and illustrated components are schematic.

From the repository root with the backend environment active, install the
optional ModernGL runtime and ensure FFmpeg and a standalone GL context are
available. Run from an empty output directory with the repository on PYTHONPATH.

```sh
repo="$PWD"
out=$(mktemp -d)
cd "$out"
PYTHONPATH="$repo" AUTOCLIP_DATA_DIR="$out/data" python "$repo/scripts/automotion_gallery/render.py" lens globe
```

Omit the two names to render the full collection. Each entry writes its
director JSON, a square poster and a silent 96-frame H.264 preview under
`media/`. The square crop shows the model area of the portrait stage.
Render only into a dedicated directory since matching files are replaced.
