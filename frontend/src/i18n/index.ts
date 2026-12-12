import i18n from 'i18next'
import { initReactI18next } from 'react-i18next'
import { resolveLanguage, readPreference, LANGUAGE_STORAGE_KEY, type Language, type LanguagePreference } from './language'
import { setPromoLocale } from '../features/settings/sponsorPromoState'

type LocaleModule = { default: Record<string, string> } | Record<string, string>

const localeLoaders: Record<Language, () => Promise<LocaleModule>> = {
  zh: () => import('./locales/zh.json'),
  'zh-TW': () => import('./locales/zh-TW.json'),
  en: () => import('./locales/en.json'),
  ja: () => import('./locales/ja.json'),
  ko: () => import('./locales/ko.json'),
  es: () => import('./locales/es.json'),
  pt: () => import('./locales/pt.json'),
  ru: () => import('./locales/ru.json'),
  fr: () => import('./locales/fr.json'),
  id: () => import('./locales/id.json'),
  tr: () => import('./locales/tr.json'),
  vi: () => import('./locales/vi.json'),
  de: () => import('./locales/de.json'),
  it: () => import('./locales/it.json'),
  pl: () => import('./locales/pl.json'),
  th: () => import('./locales/th.json'),
  nl: () => import('./locales/nl.json'),
  uk: () => import('./locales/uk.json'),
  hi: () => import('./locales/hi.json'),
  ar: () => import('./locales/ar.json'),
  fa: () => import('./locales/fa.json'),
}

export const languages = [
  { value: 'zh', label: '简体中文' }, { value: 'zh-TW', label: '繁體中文' },
  { value: 'en', label: 'English' },
  { value: 'ja', label: '日本語' }, { value: 'ko', label: '한국어' },
  { value: 'es', label: 'Español' }, { value: 'pt', label: 'Português (Brasil)' },
  { value: 'ru', label: 'Русский' }, { value: 'fr', label: 'Français' },
  { value: 'id', label: 'Bahasa Indonesia' }, { value: 'tr', label: 'Türkçe' },
  { value: 'vi', label: 'Tiếng Việt' }, { value: 'de', label: 'Deutsch' },
  { value: 'it', label: 'Italiano' }, { value: 'pl', label: 'Polski' },
  { value: 'th', label: 'ไทย' }, { value: 'nl', label: 'Nederlands' },
  { value: 'uk', label: 'Українська' }, { value: 'hi', label: 'हिन्दी' },
  { value: 'ar', label: 'العربية' },
  { value: 'fa', label: 'فارسی' },
] as const

export const localeTags = {
  zh: 'zh-CN', 'zh-TW': 'zh-TW', en: 'en', ja: 'ja', ko: 'ko', es: 'es', pt: 'pt-BR',
  ru: 'ru', fr: 'fr', id: 'id', tr: 'tr', vi: 'vi', de: 'de',
  it: 'it', pl: 'pl', th: 'th', nl: 'nl', uk: 'uk', hi: 'hi', ar: 'ar', fa: 'fa-IR',
} as const
export { readPreference } from './language'

const browserLanguages = () => (typeof navigator !== 'undefined' && Array.isArray(navigator.languages) ? navigator.languages : [])

let currentPreference: LanguagePreference = readPreference()
const initialLanguage: Language = resolveLanguage(currentPreference, browserLanguages())

void i18n.use(initReactI18next).init({
  resources: {},
  lng: initialLanguage,
  fallbackLng: 'en',
  supportedLngs: languages.map(l => l.value),
  keySeparator: false,
  nsSeparator: false,
  initAsync: false,
  interpolation: { escapeValue: false }, // React escapes text and interpolated user content.
  react: { useSuspense: false },
})

const loadedLocales = new Set<Language>()
const inflightLocales = new Map<Language, Promise<void>>()

export async function ensureLocaleLoaded(lang: Language): Promise<void> {
  if (loadedLocales.has(lang) && i18n.hasResourceBundle(lang, 'translation')) return
  const existing = inflightLocales.get(lang)
  if (existing) return existing
  const loader = localeLoaders[lang] || localeLoaders.en
  const task = loader()
    .then((mod) => {
      const bundle = (mod && typeof mod === 'object' && 'default' in mod ? mod.default : mod) as Record<string, string>
      i18n.addResourceBundle(lang, 'translation', bundle, true, true)
      loadedLocales.add(lang)
    })
    .finally(() => {
      inflightLocales.delete(lang)
    })
  inflightLocales.set(lang, task)
  return task
}

export const i18nReady: Promise<void> = ensureLocaleLoaded(initialLanguage)
  .then(() => {
    if (i18n.language === initialLanguage) i18n.emit('languageChanged', initialLanguage)
  })
  .catch(() => ensureLocaleLoaded('en').catch(() => undefined))

export const t = (key: string, values?: Record<string, unknown>): string => i18n.t(key, values ?? {}) as string
export const getLocale = () => localeTags[i18n.language as keyof typeof localeTags] ?? 'en'
const rtlLanguages = new Set<string>(['ar', 'fa'])
const updateDocument = () => {
  if (typeof document !== 'undefined' && document.documentElement) {
    document.documentElement.lang = getLocale()
    document.documentElement.dir = rtlLanguages.has(i18n.language) ? 'rtl' : 'ltr'
  }
  setPromoLocale(i18n.language)
}
updateDocument()
i18n.on('languageChanged', updateDocument)

export async function setLanguage(preference: LanguagePreference) {
  currentPreference = preference
  try { localStorage.setItem(LANGUAGE_STORAGE_KEY, preference) } catch { /* Private/restricted storage: selection still works for this session. */ }
  const nextLanguage = resolveLanguage(preference, browserLanguages())
  await ensureLocaleLoaded(nextLanguage)
  await i18n.changeLanguage(nextLanguage)
}
if (typeof window !== 'undefined' && typeof window.addEventListener === 'function') {
  window.addEventListener('languagechange', () => {
    if (currentPreference === 'system') {
      const nextLanguage = resolveLanguage('system', browserLanguages())
      void ensureLocaleLoaded(nextLanguage).then(() => i18n.changeLanguage(nextLanguage))
    }
  })
}

export default i18n
