export type RepairAction = 'settings_ai' | 'install_whisper' | 'settings_transcription' | 'settings_vision' | 'none'
export type AnalysisMode = 'auto' | 'subtitle' | 'visual'

export interface ReadinessCheck {
  ok: boolean
  code: string
  repair: RepairAction
  /** whisper_model_* checks name the model the import needs. */
  model?: string
  /** Transcription only: the backend says this setup may run without ASR (visual route); its import gate decides per file. */
  skippable?: boolean
  /** Optional model or runtime label from the readiness probe. */
  label?: string | null
}

export interface HardwareTier {
  ram_tier: '<=8gb' | '16gb' | '32gb+' | 'unknown'
  gpu_tier: 'apple_silicon' | 'discrete' | 'integrated' | 'cpu_only' | 'unknown'
  low_spec: boolean
}

type HardwareTierListener = (hardware: HardwareTier) => void
let cachedHardwareTier: HardwareTier | null = null
const hardwareListeners = new Set<HardwareTierListener>()

export function registerHardwareTier(hardware?: HardwareTier | null): void {
  if (!hardware) return
  cachedHardwareTier = hardware
  for (const listener of hardwareListeners) {
    try { listener(hardware) } catch { /* ignore */ }
  }
}

export function getHardwareTier(): HardwareTier | null {
  return cachedHardwareTier
}

export function isLowSpecHardware(): boolean {
  if (cachedHardwareTier) return Boolean(cachedHardwareTier.low_spec)
  if (typeof window !== 'undefined') {
    const hw = (window as unknown as { __AUTOCLIP_HARDWARE_TIER__?: HardwareTier | null }).__AUTOCLIP_HARDWARE_TIER__
    if (hw) return Boolean(hw.low_spec)
  }
  return false
}

export function subscribeHardwareTier(listener: HardwareTierListener): () => void {
  hardwareListeners.add(listener)
  if (cachedHardwareTier) {
    try { listener(cachedHardwareTier) } catch { /* ignore */ }
  }
  return () => { hardwareListeners.delete(listener) }
}

export interface CloudAsrCandidate {
  connection_id: string
  provider: string
  provider_name: string
  model: string
}

export interface ImportReadiness {
  analysis_mode: AnalysisMode
  ready: boolean
  /** True when the configured model supports visual analysis (allows visual-first skip-ASR). */
  vision_available?: boolean
  /** Ready connected provider's supported sync cloud ASR model for 1-click enablement. */
  cloud_asr_candidate?: CloudAsrCandidate | null
  /** Required by batch submissions so an older backend cannot silently ignore operation IDs. */
  batch_import_receipts?: boolean
  /** Desktop-only durable queue with app-managed source copies and restart recovery. */
  persistent_batch_import?: boolean
  /** Coarse hardware tier buckets for telemetry and <=8GB low-spec guardrails. */
  hardware?: HardwareTier | null
  /** Older or partial backends may omit the object or single checks (AUTOCLIP-FRONTEND-C). */
  checks?: {
    analysis?: ReadinessCheck | null
    transcription?: ReadinessCheck | null
    visual?: ReadinessCheck | null
    ffmpeg?: ReadinessCheck | null
  } | null
}

export interface ReadinessIssue extends ReadinessCheck {
  key: 'analysis' | 'transcription' | 'visual' | 'ffmpeg'
}

export type BlockReason = 'pending' | 'analysis' | 'transcription' | 'visual' | 'ffmpeg'
export type TranscriptionRoute = 'platform_subs' | 'whisper' | 'cloud' | 'srt'

export interface SubmissionOptions {
  source?: 'link' | 'file'
  /** Link imports can use captions the platform already published. Files still need a transcriber or an SRT. */
  allowLinkWithoutWhisper?: boolean
  /** When false (empty Home launcher with no file or resolved subtitle-less URL), suppress premature ASR issues. */
  hasSourceInput?: boolean
  /** Visual-first escape hatch: user explicitly chose to skip ASR and rely on visual analysis. */
  skipTranscription?: boolean
}

/** Analysis is missing a usable model. A failed validation stays on the import zone. */
export const NOT_CONFIGURED_CODES = ['not_configured', 'invalid_connection'] as const

export function analysisNeedsSetup(report: ImportReadiness | null | undefined): boolean {
  const analysis = report?.checks?.analysis
  if (!analysis || analysis.ok !== false) return false
  return (NOT_CONFIGURED_CODES as readonly string[]).includes(analysis.code)
}

const ORDER = ['analysis', 'transcription', 'visual', 'ffmpeg'] as const

/** Gate the import button. An attached SRT covers a missing transcriber. A failed probe does not trap the user. */
export function submissionBlock(report: ImportReadiness | null, hasSubtitle: boolean, settled: boolean, options: SubmissionOptions = {}): BlockReason | null {
  if (!settled) return 'pending'
  // (PM): submit re-probes up to READINESS_RETRIES times first; still null -> let the backend gate decide (422).
  if (!report) return null
  // A missing check is unknown, not failed: it never traps the user (same as a failed probe).
  const checks = report.checks
  if (checks?.analysis?.ok === false) return 'analysis'
  if (
    checks?.transcription?.ok === false
    && !hasSubtitle
    && !options.skipTranscription
    && !(options.allowLinkWithoutWhisper && options.source !== 'file')
    && !checks.transcription.skippable
  ) return 'transcription'
  if (checks?.visual?.ok === false) return 'visual'
  if (checks?.ffmpeg?.ok === false) return 'ffmpeg'
  return null
}

export function visibleIssues(report: ImportReadiness | null, hasSubtitle: boolean, options: SubmissionOptions = {}): ReadinessIssue[] {
  if (!report) return []
  const skipTranscription =
    Boolean(options.skipTranscription)
    || options.hasSourceInput === false
    || (options.allowLinkWithoutWhisper && options.source !== 'file')
  return ORDER.flatMap(key => {
    const check = report.checks?.[key]
    const inProgress =
      key === 'transcription'
      && (check?.code === 'whisper_installing' || check?.code === 'whisper_model_downloading')
    if (!check || check.ok || (key === 'transcription' && !inProgress && (hasSubtitle || skipTranscription || check.skippable))) return []
    return [{ key, ...check }]
  })
}

export type PreviewRouteKind = 'platform_subtitle' | 'local_transcription' | 'visual'

/** Enum only. Prefer F4 preview route when present; else fall back to skippedWhisper guess. */
export function transcriptionRoute(input: {
  hasSubtitle: boolean
  code?: string
  skippedWhisper: boolean
  previewRoute?: PreviewRouteKind | null
}): TranscriptionRoute {
  if (input.hasSubtitle) return 'srt'
  if (input.previewRoute === 'platform_subtitle') return 'platform_subs'
  if (input.previewRoute === 'local_transcription') {
    return input.code === 'cloud_configured' ? 'cloud' : 'whisper'
  }
  if (input.previewRoute === 'visual') return 'platform_subs'
  if (input.skippedWhisper) return 'platform_subs'
  if (input.code === 'cloud_configured') return 'cloud'
  return 'whisper'
}

/** Duration buckets for import_preview_shown (no raw seconds). */
export function durationBucket(seconds: number | null | undefined): 'short' | 'medium' | 'long' | 'unknown' {
  if (seconds == null || !(seconds > 0)) return 'unknown'
  if (seconds < 180) return 'short'
  if (seconds < 1200) return 'medium'
  return 'long'
}

/** Local-transcription ETA minutes for the preview card (ceil of source minutes, min 1). */
export function transcriptionEtaMinutes(durationSec: number | null | undefined): number | null {
  if (durationSec == null || !(durationSec > 0)) return null
  return Math.max(1, Math.ceil(durationSec / 60))
}

export function repairDestination(repair: RepairAction): string | null {
  if (repair === 'settings_ai') return '/settings?section=ai'
  if (repair === 'settings_transcription') return '/settings?section=speech'
  if (repair === 'settings_vision') return '/settings?section=vision'
  return null
}

/** Allowlisted ASR probe payload. Never reads model names or paths. */
export function asrReadinessProperties(report: ImportReadiness | null, hasSubtitle: boolean): Record<string, unknown> {
  const checks = report && report.checks
  const transcription = checks && checks.transcription
  const reason = transcription?.code
  const code = reason === 'validation_failed' || reason === 'model_validation_failed' ? 'cloud_not_configured' : reason
  let provider = 'whisper_local'
  if (typeof code === 'string' && code.indexOf('sensevoice') === 0) provider = 'sensevoice_local'
  else if (typeof code === 'string' && code.indexOf('cloud') === 0) provider = 'cloud'
  const blocked = Boolean(transcription && transcription.ok === false && !hasSubtitle)
  return { provider, code, has_subtitle: hasSubtitle, blocked }
}

/** One mapping from a transcription check code (readiness report or coded backend 422) to the prompt.*/
export function gateKind(code: string | undefined): 'install' | 'installing' | null {
  if (code === 'whisper_installing' || code === 'whisper_model_downloading') return 'installing'
  return code === 'whisper_not_installed' || code === 'whisper_install_failed' || code === 'whisper_model_missing' || code === 'whisper_model_failed' ? 'install' : null
}

/** failures of the source itself (user cause, excluded from the success rate); retrying cannot help.*/
export const SOURCE_FAILURE_CODES = ['source_unreadable', 'source_too_short', 'source_no_audio', 'source_not_found'] as const
export function sourceFailure(code: string | null | undefined): boolean {
  return !!code && (SOURCE_FAILURE_CODES as readonly string[]).includes(code)
}

/** the settings entry a failed run offers, by error code. A Whisper gate code opens transcription
 * settings (where the one-click install lives); everything else keeps the model settings entry. */
export function failureSettings(code: string | null | undefined): { label: string; to: string } {
  // a source the pipeline cannot use is fixed by another file, not by settings or a retry.
  if (sourceFailure(code)) return { label: '换一个视频', to: '/' }
  return gateKind(code || undefined)
    ? { label: '打开转写设置', to: repairDestination('settings_transcription') as string }
    : { label: '模型设置', to: repairDestination('settings_ai') as string }
}

export const CLOUD_TRANSCRIPTION_DESTINATION = '/settings?section=speech&provider=cloud'

/** how many times submit re-runs a failed readiness probe before handing the decision to the backend.*/
export const READINESS_RETRIES = 3

export async function probeReadiness(load: () => Promise<ImportReadiness | null>, retries = READINESS_RETRIES): Promise<ImportReadiness | null> {
  for (let attempt = 0; attempt < retries; attempt++) {
    try {
      const value = await load()
      if (value) return value
    } catch { /* retry */ }
  }
  return null
}
