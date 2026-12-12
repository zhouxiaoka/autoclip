import React, { useEffect, useState } from 'react'
import ReactDOM from 'react-dom/client'
import { createHashRouter, RouterProvider } from 'react-router-dom'
import { ConfigProvider } from 'antd'
import { theme as antdTheme } from 'antd'
import { useTranslation } from 'react-i18next'
import i18n, { i18nReady } from './i18n'
import dayjs from 'dayjs'
import relativeTime from 'dayjs/plugin/relativeTime'
import timezone from 'dayjs/plugin/timezone'
import utc from 'dayjs/plugin/utc'
import App from './App.tsx'
import ErrorBoundary from './components/ErrorBoundary'
import { ThemeProvider, useTheme } from './context/ThemeContext'
import { initAnalytics, registerSentryUserSync } from './analytics/posthog'
import './analytics/flags'
import { trackLaunch } from './analytics/lifecycle'
import { installDomTranslationGuard } from './utils/domTranslationGuard'
import { initSentry, setAnonymousUser } from './desktop/sentry'
import './index.css'

// 必须在 React 挂载前装好：浏览器网页翻译会移动文本节点，否则 React 更新时整页崩（#100）
installDomTranslationGuard()

initSentry()
registerSentryUserSync(setAnonymousUser)
// 初始化产品分析 / 埋点（无 key 时自动 no-op，不发任何网络请求）
initAnalytics()
// 注册全局属性 + 上报启动/安装/更新事件
void trackLaunch()

// 配置dayjs插件
dayjs.extend(relativeTime)
dayjs.extend(timezone)
dayjs.extend(utc)

type AntdLocale = React.ComponentProps<typeof ConfigProvider>['locale']

const antdLocaleLoaders: Record<string, () => Promise<{ default: AntdLocale }>> = {
  zh: () => import('antd/locale/zh_CN'),
  'zh-TW': () => import('antd/locale/zh_TW'),
  en: () => import('antd/locale/en_US'),
  ja: () => import('antd/locale/ja_JP'),
  ko: () => import('antd/locale/ko_KR'),
  es: () => import('antd/locale/es_ES'),
  pt: () => import('antd/locale/pt_BR'),
  ru: () => import('antd/locale/ru_RU'),
  fr: () => import('antd/locale/fr_FR'),
  id: () => import('antd/locale/id_ID'),
  tr: () => import('antd/locale/tr_TR'),
  vi: () => import('antd/locale/vi_VN'),
  de: () => import('antd/locale/de_DE'),
  it: () => import('antd/locale/it_IT'),
  pl: () => import('antd/locale/pl_PL'),
  th: () => import('antd/locale/th_TH'),
  nl: () => import('antd/locale/nl_NL'),
  uk: () => import('antd/locale/uk_UA'),
  hi: () => import('antd/locale/hi_IN'),
  ar: () => import('antd/locale/ar_EG'),
  fa: () => import('antd/locale/fa_IR'),
}

const dayjsLocaleLoaders: Record<string, { code: string; load: () => Promise<unknown> }> = {
  zh: { code: 'zh-cn', load: () => import('dayjs/locale/zh-cn') },
  'zh-TW': { code: 'zh-tw', load: () => import('dayjs/locale/zh-tw') },
  en: { code: 'en', load: () => import('dayjs/locale/en') },
  ja: { code: 'ja', load: () => import('dayjs/locale/ja') },
  ko: { code: 'ko', load: () => import('dayjs/locale/ko') },
  es: { code: 'es', load: () => import('dayjs/locale/es') },
  pt: { code: 'pt-br', load: () => import('dayjs/locale/pt-br') },
  ru: { code: 'ru', load: () => import('dayjs/locale/ru') },
  fr: { code: 'fr', load: () => import('dayjs/locale/fr') },
  id: { code: 'id', load: () => import('dayjs/locale/id') },
  tr: { code: 'tr', load: () => import('dayjs/locale/tr') },
  vi: { code: 'vi', load: () => import('dayjs/locale/vi') },
  de: { code: 'de', load: () => import('dayjs/locale/de') },
  it: { code: 'it', load: () => import('dayjs/locale/it') },
  pl: { code: 'pl', load: () => import('dayjs/locale/pl') },
  th: { code: 'th', load: () => import('dayjs/locale/th') },
  nl: { code: 'nl', load: () => import('dayjs/locale/nl') },
  uk: { code: 'uk', load: () => import('dayjs/locale/uk') },
  hi: { code: 'hi', load: () => import('dayjs/locale/hi') },
  ar: { code: 'ar', load: () => import('dayjs/locale/ar') },
  fa: { code: 'fa', load: () => import('dayjs/locale/fa') },
}

const loadedAntdLocales = new Map<string, AntdLocale>()
let activeAntdLocale: AntdLocale | undefined

async function loadUiLocale(lang: string): Promise<AntdLocale | undefined> {
  const dayjsEntry = dayjsLocaleLoaders[lang] || dayjsLocaleLoaders.en
  const antdLoader = antdLocaleLoaders[lang] || antdLocaleLoaders.en
  const cached = loadedAntdLocales.get(lang)
  const [, antdResult] = await Promise.allSettled([
    dayjsEntry.load().then(() => { dayjs.locale(dayjsEntry.code) }),
    cached ? Promise.resolve(cached) : antdLoader().then((mod) => {
      loadedAntdLocales.set(lang, mod.default)
      return mod.default
    }),
  ])
  const resolved = antdResult.status === 'fulfilled' ? antdResult.value : loadedAntdLocales.get('en')
  if (resolved) activeAntdLocale = resolved
  return resolved
}

// Native tray follows the same resolved language as the React interface.
const updateTrayLanguage = async () => {
  if (!('__TAURI_INTERNALS__' in window) && !('__TAURI__' in window)) return
  try {
    const { invoke } = await import('@tauri-apps/api/core')
    await invoke('set_tray_language', { language: i18n.language })
  } catch (error) { console.warn('Could not update tray language', error) }
}
void updateTrayLanguage()
i18n.on('languageChanged', () => {
  void updateTrayLanguage()
  void loadUiLocale(i18n.language)
})

function Root() {
  // 统一在根节点接入错误边界，避免运行时异常导致白屏
  return (
    <ErrorBoundary showDetails={import.meta.env.DEV}>
      <App />
    </ErrorBoundary>
  )
}

const router = createHashRouter([{ path: '*', element: <Root /> }])

function ThemedApp() {
  useTranslation()
  const { theme } = useTheme()
  const isDark = theme === 'dark'
  const [antdLocale, setAntdLocale] = useState<AntdLocale | undefined>(() => loadedAntdLocales.get(i18n.language) || activeAntdLocale)

  useEffect(() => {
    let cancelled = false
    const sync = (lang: string) => {
      void loadUiLocale(lang).then((loc) => {
        if (!cancelled && loc) setAntdLocale(loc)
      })
    }
    sync(i18n.language)
    const onChange = (lang: string) => sync(lang)
    i18n.on('languageChanged', onChange)
    return () => {
      cancelled = true
      i18n.off('languageChanged', onChange)
    }
  }, [])

  return (
    <ConfigProvider
      locale={antdLocale}
      direction={i18n.language === 'ar' || i18n.language === 'fa' ? 'rtl' : 'ltr'}
      theme={{
      algorithm: isDark ? antdTheme.darkAlgorithm : antdTheme.defaultAlgorithm,
      token: {
        // Calm Premium tokens — see DESIGN.md
        colorPrimary: isDark ? '#5A8BFF' : '#2D6BFF',
        colorText: isDark ? '#ECEAE6' : '#1A1A19',
        colorTextSecondary: isDark ? '#A6A29B' : '#6E6B66',
        colorBgBase: isDark ? '#19181A' : '#F6F5F3',
        colorBgContainer: isDark ? '#211F22' : '#FFFFFF',
        colorBorder: isDark ? '#2C2A2D' : '#EBE9E4',
        colorBorderSecondary: isDark ? '#232124' : '#F0EEEA',
        borderRadius: 10,
        fontFamily: '"Geist","PingFang SC","Noto Sans SC",system-ui,-apple-system,sans-serif',
        controlHeight: 38,
      },
      components: {
        Button: { borderRadius: 999, controlHeight: 40, fontWeight: 500 },
        Select: { borderRadius: 10 },
        Card: { borderRadiusLG: 16 },
      },
    }}
    >
    <React.StrictMode>
      <RouterProvider router={router} />
    </React.StrictMode>
    </ConfigProvider>
  )
}

async function bootstrap() {
  await Promise.allSettled([i18nReady, loadUiLocale(i18n.language)])
  ReactDOM.createRoot(document.getElementById('root')!).render(
    <ThemeProvider>
      <ThemedApp />
    </ThemeProvider>,
  )
}

void bootstrap()
