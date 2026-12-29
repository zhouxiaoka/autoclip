export const HTML_TEMPLATE_CHOICES = ['editorial', 'street', 'news', 'cinema', 'classic'] as const
export type BuiltinTemplateChoice = (typeof HTML_TEMPLATE_CHOICES)[number]
export type HtmlTemplateChoice = string
export type EditingStyle = HtmlTemplateChoice
export const DEFAULT_HTML_TEMPLATE: BuiltinTemplateChoice = 'editorial'
export const DEFAULT_ZH_HTML_TEMPLATE: BuiltinTemplateChoice = 'classic'
export const TEMPLATE_SLUG_RE = /^[a-z][a-z0-9_-]{1,63}$/

export function isChineseLocale(locale?: string | null): boolean {
  const raw = (locale ?? '').trim().toLowerCase()
  return raw === 'zh' || raw.startsWith('zh-') || raw.startsWith('zh_')
}

function runtimeUiLocale(): string {
  try {
    if (typeof document !== 'undefined' && document.documentElement?.lang) {
      return document.documentElement.lang
    }
  } catch { /* ignore */ }
  try {
    if (typeof localStorage !== 'undefined') {
      const saved = localStorage.getItem('autoclip.language')
      if (saved && saved !== 'system') return saved
    }
  } catch { /* ignore */ }
  try {
    if (typeof navigator !== 'undefined' && navigator.language) {
      return navigator.language
    }
  } catch { /* ignore */ }
  return ''
}

/**
 * Locale-aware default editing style.
 * Chinese UI defaults to built-in `classic` (maps to the classic ASS `interview_zh` packaging family,
 * always bundled offline with zero Chromium overhead). Non-Chinese UI keeps `editorial`.
 */
export function defaultEditingStyle(locale?: string | null): BuiltinTemplateChoice {
  const effective = locale !== undefined ? locale : runtimeUiLocale()
  return isChineseLocale(effective) ? DEFAULT_ZH_HTML_TEMPLATE : DEFAULT_HTML_TEMPLATE
}

export function isBuiltinTemplate(value: string | undefined): value is BuiltinTemplateChoice {
  return Boolean(value && (HTML_TEMPLATE_CHOICES as readonly string[]).includes(value))
}

export function isValidTemplateChoice(value: string | undefined): boolean {
  return Boolean(value && (value === 'classic' || TEMPLATE_SLUG_RE.test(value)))
}

export const REASON_CODES = ['seated_interview', 'street_quick', 'speech', 'default', 'timeout'] as const
export type ReasonCode = (typeof REASON_CODES)[number]

export type StyleSignals = {
  scene: 'seated_interview' | 'street' | 'speech' | 'unknown'
  people: 'solo' | 'duo' | 'group' | 'unknown'
  pace: 'calm' | 'fast' | 'unknown'
  captions: 'bilingual' | 'zh' | 'en' | 'none' | 'unknown'
  duration_bucket: 'short' | 'medium' | 'long' | 'unknown'
}

export type StyleRecommendation = {
  template: EditingStyle
  reason_code: ReasonCode
  matcher_version?: 'v1' | 'v2'
  signals: StyleSignals
}

const EMPTY_SIGNALS: StyleSignals = {
  scene: 'unknown', people: 'unknown', pace: 'unknown', captions: 'unknown', duration_bucket: 'unknown',
}

export function chosenTemplate(value: string | undefined, locale?: string | null): HtmlTemplateChoice {
  return value && isValidTemplateChoice(value) ? value : defaultEditingStyle(locale)
}

/** Import fields for the HTML template. The flag-off path sends nothing. */
export function templateImportFields(enabled: boolean, value: string | undefined, recommended?: string | null, locale?: string | null): { html_template?: HtmlTemplateChoice; recommended_template?: HtmlTemplateChoice } {
  if (!enabled) return {}
  const html_template = chosenTemplate(value, locale)
  const recommended_template = recommended && isValidTemplateChoice(recommended) ? recommended : undefined
  return recommended_template ? { html_template, recommended_template } : { html_template }
}

function oneOf<T extends string>(value: unknown, allowed: readonly T[], fallback: T): T {
  return typeof value === 'string' && (allowed as readonly string[]).includes(value) ? value as T : fallback
}

/** Drop anything that is not an enum. A bad payload falls back to the locale-aware default. */
export function normalizeRecommendation(raw: unknown, locale?: string | null): StyleRecommendation | null {
  if (!raw || typeof raw !== 'object') return null
  const body = raw as Record<string, unknown>
  const signals = body.signals && typeof body.signals === 'object' ? body.signals as Record<string, unknown> : {}
  return {
    template: typeof body.template === 'string' && isValidTemplateChoice(body.template) ? body.template : defaultEditingStyle(locale),
    reason_code: oneOf(body.reason_code, REASON_CODES, 'default'),
    ...(body.matcher_version === 'v1' || body.matcher_version === 'v2' ? { matcher_version: body.matcher_version } : {}),
    signals: {
      scene: oneOf(signals.scene, ['seated_interview', 'street', 'speech', 'unknown'] as const, 'unknown'),
      people: oneOf(signals.people, ['solo', 'duo', 'group', 'unknown'] as const, 'unknown'),
      pace: oneOf(signals.pace, ['calm', 'fast', 'unknown'] as const, 'unknown'),
      captions: oneOf(signals.captions, ['bilingual', 'zh', 'en', 'none', 'unknown'] as const, 'unknown'),
      duration_bucket: oneOf(signals.duration_bucket, ['short', 'medium', 'long', 'unknown'] as const, 'unknown'),
    },
  }
}

export function recommendationTimedOut(locale?: string | null): StyleRecommendation {
  return { template: defaultEditingStyle(locale), reason_code: 'timeout', signals: { ...EMPTY_SIGNALS } }
}

export function recommendationFailed(locale?: string | null): StyleRecommendation {
  return { template: defaultEditingStyle(locale), reason_code: 'default', signals: { ...EMPTY_SIGNALS } }
}

/** A manual choice wins. Otherwise the recommendation replaces the preselected style. */
export function selectionAfterRecommendation(manual: EditingStyle | null, recommended: EditingStyle | null, current: EditingStyle): { selected: EditingStyle; apply: boolean } {
  if (manual) return { selected: manual, apply: false }
  const selected = recommended || current
  return { selected, apply: Boolean(recommended) && selected !== current }
}

export function degradeFromEnvironment(cores: number | undefined, backdrop: boolean, reducedTransparency: boolean): boolean {
  if (reducedTransparency || !backdrop) return true
  return typeof cores === 'number' && cores > 0 && cores <= 2
}

export function supportsBackdrop(): boolean {
  return typeof CSS !== 'undefined' && typeof CSS.supports === 'function' && (CSS.supports('backdrop-filter', 'blur(1px)') || CSS.supports('-webkit-backdrop-filter', 'blur(1px)'))
}

export function intelMacFromHints(platform: string, architecture: string): boolean {
  if (!/mac/i.test(platform)) return false
  if (!architecture || /arm/i.test(architecture)) return false
  return /x86|x64|ia32|amd64/i.test(architecture)
}

export function sceneKey(scene: StyleSignals['scene']): string {
  return `editing_style.scene.${scene}`
}
export function paceKey(pace: StyleSignals['pace']): string {
  return `editing_style.pace.${pace}`
}
export function captionsKey(captions: StyleSignals['captions']): string {
  return `editing_style.captions.${captions}`
}
export function durationKey(bucket: StyleSignals['duration_bucket']): string {
  return `editing_style.duration.${bucket}`
}

export const PREVIEW_SECONDS = 2.5
export const RECOMMEND_TIMEOUT_MS = 2000
