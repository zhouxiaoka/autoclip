# Editorial cutaways · Studio AutoMotion Beta adapter

This production-hardened Studio adapter consumes the existing layered plate and
frame clock to produce an enhanced sidecar copy without altering the original
export. Progressive AutoMotion ships enabled by default in `top1` mode
(configurable as `top1` / `all` / `off` in Import Preferences), uses a 40s
wall-clock budget (`AUTOMOTION_BETA_BUDGET_SEC = 40.0`), and is gated by the
PostHog remote feature flag `studio_automotion_beta_v1` (default `true`,
safe-mode `false`) for instant remote kill-switch or percentage rollout.

1. Use a fresh, immutable Studio snapshot. Supply a clean 1920×1080
   `editorial_landscape` or 1080×1920 `editorial` plate, ordered cues, shot boundaries and real protected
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


## A subject and its payoff

In one request the director can propose an optional `opening` with a host
window ID, its first cue ID and a short, sourced topic. The window must begin
within five seconds. The host reuses this title over exactly one later diagram.
Only the topic and visual motif appear in the lead. The answer stays with its
own spoken evidence. Independent diagrams and staying live remain valid.
A diagram can quote an earlier completed cue alongside the current window’s first cue.
Only the current window sets the cutaway time. Quotes follow transcript order.
Short labels replace sentence-length captions. The renderer reserves arrows
for sequences and keeps limits such as “up to” attached to a figure.

## Template handoff

Pass an optional trusted `design_tokens` sidecar to `prepare`. This adapter
uses the v1.0 subset below. No template ZIP changes are required.

- `template_id` matches the kit, and `tokens_version` is `"1.0"`.
- Hash the entire sidecar without `tokens_digest` using SHA-256 over sorted,
  compact UTF-8 JSON (unescaped Unicode). Set `tokens_digest` to lowercase hex.
- Supply opaque six-digit hex values for `palette.bg_primary`,
  `text_primary` and `accent`. Both foreground colors must reach 3:1 against the background.
  For rendering, Ink increases text contrast to at least 7:1 by moving the
  foreground and background toward opposite extremes, preserving polarity.
  If the accent falls below 7:1, Ink uses the adjusted text color for it.
  The supplied palette and digest stay unchanged.
- `typography.display_font` and `body_font` use installed Instrument Serif,
  Inter Tight or Anton. Inter in the body role resolves to Inter Tight.
  The renderer uses bundled SC fallback. Other type and motion fields are
  included in the digest and reserved for subsequent versions.
- Supply normalized `safe_margins` with top, right, bottom and left.
  An optional normalized `caption_safe_rect` reserves everything at and
  below its top. Portrait always reserves at least the lower 26 percent,
  landscape 16 percent. Live title layers still require measured occupancy.
- With either optional input, use the bound revision from the returned
  exchange when validating the render. Invalid tokens or unavailable
  layout space leave the original export intact.

## Studio Beta handoff (autoclip.motion/0.2)

Called on the host job worker either progressively (default `top1` mode after
original delivery) or when the user manually triggers enhancement on an eligible
variant (gated by `studio_automotion_beta_v1`). Keep the original variant
intact until the final hook succeeds. Verify the installed package, its
permission for opaque cutaways and its digest before requesting a plan.

```python
from backend.services.studio.automotion import prepare_ink_cutaways

plan = prepare_ink_cutaways(
    {
        "base": base,  # director.Context fields except shots and cues
        "scenes": draft.scenes,  # ordered, unit-speed source scenes
        "source_cues": cues,  # Studio PackagingCue records in source seconds
        "template_id": installed_id,
        "template_digest": installed_sha256,
        "caption_safe_rect": caption_safe_rect,
        "llm_policy": {"max_calls": 1, "timeout_s": 40, "allow_cloud_llm": cloud_allowed},
    },
    design_tokens,  # None selects the built-in profile
    llm_call,
    budget_sec=40.0,
)
if plan.receipt.status == "enhanced":
    prepared = plan.render(measure=measure, folder=private_scratch)
    # Only prepared.status == "prepared" authorizes passing prepared.intervals
    # to apply_layered_cutaway_hook with the same clock and one caption pass.
```

- For a single plate supply top-level `shot_states` (ShotFramingState objects
  or solver dictionaries, seconds from the start of that plate) instead of
  `scenes`. With scenes, state times are scene-relative. If the host already
  mapped captions to final half-open output frames, supply `base.cues` instead
  of `source_cues`. A fully frozen v0.2 envelope may use `base.shots` and
  `base.cues` directly. Never mix the clock sources. Retimed material needs
  the host's exact frozen frame mapping.
- Per-shot protected_regions accept ProtectedRegion or normalized solver
  dictionaries. Top-level protected_regions apply to the entire clip.
  Unknown or low-confidence shots, gaps, manual edits, slides, reactions,
  nameplates and non-face protected content stay live. The framing solver
  must run on the relevant source, including for landscape. A missed screen
  in the upstream detector cannot be recovered from a transcript.
- `budget` can restrict max_cutaways, min_cutaway_frames, max_cutaway_frames,
  min_live_lead_frames, min_live_tail_frames and min_gap_frames. Ink also
  requires a cue onset, 3–5 seconds in a single shot, a 1-second live tail
  and 4 seconds between cuts. The model can abstain.
- Inject a synchronous `llm_call(prompt, data, *, timeout_s)`. Apply the
  remaining timeout to transport, disable backups and retries, and return
  a decision object, a JSON string, a Gemini candidates envelope,
  a completed OpenAI Responses object or an OpenAI-compatible chat completion
  (including DeepSeek). Responses must contain one completed assistant
  message with text only. Tool output and partial streams are rejected. The legacy
  two-argument callback is supported. Only the configured provider adapter
  handles keys. Never send plate paths, frames or template code.
- The caller waits at most the smallest of 25 seconds, budget_sec and
  policy timeout. A provider ignoring cancellation may finish later. At
  most four workers can be outstanding. Late results cannot render files.
  Preparation has no persistent side effects. The explicit render step
  uses the existing browser and encoder budgets, with no second model call.
- `plan.receipt.to_dict()` contains phase=prepare, status, reason, elapsed_ms
  and the available revision, template ID and token digest. Enhanced means
  a validated plan. Kept_live includes abstention, protected shots and
  llm_timeout. Fallback includes transport, malformed response and bad
  token errors. Both non-enhanced outcomes keep the original. The host
  alone issues export success after measured composition and media checks.
- Default token profiles cover portrait editorial, podcast_dark,
  dialogue_turns, the_record, magazine_issue, street and cinema, plus
  landscape editorial_landscape. Supply an authenticated v1.0 sidecar
  directly or under design_tokens. Invalid explicit tokens cannot silently
  select defaults. Profiles map private catalog typefaces to bundled font
  roles. They do not install templates or establish alpha-layer safety.
  Measure the actual subtitle-only overlay including any visible decoration.
- In this catalog revision podcast_dark, dialogue_turns, the_record and
  magazine_issue also reserve a top hook. If it is reported, keep the live
  plate. Use a measured subtitle-only layer when the template explicitly
  supports disabling decoration. Never filter a reported hook out of checks.
