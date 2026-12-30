import type { HtmlTemplateChoice } from './editingStyle'
import type { AttemptReceipt } from '../../analytics/workflow'
import type { CaptionAppearance } from './captionAppearance'
export type {
  CaptionAppearance,
  CaptionColorPreset,
  CaptionFontPreset,
  CaptionPositionPreset,
  CaptionSizePreset,
} from './captionAppearance'

export type Goal = 'content' | 'highlight' | 'promo'
export type AudienceLanguage =
  | 'zh' | 'zh-Hant' | 'en' | 'ru' | 'ja' | 'ko'
  | 'es' | 'pt' | 'fr' | 'de' | 'ar' | 'fa'
  | 'hi' | 'th' | 'uk' | 'vi' | 'id' | 'tr' | 'it' | 'nl' | 'pl'
export type Language = 'source' | AudienceLanguage
export interface OutputLanguageSpec {
  code: AudienceLanguage | string
  native_name: string
  prompt_name?: string
  script?: string
  rtl?: boolean
  wrap_mode?: string
  supports_captions?: boolean
  supports_post_copy?: boolean
}
export type SubtitleStyle = 'clean' | 'bold' | 'box' | 'accent'
export type SubtitleMode = 'single' | 'bilingual'
export const subtitleStyles: { value: SubtitleStyle; label: string }[] = [{ value: 'clean', label: '简洁描边' }, { value: 'bold', label: '粗体大字' }, { value: 'box', label: '底色字幕条' }, { value: 'accent', label: '醒目黄字' }]
export interface SubtitleCue { start: number; end: number; text: string; source_text?: string | null; original?: string; source_page_id?: string }
export interface FramingStatus { status: 'installed' | 'not_installed' | 'installing' | 'error'; progress: number; message: string; size_mb: number; cooldown_seconds?: number }
export interface AutoFrameResult { window_fraction: number; scenes: { id: string; crop_x: number | null; crop_track: CropPoint[] | null; faces: number; samples: number; shots: number; fit_shots: number; switches: number }[] }
export type FrameMode = 'crop' | 'fit'
/** One shot of a scene: from `start` (seconds into the scene) until the next point. `fit` shows the whole frame. `ease` is how long the pan into this crop takes; 0 is a cut. */
export interface CropPoint { start: number; crop_x: number; mode?: FrameMode; ease?: number; face_band?: [number, number] | null; clear_y?: [number, number] | null }
export interface Scene { framing_source?: 'auto' | 'manual' | null; framing_adjusted?: boolean; role?: 'main' | 'hook' | null; id: string; label: string; start: number; end: number; evidence: string; crop_x?: number | null; crop_track?: CropPoint[] | null }
/** Index of the track point covering `time` (absolute seconds), or -1 without a track. */
export function shotIndexAt(scene: Scene | undefined, time: number): number {
  const track = scene?.crop_track || []
  if (!scene || !track.length) return -1
  const rel = time - scene.start
  let index = 0
  track.forEach((p, i) => { if (p.start <= rel) index = i })
  return index
}
/** Crop window position for a scene at `time` (absolute seconds): speaker track first, then static values. An eased point lerps in from the previous crop. */
export function cropAt(scene: Scene | undefined, time: number, fallback = .5): number {
  if (!scene) return fallback
  const index = shotIndexAt(scene, time)
  if (index < 0) return scene.crop_x ?? fallback
  const point = scene.crop_track![index]
  const ease = point.ease || 0
  const rel = time - scene.start
  if (ease > 0 && index > 0 && point.mode !== 'fit') {
    const prev = scene.crop_track![index - 1]
    const t = Math.min(1, Math.max(0, (rel - point.start) / ease))
    return prev.crop_x + (point.crop_x - prev.crop_x) * t
  }
  return point.crop_x
}
/** How the current shot is shown in a cropped layout. */
export function frameModeAt(scene: Scene | undefined, time: number): FrameMode {
  const index = shotIndexAt(scene, time)
  return index >= 0 ? scene!.crop_track![index].mode || 'crop' : 'crop'
}
/** Update the shot under `time`; a scene without a track gets a single point covering the whole scene. */
export function patchShot(scene: Scene, time: number, changes: Partial<CropPoint>, fallback = .5): Scene {
  const track = scene.crop_track?.length ? scene.crop_track : [{ start: 0, crop_x: scene.crop_x ?? fallback, mode: 'crop' as FrameMode }]
  const index = Math.max(0, shotIndexAt({ ...scene, crop_track: track }, time))
  return { ...scene, crop_track: track.map((p, i) => {
    if (i !== index) return p
    const next = { ...p, ...changes }
    if ('crop_x' in changes && changes.crop_x !== p.crop_x) next.ease = 0
    if ('crop_x' in changes || 'mode' in changes) { delete next.face_band; delete next.clear_y }
    return next
  }) }
}
export interface Candidate extends Scene { kind: 'visual' | 'legacy' }
export interface CandidateList { duration: number; candidates: Candidate[]; warnings: string[] }
export interface Packaging {
  version: 1; template: 'interview_zh' | 'podcast_en'; audience_language: AudienceLanguage; source_language: AudienceLanguage | 'other'
  title_lines: string[]; title_accent_line: number
  cues: (SubtitleCue & { original: string })[]
  source_cue_line_limit?: number | null
  speakers: { at: number; name: string; role: string }[]
  tags: { at: number; text: string }[]; tags_enabled: boolean; captions_enabled?: boolean
  issue?: string; issue_enabled?: boolean; title_enabled?: boolean
  highlights: { at: number; text: string }[]
  burned_captions: boolean; fallback: boolean
  fallback_captions?: 'source' | 'translated' | null
  style?: 'classic' | 'boxed' | 'spotlight' | 'pop' | 'cinematic' | null
  mood?: 'calm' | 'serious' | 'bold' | 'warm' | 'playful' | null
  palette?: 'azure' | 'amber' | 'coral' | 'mint' | 'lemon' | 'rose' | 'lilac' | null
}
export interface AudioTrack {
  id: string
  kind: 'dubbing' | 'sfx' | 'bgm' | 'ambience'
  language?: string
  file_rel: string
  clip_start?: number
  gain_db?: number
  muted?: boolean
  provider?: string
}
export type HookAngle = 'contrarian' | 'result' | 'question'
export interface HookVariant {
  id: string
  angle: HookAngle
  text: string
  recommended_style?: Draft['title_style']
}
export interface HookHighlight {
  id: string
  scene_id: string
  start: number
  end: number
  clip_start: number
  duration: number
  quote: string
  reason?: string
}
export interface HookPackage {
  variants: HookVariant[]
  highlights: HookHighlight[]
}
export interface Draft {
  remix_limit_seconds?: 15 | 30 | 60 | null
  id: string; title: string; hook: string; scenes: Scene[]; language: Language
  aspect: 'original' | 'portrait' | 'landscape'; layout: 'fit' | 'crop' | 'blur' | 'window'
  crop_x?: number; title_style?: 'plain' | 'impact' | 'card' | 'comic' | 'neon' | 'arena' | 'editorial' | 'pixel' | 'frosted'
  title_template_version?: 1 | 2 | 3 | 4 | 5 | 6; title_motion?: boolean; title_scale?: number; title_y?: number; title_accent?: string | null
  subtitles: boolean; subtitle_mode?: SubtitleMode; subtitle_style?: SubtitleStyle; caption_appearance?: CaptionAppearance | null; original_audio: boolean; revision: number; updated_at: string; origin: string; fallback_origin?: 'local_quick_cut' | null
  parent_draft_id?: string | null; parent_revision?: number | null
  /** Automatic template packaging; kept as-is on save so edits never drop it. */
  html_template?: HtmlTemplateChoice | null
  strip_caption_punctuation?: boolean
  packaging?: Packaging | null
  /** Reserved multi-track audio stems for Seed Audio 1.5 dubbing / SFX / BGM. */
  audio_tracks?: AudioTrack[] | null
}
export interface QaCheck { checker: 'avsync' | 'face' | 'loudness' | 'jitter' | 'ending'; outcome: 'pass' | 'fail' | 'skip'; bucket: string; duration_ms: number }
export interface QaReport { schema_version: 1; mode: 'shadow'; duration_ms: number; checks: QaCheck[] }
export type ExportPreviewSpan = [sourceStart: number, sourceEnd: number, clipOffset: number]

export interface RenderJob {
  job_id: string; draft_id: string; title: string; revision: number
  variant_links?: [string, ...unknown[]][]
  status: 'queued' | 'running' | 'completed' | 'failed'; percent: number; created_at: string; error?: string
  post?: PostCopy
  cover_revision?: string
  cover_pending?: boolean
  brand_outro?: boolean
  clean_source?: boolean
  requested_template?: HtmlTemplateChoice
  html_template?: HtmlTemplateChoice
  result?: {
    width: number
    height: number
    duration: number
    warnings: string[]
    outro_applied?: boolean
    template_render?: {
      template?: string
      requested_template?: string
      downgraded?: boolean
      downgrade_reason?: string
    }
  }
  preview_timeline?: ExportPreviewSpan[]
  qa?: QaReport | null
}
export type AutoMotionMode = 'top1' | 'all' | 'off'
export interface AutoMotionBetaState {
  status: 'idle' | 'running' | 'enhanced' | 'kept_live' | 'fallback' | 'failed'
  active_version: 'original' | 'enhanced'
  eligible?: boolean
  stage?: 'analyzing' | 'designing' | 'rendering' | ''
  trigger?: 'auto' | 'manual'
  enhanced_job_id?: string | null
  reason?: string | null
  cutaway_count?: number
  elapsed_ms?: number
  template_id?: string | null
  updated_at?: string | null
}
export interface OutputVariant {
  id: string; draft_id: string; draft_revision: number; strategy_id: string; strategy_version: number
  branding: { outro_enabled: boolean; outro_version: string }
  status: 'queued' | 'running' | 'completed' | 'failed' | 'on_demand' | 'preparing'; render_job_id?: string; render_attempt_id?: string; preparation_run_id?: string; created_at: string; error?: string; error_code?: string
  trimmed_to_sec?: number
  framing?: 'speaker' | 'full_frame' | 'full_frame_pending' | 'full_frame_captions'
  html_template?: HtmlTemplateChoice
  /** Publish kit: copy written for this platform, and a cover designed (or AI-made) after the render. */
  post?: PostCopy | null
  language?: AudienceLanguage | null
  posts_by_language?: Record<string, PostCopy> | null
  cover?: 'design' | 'ai' | null
  cover_job?: { job_id: string; status: 'queued' | 'running' | 'completed' | 'failed'; error?: string } | null
  qa?: QaReport | null
  automotion_eligible?: boolean
  automotion_beta?: AutoMotionBetaState | null
}
export interface PostCopy { title: string; description: string; tags: string[]; language?: AudienceLanguage | null }
export interface GenerationState {
  requested_platforms: string[]; branding: { outro_enabled: boolean; outro_version: string }
  auto_start: boolean; status: 'screening' | 'awaiting_confirmation' | 'production' | 'rendering' | 'completed' | 'partial' | 'failed'; not_redone_failed_count?: number; attempt_id?: string
  /** Runtime attribution; present after the LLM call starts (ETA history). */
  provider?: string
  created_at: string; skipped?: { strategy_id: string; reason: string }[]; error?: string; error_code?: string; completed_variant_count?: number
  billable_calls_before_failure?: number
  /** 1.5.9 3A: skipped|ok|exhausted|unavailable */
  quota_precheck?: 'skipped' | 'ok' | 'exhausted' | 'unavailable'
  /** Consecutive failed attempts after the last success, and whether the last two share an error_code. */
  repeat_failure?: { count: number; same_code: boolean }
  html_template?: string
  recommended_template?: 'editorial' | 'street' | 'classic'
  accepted_recommendation?: boolean
  automotion_auto_pending?: boolean
  automotion_auto_pending_ids?: string[]
}
export interface PlatformStrategySummary {
  id: string; label: string; aspect: 'portrait' | 'landscape' | 'original'; duration_policy: 'short' | 'long' | 'adaptive'
  min_recommended_duration_sec: number | null; max_duration_sec: number | null
  transport: 'download_only' | 'upload_post' | 'bilibili_direct'; transport_platform: string | null
  creator_upload_url?: string | null
}

export interface Workspace {
  schema_version?: number; plan?: ImportPlan
  material_origin?: 'sample' | 'user' | 'obs' | 'unknown'
  import_source?: string | null
  drafts: Draft[]; events: Scene[]; jobs: RenderJob[]; output_variants?: OutputVariant[]; generation?: GenerationState
  /** Backend attempt receipts (#419), oldest first. */
  attempts?: AttemptReceipt[]
  /** Live pipeline resume hint from workspace(); FailureActions retry copy. */
  resume_point?: { point: string; label: string } | null
  analysis: null | { run_id?: string; status: 'running' | 'awaiting_confirmation' | 'completed' | 'failed'; phase?: 'screening' | 'production' | 'rendering'; message?: string; percent?: number; progress_percent?: number; progress_stage?: string; progress_approximate?: boolean; progress_since?: number; progress_message?: string; created_at?: string; error?: string; error_code?: string; upstream_error_type?: string; failure_stage?: string; billable_calls_before_failure?: number; quota_precheck?: 'skipped' | 'ok' | 'exhausted' | 'unavailable'; provider?: string; coverage?: { duration?:number; note?: string; sample_interval?: number }; outcome?: 'completed' | 'partial' | 'failed' }
}
export const languages = [{ value: 'source', label: '原语言' }, { value: 'zh', label: '简体中文' }, { value: 'en', label: 'English' }, { value: 'ja', label: '日本語' }, { value: 'fa', label: 'فارسی' }] as const
export const emptyWorkspace: Workspace = { drafts: [], events: [], jobs: [], analysis: null }
export function draftDuration(draft: Draft) { return draft.scenes.reduce((sum, scene) => sum + scene.end - scene.start, 0) }
export function draftError(draft: Draft, sourceDuration?: number): string | null {
  if (!draft.title.trim()) return '请填写成片标题'
  if (!draft.scenes.length) return '至少保留一个镜头'
  if (draft.scenes.length > 30) return '单条成片最多 30 个镜头'
  if (draft.scenes.some(s => !Number.isFinite(s.start) || !Number.isFinite(s.end) || s.start < 0 || s.end - s.start < .1)) return '镜头起止无效，每段至少 0.1 秒'
  if (sourceDuration !== undefined && draft.scenes.some(s => s.end > sourceDuration + .05)) return '镜头终点超出原视频时长'
  if (draftDuration(draft) > 1800) return '单条成片不能超过 30 分钟'
  return null
}
export function moveScene(draft: Draft, index: number, delta: number): Draft {
  const next = index + delta
  if (next < 0 || next >= draft.scenes.length) return draft
  const scenes = [...draft.scenes]
  ;[scenes[index], scenes[next]] = [scenes[next], scenes[index]]
  return { ...draft, scenes }
}

export function applyCandidate(draft: Draft, candidate: Candidate, target: number | 'append', newId: string): Draft {
  const scene: Scene = { id: newId, label: candidate.label, start: candidate.start, end: candidate.end, evidence: candidate.evidence }
  if (target !== 'append' && (target < 0 || target >= draft.scenes.length)) throw new Error('要替换的镜头已不存在')
  const scenes = target === 'append' ? [...draft.scenes, scene] : draft.scenes.map((s, i) => i === target ? scene : s)
  const result = { ...draft, scenes }
  const invalid = draftError(result)
  if (invalid) throw new Error(invalid)
  return result
}

/** Phone-friendly defaults: fill the frame and use large captions. The title look only changes when there is an opening title. */
export function portraitDesign(draft: Draft): Draft {
  const withTitle = draft.hook.trim() ? { title_style: 'comic' as const, title_template_version: 6 as const } : {}
  return {...draft, aspect:'portrait', layout:'crop', crop_x:draft.crop_x ?? .5, subtitle_style: 'bold', ...withTitle}
}

/** Absolute range on the original source (seconds). T2 first-30-min window. */
export interface SourceWindow { start: number; end: number }

export interface ImportOptions {
  auto_start?: boolean
  platforms?: string[]
  goal: 'auto' | Goal; language: Language; subtitle_mode?: SubtitleMode; target_languages?: Language[]; ui_locale?: string; aspect: Draft['aspect'] | null
  duration: number | null; instruction: string
  portrait_style?: 'auto' | 'interview' | 'podcast'
  html_template?: string
  landscape_template?: string
  workflow_mode?: 'clip' | 'auto_edit'
  motion_skin?: 'kinetic_frameless' | 'warm_paper_collage' | 'swiss_editorial'
  source_window?: SourceWindow | null
  skip_transcription?: boolean
  auto_motion_mode?: AutoMotionMode
}

/** T2: first-success devices are nudged to process only the first 30 minutes. */
export const FIRST_WINDOW_END_SEC = 1800
export type AnalysisMode = 'subtitle' | 'visual'
export interface AnalysisPreferences { analysis_mode: AnalysisMode | 'auto'; allow_visual_screening: boolean }
export interface ImportPlan {
  degrade_reason?: 'vision_unavailable_subtitle_fallback' | 'vision_invalid_subtitle_fallback' | 'frame_extract_subtitle_fallback' | 'source_too_long_subtitle_route'
  aspect?: Draft['aspect']
  recommended_analysis?: AnalysisMode; confirmed_analysis?: AnalysisMode

  id: string; source_duration?:number; suggested_goals: Goal[]; selected_goals?: Goal[]
  mode: 'ai' | 'manual' | 'fallback' | 'local'; content_type: string; reason: string; confidence: number
  preferences: {goal: Goal; language: Language; subtitle_mode?: SubtitleMode; aspect: Draft['aspect']; duration: number}
  confirmed_preferences?: ImportPlan['preferences']
  goal_preferences?: Partial<Record<Goal, ImportPlan['preferences']>>
  overrides: ImportOptions
}
export const defaultImportOptions: ImportOptions = {goal:'auto', language:'source', subtitle_mode:'single', aspect:null, duration:null, instruction:'', portrait_style:'auto'}
export const goalLabels = {auto:'AI 自动匹配', content:'内容切片', highlight:'精彩高光', promo:'推广成片'} as const
