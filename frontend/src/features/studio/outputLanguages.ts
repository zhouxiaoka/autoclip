import { useEffect, useState } from 'react'
import { studioApi } from './api'
import type { OutputLanguageSpec } from './types'

export const FALLBACK_OUTPUT_LANGUAGES: readonly OutputLanguageSpec[] = [
  { code: 'zh', native_name: '简体中文', rtl: false },
  { code: 'zh-Hant', native_name: '繁體中文', rtl: false },
  { code: 'en', native_name: 'English', rtl: false },
  { code: 'ru', native_name: 'Русский', rtl: false },
  { code: 'ja', native_name: '日本語', rtl: false },
  { code: 'ko', native_name: '한국어', rtl: false },
  { code: 'es', native_name: 'Español', rtl: false },
  { code: 'pt', native_name: 'Português', rtl: false },
  { code: 'fr', native_name: 'Français', rtl: false },
  { code: 'de', native_name: 'Deutsch', rtl: false },
  { code: 'ar', native_name: 'العربية', rtl: true },
  { code: 'fa', native_name: 'فارسی', rtl: true },
  { code: 'hi', native_name: 'हिन्दी', rtl: false },
  { code: 'th', native_name: 'ไทย', rtl: false },
  { code: 'uk', native_name: 'Українська', rtl: false },
  { code: 'vi', native_name: 'Tiếng Việt', rtl: false },
  { code: 'id', native_name: 'Bahasa Indonesia', rtl: false },
  { code: 'tr', native_name: 'Türkçe', rtl: false },
  { code: 'it', native_name: 'Italiano', rtl: false },
  { code: 'nl', native_name: 'Nederlands', rtl: false },
  { code: 'pl', native_name: 'Polski', rtl: false },
] as const

let cachedCatalog: OutputLanguageSpec[] | null = null
let inflight: Promise<OutputLanguageSpec[]> | null = null

function normalizeUiCode(uiLocale?: string): string | null {
  if (!uiLocale) return null
  const lowered = uiLocale.trim().replace(/_/g, '-').toLowerCase()
  if (!lowered) return null
  if (lowered === 'zh-tw' || lowered === 'zh-hk' || lowered === 'zh-mo' || lowered === 'zh-hant') return 'zh-Hant'
  if (lowered.startsWith('zh')) return 'zh'
  return lowered.split('-', 1)[0]
}

/** Promote the user's active UI locale to the top of the list so it is one click away. */
export function prioritizeOutputLanguages(
  items: readonly OutputLanguageSpec[],
  uiLocale?: string,
): OutputLanguageSpec[] {
  const list = items.length ? [...items] : [...FALLBACK_OUTPUT_LANGUAGES]
  const active = normalizeUiCode(uiLocale)
  if (!active) return list
  const idx = list.findIndex((item) => item.code.toLowerCase() === active.toLowerCase())
  if (idx <= 0) return list
  const [picked] = list.splice(idx, 1)
  return [picked, ...list]
}

async function fetchOutputLanguages(): Promise<OutputLanguageSpec[]> {
  if (cachedCatalog) return cachedCatalog
  if (typeof studioApi?.capabilities !== 'function') return [...FALLBACK_OUTPUT_LANGUAGES]
  if (!inflight) {
    inflight = studioApi
      .capabilities()
      .then((cap) => {
        const list = Array.isArray(cap?.output_languages) && cap.output_languages.length
          ? cap.output_languages
          : [...FALLBACK_OUTPUT_LANGUAGES]
        cachedCatalog = list
        return list
      })
      .catch(() => [...FALLBACK_OUTPUT_LANGUAGES])
      .finally(() => {
        inflight = null
      })
  }
  return inflight
}

export function useOutputLanguages(uiLocale?: string): OutputLanguageSpec[] {
  const [catalog, setCatalog] = useState<OutputLanguageSpec[]>(() => cachedCatalog || [...FALLBACK_OUTPUT_LANGUAGES])
  useEffect(() => {
    let alive = true
    void fetchOutputLanguages().then((list) => {
      if (alive) setCatalog(list)
    })
    return () => { alive = false }
  }, [])
  return prioritizeOutputLanguages(catalog, uiLocale)
}
