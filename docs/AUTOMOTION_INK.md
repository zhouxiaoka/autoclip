# Editorial cutaways · experimental Studio adapter

This opt-in backend path consumes the existing layered plate and frame clock.
It does not alter the default export or add a client switch.

1. Use a fresh, immutable Studio snapshot. Supply the clean 1920×1080
   `editorial_landscape` plate, ordered cues, shot boundaries and real protected
   regions. Keep native graphics and uncertain shots protected. A flattened
   export cannot be relabeled as a layered plate.
2. In the trusted host kit, register `id=ink`, `ref=ac_editorial_ink_v1`,
   `modes=["cutaway"]`, empty params and a centered anchor. Recompute the
   kit digest. Only enable for kits that permit AutoMotion. The host allowlist
   must independently include that ref.
3. Call `ink_render.prepare(context=..., kit=..., approved_refs=...,
   measure=..., folder=..., enabled=True)` on a worker with a private scratch
   directory. The default director uses the configured text route with single
   attempt policy and no backup. The payload contains cue IDs, text, timing
   and eligible windows. No image or media path is sent.
4. The host's `measure(direction)` yields contiguous half-open
   `{start, end, occupied}` spans covering every selected frame. Use actual
   normalized template occupancy including lower thirds and captions. Missing,
   unreported or conflicting measurements preserve live footage.
5. Only on `prepared`, pass the returned intervals and matching frame clock to
   `jobs.apply_layered_cutaway_hook` with the single HTML caption callback.
   Check the final hook receipt. On any other result preserve the original.
   The caller owns scratch cleanup and must keep the original export intact.

Each scene references host windows and cue IDs. The model picks one focus,
a pair, parallel parts or a sequence, plus text, order, emphasis, axis, sweep
and curvature. The SDK draws installed geometry at absolute frame times.
Literal matching, common numeric qualifier checks and conservative bounds
reduce errors. They cannot prove attribution, causality or semantic accuracy.
A scene can be technically valid and still add little information.

Keep paired evaluations blind and include abstentions. Freeze source, cut,
audio, template, captions and raw decisions. Record first appearance, information
gain and willingness to publish separately. Test browser seeking and the final
encoded media in addition to unit tests. No creator media belongs in this tree.
