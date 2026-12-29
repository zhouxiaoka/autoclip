import { ERROR_CODE } from './failureCodes'
/**
 * 应用内反馈的公开草稿。
 * 邮箱只留给维护者的收件记录，不进入 GitHub 的标题、正文或预填链接。
 */
export type FeedbackCategory = 'bug' | 'idea' | 'other'

export interface FeedbackDraftInput {
  feedbackId: string
  category: FeedbackCategory
  text: string
  contact?: string
  source: string
  stage?: string
  errorMessage?: string
  errorCode?: string
  unexpectedType?: string
  transcriptionProvider?: string
  transcriptionModel?: string
  version: string
  os: string
  arch: string
  llmProvider?: string
  llmModel?: string
  recentErrorCode?: string
  recentFailureStage?: string
}

export interface FeedbackDraft {
  feedbackId: string
  category: FeedbackCategory
  text: string
  contact?: string
  source: string
  stage?: string
  errorMessage?: string
  errorCode?: string
  recentErrorCode?: string
  recentFailureStage?: string
  unexpectedType?: string
  transcriptionProvider?: string
  transcriptionModel?: string
  version: string
  os: string
  arch: string
  llmProvider?: string
  llmModel?: string
  title: string
}

const SECRET = /sk-[A-Za-z0-9_-]{8,}|ghp_[A-Za-z0-9]{8,}|github_pat_[A-Za-z0-9_]{8,}|xox[baprs]-[A-Za-z0-9-]+|(?:api[_-]?key|token|secret|password|bearer)\s*[:=]\s*\S+/gi
const RECENT_FAILURE_KEY = 'autoclip.feedback.recent_failure.v1'
const RECENT_FAILURE_TTL_MS = 30 * 60 * 1000
const ALLOWED_FAILURE_STAGES = new Set([
  'screening', 'dispatch', 'production', 'ingest', 'subtitle', 'analyze',
  'vision', 'render', 'outline', 'timeline', 'scoring', 'title', 'clustering', 'other',
])

export function safeFeedbackErrorCode(value?: string): string | undefined {
  return value && ERROR_CODE.test(value) ? value : undefined
}

export function safeFailureStage(value?: string | null): string | undefined {
  return value && ALLOWED_FAILURE_STAGES.has(value) ? value : undefined
}

/** Record the latest closed-enum failure in sessionStorage (30 min TTL, zero PII/URLs). */
export function recordRecentFailure(errorCode?: string | null, stage?: string | null, now = Date.now()): void {
  const safeCode = safeFeedbackErrorCode(errorCode || undefined)
  if (!safeCode) return
  const safeStage = safeFailureStage(stage)
  try {
    if (typeof sessionStorage === 'undefined') return
    sessionStorage.setItem(RECENT_FAILURE_KEY, JSON.stringify({ errorCode: safeCode, stage: safeStage, at: now }))
  } catch { /* sessionStorage optional */ }
}

/** Read the latest session failure if recorded within 30 minutes. */
export function readRecentFailure(now = Date.now()): { errorCode: string; stage?: string } | null {
  try {
    if (typeof sessionStorage === 'undefined') return null
    const raw = sessionStorage.getItem(RECENT_FAILURE_KEY)
    if (!raw) return null
    const parsed = JSON.parse(raw) as { errorCode?: string; stage?: string; at?: number }
    if (!parsed || typeof parsed.at !== 'number' || now - parsed.at > RECENT_FAILURE_TTL_MS || parsed.at > now + 60_000) {
      sessionStorage.removeItem(RECENT_FAILURE_KEY)
      return null
    }
    const safeCode = safeFeedbackErrorCode(parsed.errorCode)
    if (!safeCode) return null
    return { errorCode: safeCode, stage: safeFailureStage(parsed.stage) }
  } catch {
    return null
  }
}

export function clearRecentFailure(): void {
  try {
    if (typeof sessionStorage !== 'undefined') sessionStorage.removeItem(RECENT_FAILURE_KEY)
  } catch { /* ignore */ }
}

export function newFeedbackId(): string {
  if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function') return crypto.randomUUID()
  return 'xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx'.replace(/[xy]/g, (ch) => {
    const rand = Math.floor(Math.random() * 16)
    const value = ch === 'x' ? rand : (rand & 0x3) | 0x8
    return value.toString(16)
  })
}

export function scrubText(value: string | undefined, max = 2000): string {
  return (value || '').replace(SECRET, '[redacted]').replace(/\r\n/g, '\n').trim().slice(0, max)
}

export function buildFeedbackDraft(input: FeedbackDraftInput): FeedbackDraft {
  const text = scrubText(input.text, 2000)
  const category = input.category
  const prefix = category === 'idea' ? '[想法] ' : '[反馈] '
  const line = text.split('\n')[0].replace(/\s+/g, ' ').trim()
  const title = (prefix + (line || '应用内反馈')).slice(0, 120)
  const contact = scrubText(input.contact, 200)
  const errorCode = safeFeedbackErrorCode(input.errorCode)
  const recentErrorCode = !errorCode ? safeFeedbackErrorCode(input.recentErrorCode) : undefined
  const recentFailureStage = recentErrorCode ? safeFailureStage(input.recentFailureStage) : undefined
  return {
    feedbackId: input.feedbackId,
    category,
    text,
    contact: contact || undefined,
    source: scrubText(input.source, 40),
    stage: scrubText(input.stage, 80) || undefined,
    errorMessage: scrubText(input.errorMessage, 500) || undefined,
    errorCode,
    recentErrorCode,
    recentFailureStage,
    unexpectedType: scrubText(input.unexpectedType, 40) || undefined,
    transcriptionProvider: ['whisper_local', 'sensevoice_local', 'cloud'].includes(input.transcriptionProvider || '') ? input.transcriptionProvider : undefined,
    transcriptionModel: scrubText(input.transcriptionModel, 80) || undefined,
    version: scrubText(input.version, 40),
    os: scrubText(input.os, 40),
    arch: scrubText(input.arch, 40),
    llmProvider: scrubText(input.llmProvider, 80) || undefined,
    llmModel: scrubText(input.llmModel, 80) || undefined,
    title,
  }
}

/** 发给 PostHog 的字段。不含接口地址。邮箱只出现在这里。 */
export function captureProperties(draft: FeedbackDraft): Record<string, string | number> {
  const props: Record<string, string | number> = {
    feedback_id: draft.feedbackId,
    category: draft.category,
    text: draft.text,
    source: draft.source,
    app_version: draft.version,
    os: draft.os,
    arch: draft.arch,
    analytics_environment: 'production',
    runtime: 'desktop',
    schema_version: 2,
    $lib: 'autoclip-feedback',
  }
  if (draft.contact) props.contact = draft.contact
  if (draft.stage) props.stage = draft.stage
  if (draft.errorMessage) props.error_message = draft.errorMessage
  if (draft.errorCode) props.error_code = draft.errorCode
  if (draft.recentErrorCode) props.recent_error_code = draft.recentErrorCode
  if (draft.recentFailureStage) props.recent_failure_stage = draft.recentFailureStage
  if (draft.unexpectedType) props.unexpected_type = draft.unexpectedType
  if (draft.transcriptionProvider) props.transcription_provider = draft.transcriptionProvider
  if (draft.transcriptionModel) props.transcription_model = draft.transcriptionModel
  if (draft.llmProvider) props.llm_provider = draft.llmProvider
  if (draft.llmModel) props.llm_model = draft.llmModel
  return props
}

function platformLabel(os: string): string {
  if (os === 'macos') return 'macOS 桌面版 (Apple Silicon)'
  if (os === 'windows') return 'Windows 桌面版 (x64)'
  if (os === 'linux') return 'Docker'
  return '源码运行 / From source'
}

function publicLines(draft: FeedbackDraft): string {
  const lines = [
    draft.text,
    '',
    `反馈编号：${draft.feedbackId}`,
    `<!-- feedback-id:${draft.feedbackId} -->`,
    '',
    `版本：${draft.version || '未知'}`,
    `系统：${draft.os || '未知'} / ${draft.arch || '未知'}`,
    `来源：${draft.source || '未知'}`,
  ]
  if (draft.stage) lines.push(`阶段：${draft.stage}`)
  if (draft.errorCode) lines.push(`错误码：${draft.errorCode}`)
  if (draft.recentErrorCode) lines.push(`最近失败码：${draft.recentErrorCode}${draft.recentFailureStage ? ` (${draft.recentFailureStage})` : ''}`)
  if (draft.unexpectedType) lines.push(`异常类型：${draft.unexpectedType}`)
  if (draft.transcriptionProvider) lines.push(`转写模型：${draft.transcriptionProvider}${draft.transcriptionModel ? ` / ${draft.transcriptionModel}` : ''}`)
  if (draft.llmProvider) lines.push(`模型：${draft.llmProvider}${draft.llmModel ? ` / ${draft.llmModel}` : ''}`)
  if (draft.errorMessage) lines.push('', '错误', draft.errorMessage)
  return lines.join('\n').slice(0, 1500)
}

/** 直接送达失败时打开的预填页。链接里没有邮箱。 */
export function githubFallbackUrl(draft: FeedbackDraft): string {
  if (draft.category === 'bug') {
    const params = new URLSearchParams({
      template: 'bug_report.yml',
      title: draft.title,
      version: draft.version || 'unknown',
      model: draft.llmProvider ? `${draft.llmProvider}${draft.llmModel ? ` / ${draft.llmModel}` : ''}` : '未知',
      platform: platformLabel(draft.os),
      source: '不相关 / N/A',
      what: publicLines(draft),
    })
    return `https://github.com/zhouxiaoka/autoclip/issues/new?${params}`
  }
  const params = new URLSearchParams({
    category: draft.category === 'idea' ? 'ideas' : 'q-a',
    title: draft.title,
    body: publicLines(draft),
  })
  return `https://github.com/zhouxiaoka/autoclip/discussions/new?${params}`
}
