# Caption fidelity replay

This developer benchmark replays frozen model responses through the clone fitter
and generated HTML template. It does not call a provider. Keep all source frames,
responses, reports and screenshots outside the repository.

## Corpus

Create a local directory with a split.json object mapping unique case IDs (letters,
digits, underscore or hyphen) to dev, holdout or control. Keep related clips in the
same split. Each ID has a subdirectory containing the six frame_01.jpg through
frame_06.jpg files from extract_reference_frames, in the original order, and
response.json with the original vision response including letter_samples. Use
trusted local inputs only. Use development cases to tune and keep a separate set
of previously unseen creators for future blind evaluations.

## Run

Use project and test dependencies, Playwright and Chrome. Run the same script
against each checkout from its repository root, with separate empty data directories
and new output paths. Set BENCH to the absolute path of benchmark_style_clone.py
from this change when running against an older revision. Record both git SHAs,
browser, OS and font versions with the report.

```sh
export AUTOCLIP_DATA_DIR="$(mktemp -d)"
export AUTOCLIP_APP_DIR="$AUTOCLIP_DATA_DIR"
export DATABASE_URL="sqlite:///$AUTOCLIP_DATA_DIR/bench.sqlite"
PYTHONPATH="$PWD" python "$BENCH" "$CORPUS" "$OUTPUT"
python scripts/compare_style_clone.py "$BEFORE" "$AFTER"
```

## Reading the output

* The fitter uses a bounded shortlist of four faces and up to eleven sizes each.
  Changing face requires evidence from independent strings and a second check
  against the unthresholded image. No runtime OpenCV dependency is added.
* The benchmark renders each sampled OCR line at 0.8 seconds, isolates the SVG
  text fill and compares its Sobel gradients to the source near the model box
  with up to about 12 pixels of translation and no rescaling of the glyph.
  Higher normalized correlation indicates closer edges. Background texture,
  OCR errors and line breaks can affect it. Case scores are medians over
  measurable lines. Missing observations remain unscored. Changing inputs,
  split or scored frame coverage invalidates a paired comparison.
* transfer.png is a transparent different-text preview. Review full Studio
  exports separately for readability, color, emphasis, emoji, glow and motion.
  Geometry scores on fitting frames cannot establish perceptual quality or
  replace installed application acceptance. Report controls separately.
