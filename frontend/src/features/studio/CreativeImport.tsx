import { trackExperience } from '../../analytics/experience'
import { useTranslation } from 'react-i18next'
import { getLocale, t } from '../../i18n'
import { useEffect, useRef, useState, type DragEvent, type Ref } from 'react'
import { Select } from 'antd'
import { useNavigate } from 'react-router-dom'
import { Btn, Segmented, Dialog, StatusDot, Icon } from '../../ui'
import PlatformPicker from './PlatformPicker'
import type { ChannelReplay } from './ChannelReplays'
import LiveReplayPicker, { type RemoteReplay, type ReplayFileSource } from './LiveReplayPicker'
import { studioApi, errorText, errorCode } from './api'
import { trackAsrReadiness, trackAutoChoiceOverridden, trackImportPreviewShown, trackOneClickStarted, trackOneClickUndone, trackQuickOutputPlatforms } from '../../analytics/studio'
import { telemetryId } from '../../analytics/workflow'
import { featureSnapshot, flagAssigned, flagEnabled, flagValue, useFlag } from '../../analytics/flags'
import TemplatePicker, { chosenTemplate, templateImportFields, type HtmlTemplateChoice } from './TemplatePicker'
import { OutputCaptionsSwitch } from '../settings/OutputCaptionsSetting'
import { OutputBrandingSwitch } from '../settings/OutputBrandingSetting'
import StyleProbeLine from './StyleProbeLine'
import { beginStyleRecommendation, readStyle, subscribeStyle } from './editingStyleSession'
import { defaultImportOptions, FIRST_WINDOW_END_SEC, ImportOptions } from './types'
import ImportPreferences from './ImportPreferences'
import { useOutputLanguages } from './outputLanguages'
import { resolveLauncherOutputLanguage } from './outputLanguageSummary'
import { detectBilingualSrtText } from './bilingualSrt'
import apiClient, { speechApi } from '../../services/api'
import { CLOUD_TRANSCRIPTION_DESTINATION, analysisNeedsSetup, asrReadinessProperties, durationBucket, isLowSpecHardware, probeReadiness, repairDestination, submissionBlock, transcriptionRoute, visibleIssues, type ImportReadiness, type ReadinessCheck, type ReadinessIssue } from './importReadiness'
import ImportSetupCard from './ImportSetupCard'
import { platformLabel } from './platformLabel'
import { clearRememberedTemplate, clearRememberedTemplateForAspect, hasSuccessHistory, readRememberedPlatforms, readRememberedTemplate, readRememberedTemplateForAspect, resolvePlatforms, samePlatforms, takeReuseImport, writeRememberedPlatforms, writeRememberedTemplate, writeRememberedTemplateForAspect, type PlatformSource } from './platformMemory'
import { claimBackgroundWhisperInstall, extractImportUrl, importUrlKind, isVideoFile, shouldArmAutostart, shouldAutoStart, shouldBackgroundInstallWhisper, UNDO_MS } from './pasteStart'
import { readImportPreferences } from './importPreferencesStore'
import TranscriptionGatePrompt from './TranscriptionGatePrompt'
import CalmAsrChoiceCard from './CalmAsrChoiceCard'
import { isRecoveryCode, probeConfig, type RecoveryController } from './transcriptionRecovery'
import { browserCookieRecovery, cookieAssistFromLocation, stageBrowserCookieRecovery, stagedRecoveryUrl } from './browserCookieRecovery'
import { SETTINGS_SAVED_EVENT } from './settingsReturn'
import { useTranscriptionRecovery } from './useTranscriptionRecovery'
import UrlPreview, { shouldSuggestFirstWindow, type UrlInspectPreview } from './UrlPreview'
import SmartRangePicker from './SmartRangePicker'
import { defaultTimestampRange, extractUrlTimestampSec, formatRangeClock, type TimeRange } from './smartRange'
import BatchVideoImport, { batchSession } from './BatchVideoImport'
import type { DurableImportQueue } from './batchImportQueue'
import './studio.css'
import './quick-output.css'

function validationHint(check?: ReadinessCheck | null) {
  if (check?.code === 'model_validation_failed') return t('型号 {{model}} 未通过校验，请更换型号或重新测试。', { model: check.label || '' })
  if (check?.code === 'validation_failed') return t('模型连接未通过校验。请到「设置 → 服务商与模型」按提示改密钥或地址后再生成。')
  return ''
}

const parseImportUrl = (raw: string): string | null => {
  if (typeof extractImportUrl === 'function') return extractImportUrl(raw)
  return importUrlKind(raw) ? raw.trim() : null
}

function issueCopy(item: ReadinessIssue) {
  if (item.code === 'no_model') return t('服务商已保存，请选择精彩片段分析模型。')
  const hint = validationHint(item)
  if (hint) return hint
  if (item.key === 'analysis' && item.code === 'image_model_in_analysis') return t('{{model}} 是生图模型，只能用于封面，不能做分析。请到「设置 → 服务商与模型」改用对话模型后再生成。', { model: item.label || '' })
  if (item.key === 'analysis') return t('分析模型还没配好。连接一家 AI 服务后再生成。')
  if (item.code === 'whisper_installing') return t('正在安装本地转写…')
  if (item.code === 'whisper_not_installed') return t('本地转写还没安装。已有字幕可以直接继续。')
  if (item.code === 'whisper_model_missing') return t('转写模型还没下载。已有字幕可以直接继续。')
  if (item.code === 'whisper_model_downloading') return t('正在下载转写模型…')
  if (item.code === 'whisper_model_failed') return t('转写模型下载失败，请重试。已有字幕可以直接继续。')
  if (item.code === 'sensevoice_not_ready') return t('SenseVoice 还没准备好。已有字幕可以直接继续。')
  if (item.code === 'cloud_not_configured') return t('云端转写还没配好。已有字幕可以直接继续。')
  if (item.key === 'visual' && item.code === 'vision_unsupported') return t('画面理解使用的模型不能看图。请到「设置 → 服务商与模型」换一个能看图的模型后再生成。')
  if (item.key === 'visual') return t('画面分析需要可用的视觉模型。')
  if (item.key === 'ffmpeg') return t('找不到 FFmpeg，暂时无法处理视频。')
  return t('导入条件还没准备好。')
}

function repairLabel(item: ReadinessIssue) {
  if (item.code === 'no_model') return t('选择分析模型')
  if (item.repair === 'settings_ai') return (validationHint(item) || item.code === 'image_model_in_analysis') ? t('去设置修改') : t('连接 AI 服务')
  if (item.repair === 'install_whisper') return item.model ? t('下载转写模型') : t('安装 Whisper')
  if (item.repair === 'settings_transcription') return t('转写设置')
  if (item.repair === 'settings_vision') return t('视觉设置')
  return ''
}


function BrowserCookieControl({ browser, busy, onChange, assist, selectRef, onUploadLocal }: {
  browser: string
  busy: boolean
  onChange: (value: string) => void
  assist: boolean
  selectRef?: Ref<HTMLSelectElement>
  onUploadLocal?: () => void
}) {
  return <>
    <label className="studio-field" htmlFor={assist ? 'studio-browser-cookie' : undefined}>{t("使用浏览器登录状态")}
      <select id={assist ? 'studio-browser-cookie' : undefined} ref={selectRef} value={browser} onChange={event => onChange(event.target.value)} disabled={busy}>
        <option value="">{t("不使用")}</option>
        {['chrome', 'edge', 'safari', 'firefox'].map(name => <option key={name} value={name}>{name}</option>)}
      </select>
    </label>
    <p className="studio-muted">{assist ? t("还没有选择浏览器。选一个已登录的浏览器后再生成。这个浏览器如果正开着，请先完全退出，或换一个浏览器。") : t("仅在下载需要登录时选择，不会自动读取浏览器 Cookie。")}</p>
    {assist && (
      <div className="studio-source-blocked-escape" data-testid="source-blocked-not-ai-hint">
        <p className="studio-muted">{t('studio.source_blocked.not_ai_hint')}</p>
        {onUploadLocal && (
          <div className="studio-actions" style={{ marginTop: 6 }}>
            <Btn size="sm" data-testid="source-blocked-upload-local-btn" disabled={busy} onClick={onUploadLocal}>
              {t('studio.source_blocked.upload_local')}
            </Btn>
          </div>
        )}
      </div>
    )}
  </>
}

const REPLAY_TAB_SEEN_KEY = 'autoclip.seen.live_replay_tab'

function readReplayTabSeen(): boolean {
  try { return typeof localStorage !== 'undefined' && localStorage.getItem(REPLAY_TAB_SEEN_KEY) === '1' }
  catch { return true }
}

function ReplayTabLabel({ active }: { active: boolean }) {
  const [seen, setSeen] = useState(readReplayTabSeen)
  useEffect(() => {
    if (!active || seen) return
    setSeen(true)
    try { localStorage.setItem(REPLAY_TAB_SEEN_KEY, '1') } catch { /* ignore */ }
  }, [active, seen])
  return <span className="replay-tab-label">
    {t('直播回放')}
    {!seen && !active && <span className="replay-new-badge" aria-hidden="true">NEW</span>}
  </span>
}

function uiLocale() {
  try { return getLocale() } catch { return 'en' }
}

function formatFileSize(bytes: number): string {
  if (!Number.isFinite(bytes) || bytes <= 0) return ''
  if (bytes < 1024 * 1024) return `${Math.max(1, Math.round(bytes / 1024))} KB`
  if (bytes < 1024 * 1024 * 1024) return `${(bytes / (1024 * 1024)).toFixed(1)} MB`
  return `${(bytes / (1024 * 1024 * 1024)).toFixed(2)} GB`
}

const BUILTIN_STYLE_KEYS: Record<string, string> = {
  editorial: 'editing_style.editorial.name',
  street: 'editing_style.street.name',
  news: 'editing_style.news.name',
  cinema: 'editing_style.cinema.name',
  classic: 'editing_style.classic.name',
}

function styleDisplayName(htmlTemplate: string | undefined): string {
  if (!htmlTemplate) return t('自动匹配')
  if (htmlTemplate in BUILTIN_STYLE_KEYS) return t(BUILTIN_STYLE_KEYS[htmlTemplate])
  return htmlTemplate
}

function portraitStyleDisplayName(portraitStyle: string | undefined): string {
  if (portraitStyle === 'interview') return t('访谈式（人物窗口）')
  if (portraitStyle === 'podcast') return t('播客式（满屏）')
  return t('自动匹配')
}

const YOUTUBE_LONG_MIN_SEC = 180

function longFormNotice(durationSec: number | null, platforms: string[]) {
  const others = platforms.some(platform => platform !== 'youtube_long')
  if (durationSec != null && durationSec < YOUTUBE_LONG_MIN_SEC) {
    return others
      ? `${t('这段素材不足 3 分钟，做不了 YouTube 横屏。')} ${t('YouTube 横屏会跳过，其他平台照常生成。')}`
      : t('这段素材不足 3 分钟，做不了 YouTube 横屏。')
  }
  return others
    ? t('YouTube 横屏至少需要一条 3 分钟或更长的片段。如果素材做不出这样一条，这个版本会被跳过，其他平台仍会生成。')
    : t('YouTube 横屏至少需要一条 3 分钟或更长的片段。如果素材做不出这样一条，这个版本会被跳过。')
}

function blockMessage(reason: string, readiness?: ImportReadiness | null) {
  if (reason === 'pending') return t('正在确认导入条件…')
  if (reason === 'analysis' || reason === 'visual' || reason === 'transcription') {
    const hint = validationHint(readiness?.checks?.[reason])
    if (hint) return hint
  }
  if (reason === 'analysis') {
    const code = readiness?.checks?.analysis?.code
    if (code === 'no_model') return t('服务商已保存，请选择精彩片段分析模型。')
    if (code === 'image_model_in_analysis') {
      const model = readiness?.checks?.analysis?.label || ''
      return t('{{model}} 是生图模型，只能用于封面，不能做分析。请到「设置 → 服务商与模型」改用对话模型后再生成。', { model })
    }
    return t('请先连接 AI 服务，再导入视频。')
  }
  if (reason === 'transcription') return t('还没有可用的转写。可以附上 SRT 字幕，或先准备好转写。')
  if (reason === 'visual') return readiness?.checks?.visual?.code === 'vision_unsupported'
    ? t('画面理解使用的模型不能看图。请到「设置 → 服务商与模型」换一个能看图的模型后再生成。')
    : t('请先配好画面分析模型，再生成成片。')
  if (reason === 'ffmpeg') return t('找不到 FFmpeg，无法生成成片。')
  return ''
}

// A settings round trip stays in this window. File objects never enter browser storage or history.
type ImportDraft = {
  source: 'link' | 'file' | 'replay'
  url: string
  file: File | null
  subtitle: File | null
  options: ImportOptions
  platforms: string[]
  browser: string
  platformSource: PlatformSource
  workflowMode?: 'clip' | 'auto_edit'
  motionSkin?: 'kinetic_frameless' | 'warm_paper_collage' | 'swiss_editorial'
}
let settingsDraft: ImportDraft | null = null

export type SelectedStyleMeta = {
  id: string
  name: string
  poster: string | null
  previewUrl?: string | null
}

const LANDSCAPE_PLATFORM_SET = new Set(['bilibili', 'youtube_long', 'x', 'linkedin'])

function queryParamFromLocation(key: string): string | null {
  if (typeof window === 'undefined') return null
  const search = window.location?.search || ''
  const hash = window.location?.hash || ''
  const read = (raw: string) => {
    const q = (raw.startsWith('?') ? raw.slice(1) : raw).split('#')[0]
    if (!q) return null
    try { return new URLSearchParams(q).get(key) } catch { return null }
  }
  const qIdx = hash.indexOf('?')
  return read(search) || (qIdx >= 0 ? read(hash.slice(qIdx)) : null)
}

export default function CreativeImport({ onImported, blocked = false, onBlocked, onExample, exampleBusy = false, externalTemplate = null, onTemplateChange, externalLandscapeTemplate = null, onLandscapeTemplateChange, onAspectModeChange, openStyleRequest = 0, selectedStyleMeta = null, selectedLandscapeStyleMeta = null, onOpenStyles, onLocalPreviewFile, localPreviewBusy = false }: {
  onImported: () => Promise<void>
  blocked?: boolean
  onBlocked?: () => void
  onExample?: () => void
  exampleBusy?: boolean
  externalTemplate?: HtmlTemplateChoice | null
  onTemplateChange?: (next: HtmlTemplateChoice) => void
  externalLandscapeTemplate?: HtmlTemplateChoice | null
  onLandscapeTemplateChange?: (next: HtmlTemplateChoice) => void
  onAspectModeChange?: (mode: 'portrait' | 'landscape' | 'dual') => void
  openStyleRequest?: number
  selectedStyleMeta?: SelectedStyleMeta | null
  selectedLandscapeStyleMeta?: SelectedStyleMeta | null
  onOpenStyles?: () => void
  onLocalPreviewFile?: (file: File) => void
  localPreviewBusy?: boolean
}) {
  useTranslation()
  const navigate = useNavigate()
  const remembered = !flagEnabled('autoclip_safe_mode')
  const collapseClassicPlatforms = flagEnabled('remember_platforms')
  const reuse = useRef(takeReuseImport())
  const restored = useRef(reuse.current ? null : settingsDraft).current
  useEffect(() => { settingsDraft = null }, [])
  const initialAspectParam = queryParamFromLocation('aspect')
  const initialPlatforms = useRef(
    reuse.current?.platforms?.length
      ? { platforms: reuse.current.platforms, source: 'user' as PlatformSource }
      : initialAspectParam === 'landscape'
        ? { platforms: [uiLocale().toLowerCase().startsWith('zh') ? 'bilibili' : 'youtube_long'], source: 'user' as PlatformSource }
        : resolvePlatforms(remembered, uiLocale(), readRememberedPlatforms()),
  )
  const initialTemplate = useRef<HtmlTemplateChoice | undefined>(
    restored?.options?.html_template ?? (remembered && typeof readRememberedTemplate === 'function' ? (readRememberedTemplate() ?? undefined) : undefined),
  )
  const initialLandscapeTemplate = useRef<HtmlTemplateChoice | undefined>(
    restored?.options?.landscape_template
      ?? (remembered && typeof readRememberedTemplateForAspect === 'function' ? (readRememberedTemplateForAspect('landscape') ?? undefined) : undefined),
  )
  const initialFileSource = queryParamFromLocation('source') === 'file'
  const [source, setSource] = useState<'link' | 'file' | 'replay'>(restored?.source || (initialFileSource ? 'file' : 'link'))
  const [url, setUrl] = useState(() => {
    if (restored) return restored.url
    const incoming = reuse.current?.sourceUrl || reuse.current?.sourceMeta?.source_url
    return typeof incoming === 'string' ? incoming : ''
  })
  const [file, setFile] = useState<File | null>(restored?.file || null)
  const replayFile = useRef<{ file: File; source: ReplayFileSource; replay?: ChannelReplay } | null>(null)
  const [remote, setRemote] = useState<RemoteReplay>()
  const effectiveSource: 'link' | 'file' = source === 'link' ? 'link' : 'file'
  const activeRemote = effectiveSource === 'file' && !file ? remote : undefined
  const replayOrigin = activeRemote ? (activeRemote.kind === 'obs' ? 'obs' : 'twitch') : effectiveSource === 'file' && replayFile.current?.file === file ? replayFile.current?.source : undefined
  const [subtitle, setSubtitle] = useState<File | null>(restored?.subtitle || null)
  const videoInput = useRef<HTMLInputElement>(null)
  const subtitleInput = useRef<HTMLInputElement>(null)
  const [options, setOptions] = useState<ImportOptions>(() => {
    const freshTemplate = remembered && typeof readRememberedTemplate === 'function' ? (readRememberedTemplate() ?? undefined) : undefined
    const freshLandscape = remembered && typeof readRememberedTemplateForAspect === 'function' ? (readRememberedTemplateForAspect('landscape') ?? undefined) : undefined
    if (restored?.options) {
      return {
        ...restored.options,
        ...(initialAspectParam === 'landscape' && restored.options.aspect === 'portrait' ? { aspect: null } : {}),
        ...(freshTemplate ? { html_template: freshTemplate } : {}),
        ...(freshLandscape ? { landscape_template: freshLandscape } : {}),
      }
    }
    return {
      ...defaultImportOptions,
      ...(initialTemplate.current ? { html_template: initialTemplate.current } : {}),
      ...(initialLandscapeTemplate.current ? { landscape_template: initialLandscapeTemplate.current } : {}),
    }
  })
  const templatesOn = useFlag('pkg_templates_v1') === true
  const visualOn = useFlag('pkg_template_picker_visual') === true
  const hasExplicitTemplateChoiceRef = useRef<boolean>(Boolean(initialTemplate.current || externalTemplate))
  const hasExplicitLandscapeChoiceRef = useRef<boolean>(Boolean(initialLandscapeTemplate.current || externalLandscapeTemplate))
  const autoRecommendedRef = useRef<string | null>(null)
  const autoRecommendedLandscapeRef = useRef<string | null>(null)
  const activeStyleKeyRef = useRef<string | null>(null)
  const activeStyleAspectRef = useRef<'portrait' | 'landscape'>('portrait')
  const onTemplateChangeRef = useRef(onTemplateChange)
  onTemplateChangeRef.current = onTemplateChange
  const onLandscapeTemplateChangeRef = useRef(onLandscapeTemplateChange)
  onLandscapeTemplateChangeRef.current = onLandscapeTemplateChange
  const changeTemplate = (html_template: HtmlTemplateChoice) => {
    hasExplicitTemplateChoiceRef.current = true
    setOptions(prev => ({ ...prev, html_template }))
    if (remembered && typeof writeRememberedTemplate === 'function') writeRememberedTemplate(html_template)
    onTemplateChange?.(html_template)
  }
  const changeLandscapeTemplate = (landscape_template: HtmlTemplateChoice) => {
    hasExplicitLandscapeChoiceRef.current = true
    setOptions(prev => ({ ...prev, landscape_template }))
    if (remembered && typeof writeRememberedTemplateForAspect === 'function') {
      writeRememberedTemplateForAspect('landscape', landscape_template)
    }
    onLandscapeTemplateChange?.(landscape_template)
  }
  useEffect(() => {
    if (!externalTemplate) return
    if (externalTemplate !== autoRecommendedRef.current) {
      hasExplicitTemplateChoiceRef.current = true
    }
    setOptions(prev => prev.html_template === externalTemplate ? prev : { ...prev, html_template: externalTemplate })
    if (remembered && typeof writeRememberedTemplate === 'function') writeRememberedTemplate(externalTemplate)
  }, [externalTemplate, remembered])
  useEffect(() => {
    if (!externalLandscapeTemplate) return
    const isAutoEcho = externalLandscapeTemplate === autoRecommendedLandscapeRef.current
    if (!isAutoEcho) {
      hasExplicitLandscapeChoiceRef.current = true
    }
    setOptions(prev => prev.landscape_template === externalLandscapeTemplate ? prev : { ...prev, landscape_template: externalLandscapeTemplate })
    if (!isAutoEcho && remembered && typeof writeRememberedTemplateForAspect === 'function') {
      writeRememberedTemplateForAspect('landscape', externalLandscapeTemplate)
    }
  }, [externalLandscapeTemplate, remembered])
  const [browser, setBrowser] = useState(restored?.browser || '')
  const [cookieAssistLocal, setCookieAssistLocal] = useState(false)
  const assist = cookieAssistLocal || cookieAssistFromLocation(
    typeof window === 'undefined' ? '' : (window.location?.search || ''),
    typeof window === 'undefined' ? '' : (window.location?.hash || ''),
  )
  const browserRef = useRef<HTMLSelectElement | null>(null)
  useEffect(() => {
    if (!assist) return
    setSource('link')
    const incoming = stagedRecoveryUrl()
    if (incoming) { setUrl(incoming); setFile(null) }
    const node = browserRef.current
    if (!node) return
    try { node.focus() } catch { /* focus is optional */ }
    try { node.scrollIntoView({ block: 'center' }) } catch { /* not a browser */ }
  }, [assist])
  const [platforms, setPlatforms] = useState<string[]>(
    initialAspectParam === 'landscape'
      ? initialPlatforms.current.platforms
      : (restored?.platforms || initialPlatforms.current.platforms),
  )
  const autoEditFlag = useFlag('studio_auto_edit_v1') === true
  const oneClickLauncher = useFlag('studio_one_click_launcher_v1') === true

  // Fetch V2 template recommendation for both portrait and landscape when a real source is present.
  // Never call recommendTemplate on an empty home screen (avoids cold-start 2000ms timeout & 422).
  useEffect(() => {
    if (!templatesOn) {
      activeStyleKeyRef.current = null
      return
    }
    const explicitNonPortrait = options.aspect === 'landscape' || options.aspect === 'original'
    const portrait = !explicitNonPortrait && (
      options.aspect === 'portrait'
      || platforms.some(platform => !LANDSCAPE_PLATFORM_SET.has(platform) && platform !== 'original')
    )
    const recommendAspect: 'portrait' | 'landscape' = portrait ? 'portrait' : 'landscape'
    activeStyleAspectRef.current = recommendAspect
    const trimmedUrl = url.trim()
    const baseKey = effectiveSource === 'file'
      ? (file ? `file:${file.name}:${file.size}:${file.lastModified}` : null)
      : (trimmedUrl ? `url:${trimmedUrl}` : null)
    const key = baseKey ? (recommendAspect === 'landscape' ? `landscape:${baseKey}` : baseKey) : null
    activeStyleKeyRef.current = key
    if (!key || !baseKey) return
    const delay = baseKey.startsWith('url:') ? 400 : 0
    const handle = window.setTimeout(() => {
      if (typeof beginStyleRecommendation !== 'function' || typeof studioApi?.recommendTemplate !== 'function') return
      beginStyleRecommendation(
        key,
        signal => studioApi.recommendTemplate(
          {
            url: effectiveSource === 'link' && trimmedUrl ? trimmedUrl : undefined,
            file: effectiveSource === 'file' ? file : null,
            aspect: recommendAspect,
          },
          signal,
        ),
        recommendAspect,
      )
    }, delay)
    return () => window.clearTimeout(handle)
  }, [templatesOn, options.aspect, platforms, effectiveSource, file, url])

  // Subscribe to style recommendations and auto-apply when the user has not manually chosen a style.
  useEffect(() => {
    if (typeof subscribeStyle !== 'function') return
    const applyIfRecommended = () => {
      const key = activeStyleKeyRef.current
      if (!key) return
      const aspectSlot = activeStyleAspectRef.current
      const snap = readStyle(aspectSlot)
      if (snap.key !== key || snap.status !== 'ready' || !snap.result?.template) return
      if (snap.result.reason_code === 'timeout') return
      const nextTemplate = snap.result.template
      if (aspectSlot === 'landscape') {
        if (hasExplicitLandscapeChoiceRef.current) return
        autoRecommendedLandscapeRef.current = nextTemplate
        setOptions(prev => prev.landscape_template === nextTemplate ? prev : { ...prev, landscape_template: nextTemplate })
        onLandscapeTemplateChangeRef.current?.(nextTemplate)
        return
      }
      if (hasExplicitTemplateChoiceRef.current) return
      autoRecommendedRef.current = nextTemplate
      setOptions(prev => prev.html_template === nextTemplate ? prev : { ...prev, html_template: nextTemplate })
      onTemplateChangeRef.current?.(nextTemplate)
    }
    applyIfRecommended()
    return subscribeStyle(applyIfRecommended)
  }, [])
  const [workflowMode, setWorkflowMode] = useState<'clip' | 'auto_edit'>(restored?.workflowMode || 'clip')
  const [motionSkin, setMotionSkin] = useState<'kinetic_frameless' | 'warm_paper_collage' | 'swiss_editorial'>(restored?.motionSkin || 'kinetic_frameless')
  const [preferences, setPreferences] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [readiness, setReadiness] = useState<ImportReadiness | null>(null)
  const currentReadiness = readiness
  const [settled, setSettled] = useState(false)
  const [platformOpen, setPlatformOpen] = useState(!!reuse.current?.platforms?.length)
  const [languageOpen, setLanguageOpen] = useState(false)
  const outputLanguages = useOutputLanguages(uiLocale())
  const [pending, setPending] = useState<{ trigger: 'paste' | 'drop' } | null>(null)
  const [urlPreview, setUrlPreview] = useState<UrlInspectPreview | null>(null)
  const [previewLoading, setPreviewLoading] = useState(false)
  const previewTicket = useRef(0)
  const previewUrlRef = useRef('')

  const [dragging, setDragging] = useState(false)
  const [longGate, setLongGate] = useState<{ open: boolean; durationSec: number | null; trigger: 'paste' | 'drop' | 'button' }>({ open: false, durationSec: null, trigger: 'button' })
  const [firstWindowGate, setFirstWindowGate] = useState<{ open: boolean; trigger: 'paste' | 'drop' | 'button' }>({ open: false, trigger: 'button' })
  const firstWindowDecided = useRef(false)
  /** Synchronous override so FormData sees the choice before setState flushes (T2). */
  const sourceWindowOverride = useRef<ImportOptions['source_window'] | undefined>(undefined)
  const [rangeOpen, setRangeOpen] = useState(false)
  const [rangeFromTimestamp, setRangeFromTimestamp] = useState(false)
  const lastTimestampUrlRef = useRef('')

  const setSmartRange = (next: TimeRange | null, fromTs = false) => {
    sourceWindowOverride.current = next
    setRangeFromTimestamp(fromTs && next !== null)
    setOptions(prev => ({ ...prev, source_window: next }))
    if (next) firstWindowDecided.current = true
  }

  // State 1: Zero-click URL timestamp magic (?t= / &t= / &start=)
  useEffect(() => {
    const trimmed = url.trim()
    if (source !== 'link' || !trimmed) {
      if (rangeFromTimestamp) setSmartRange(null, false)
      lastTimestampUrlRef.current = ''
      return
    }
    const ts = extractUrlTimestampSec(trimmed)
    if (ts !== null && ts > 0) {
      const dur = urlPreview?.duration ?? urlPreview?.duration_sec ?? null
      const key = `${trimmed}::${dur ?? ''}`
      if (lastTimestampUrlRef.current !== key) {
        lastTimestampUrlRef.current = key
        setSmartRange(defaultTimestampRange(ts, dur), true)
      }
    } else if (rangeFromTimestamp) {
      setSmartRange(null, false)
      lastTimestampUrlRef.current = ''
    }
  }, [url, source, urlPreview?.duration, urlPreview?.duration_sec])

  const rangeDurationSec = effectiveSource === 'file'
    ? longGate.durationSec
    : (urlPreview?.duration ?? urlPreview?.duration_sec ?? longGate.durationSec ?? null)
  const rangeChapters = effectiveSource === 'link' ? (urlPreview?.chapters || []) : []
  const activeRange = options.source_window
    ? { start: options.source_window.start, end: options.source_window.end }
    : null
  useEffect(() => {
    if (activeRemote) {
      if (activeRemote.kind === 'obs') {
        setLongGate(prev => ({ ...prev, durationSec: Math.round(activeRemote.seconds) || null })); return
      }
      const parts = /^(?:(\d+)h)?(?:(\d+)m)?(?:(\d+)s)?$/.exec(activeRemote.duration ?? '')
      const seconds = parts ? Number(parts[1] || 0) * 3600 + Number(parts[2] || 0) * 60 + Number(parts[3] || 0) : 0
      setLongGate(prev => ({ ...prev, durationSec: seconds || null })); return
    }
    if (effectiveSource !== 'file' || !file) {
      setLongGate(prev => prev.durationSec == null ? prev : { ...prev, durationSec: null })
      return
    }
    let cancel = false
    let objectUrl = ''
    try { objectUrl = URL.createObjectURL(file) } catch { return }
    const video = document.createElement('video')
    video.preload = 'metadata'
    const finish = (durationSec: number | null) => {
      if (objectUrl) { URL.revokeObjectURL(objectUrl); objectUrl = '' }
      if (!cancel) setLongGate(prev => ({ ...prev, durationSec }))
    }
    video.onloadedmetadata = () => finish(Number.isFinite(video.duration) ? video.duration : null)
    video.onerror = () => finish(null)
    video.src = objectUrl
    return () => { cancel = true; if (objectUrl) URL.revokeObjectURL(objectUrl) }
  }, [file, source, activeRemote])
  const platformSource = useRef<PlatformSource>(restored?.platformSource || initialPlatforms.current.source)
  const overridden = useRef(false)
  const starting = useRef(false)
  const inspectingSubmit = useRef(false)
  const recoverRef = useRef<RecoveryController>(null as unknown as RecoveryController)
  const submitRef = useRef<(trigger: 'paste' | 'drop' | 'button', fresh?: ImportReadiness | null, confirmed?: boolean) => Promise<void>>(async () => {})
  const allowLink = flagEnabled('link_import_without_whisper')
  const dropZone = flagEnabled('import_drop_zone')
  const hidePreferences = flagEnabled('hide_legacy_entrypoints')
  const pasteFlag = String(flagValue('one_click_paste_start'))
  const platformSubtitles = source === 'link' && previewUrlRef.current === url.trim() && urlPreview?.preview_route === 'platform_subtitle'
  const hasSourceInput = Boolean(
    file
    || activeRemote
    || (source === 'link' && previewUrlRef.current === url.trim() && urlPreview?.preview_route === 'local_transcription'),
  )
  const blockOptions = {
    source: effectiveSource,
    allowLinkWithoutWhisper: allowLink || platformSubtitles,
    hasSourceInput,
    skipTranscription: Boolean(options.skip_transcription),
  }
  const transcriber = readiness?.checks?.transcription
  const isTranscriptionInProgress = transcriber?.code === 'whisper_installing' || transcriber?.code === 'whisper_model_downloading'
  const needsSourceTranscript = !subtitle && !platformSubtitles && !options.skip_transcription &&
    (effectiveSource === 'file' ? !!file : urlPreview?.preview_route === 'local_transcription') &&
    transcriber?.ok === false && !transcriber.skippable && !isTranscriptionInProgress
  const subtitleLabel = subtitle?.name || (platformSubtitles ? t('平台字幕') : '')
  const latestDraft = useRef<ImportDraft | null>(null)
  latestDraft.current = { source, url, file, subtitle, options, platforms, browser, platformSource: platformSource.current, workflowMode, motionSkin }
  useEffect(() => () => {
    // Navigating to Settings or the Styles Library preserves an unfinished import.
    const route = window.location?.hash?.split('?')[0]
    if (route === '#/settings' || route === '#/styles') settingsDraft = latestDraft.current
  }, [])
  const openSettings = (destination: string) => {
    settingsDraft = latestDraft.current
    navigate(destination + (destination.includes('?') ? '&' : '?') + 'return_import=1')
  }
  useEffect(() => {
    // The first-run dialog and the settings page save through the same notification.
    // This page stays mounted across that save, so the mount probe would stay stale until reload.
    let ticket = 0
    const load = () => {
      const current = ++ticket
      studioApi.readiness()
        .then(value => {
          if (current !== ticket) return
          setReadiness(value)
          trackAsrReadiness(asrReadinessProperties(value, false))
        })
        .catch(() => { if (current === ticket) setReadiness(null) })
        .finally(() => { if (current === ticket) setSettled(true) })
    }
    load()
    window.addEventListener(SETTINGS_SAVED_EVENT, load)
    return () => { ticket += 1; window.removeEventListener(SETTINGS_SAVED_EVENT, load) }
  }, [])
  useEffect(() => {
    if (!hidePreferences || restored) return
    const stored = readImportPreferences()
    if (stored) setOptions(current => ({ ...stored, instruction: current.instruction }))
  }, [hidePreferences])
  const analysisBlocked = analysisNeedsSetup(readiness)
  useEffect(() => {
    const code = readiness?.checks?.transcription?.code
    const warmAfterSetup = !blocked && !analysisBlocked && (code === 'whisper_not_installed' || code === 'whisper_model_missing')
    if (!shouldBackgroundInstallWhisper(allowLink, code) && !warmAfterSetup) return
    if (recoverRef.current?.state?.phase !== 'idle') return
    if (!claimBackgroundWhisperInstall()) return
    // #371 & v1.6.5 warmup: once AI analysis is ready, warm local transcription in the background
    // so the 95% of imports without subtitles don't stall after submit.
    void recoverRef.current.install({ background: true })
  }, [allowLink, blocked, analysisBlocked, readiness?.checks?.transcription?.code])
  useEffect(() => {
    if (!pending) return
    const timer = window.setTimeout(() => {
      const trigger = pending.trigger
      setPending(null)
      void submitRef.current(trigger)
    }, UNDO_MS)
    return () => window.clearTimeout(timer)
  }, [pending])
  useEffect(() => {
    if (pasteFlag !== 'autostart' && !dropZone) return
    const onPaste = (event: ClipboardEvent) => {
      const target = event.target
      if (target instanceof HTMLElement && target.closest('.ac-import-setup')) return
      if (target instanceof HTMLElement && target.closest('input, textarea, [contenteditable="true"]') && !target.closest('.ac-creative-import')) return
      const text = event.clipboardData?.getData('text') || ''
      const extracted = parseImportUrl(text)
      if (!extracted || !shouldAutoStart(pasteFlag, 'paste')) return
      event.preventDefault()
      arm('paste', { url: extracted })
    }
    window.addEventListener('paste', onPaste)
    return () => window.removeEventListener('paste', onPaste)
  }, [pasteFlag, dropZone, busy, settled, allowLink, source, analysisBlocked])
  const issues = visibleIssues(readiness, !!subtitle, blockOptions)
  const repair = async (item: ReadinessIssue) => {
    // #353: the readiness list's install button goes through the one recovery controller (no second install flow).
    if (item.repair === 'install_whisper') {
      resumeSubmit.current = false
      setError('')
      recover.open(item.code, item.model)
      await recover.install()
      return
    }
    if (item.repair === 'settings_ai' && blocked) { onBlocked?.(); return }
    const destination = item.code === 'no_model' ? '/settings?section=analysis' : repairDestination(item.repair)
    if (destination) openSettings(destination)
  }
  // #418 rewrite: the one install-recovery controller (shared with the confirm page): install -> download ->
  // ready (continues by itself) / failed / timeout (retry or transcription settings).
  // Done waiting -> the same import continues by itself (#232); the 继续导入 button is the manual exit.
  // #349: continue with the report the controller just read, never the page's cached readiness.
  // #370: only a submit that was blocked on the install continues by itself; a download started from the list
  // (or in the background) just refreshes readiness when it finishes.
  const resumeSubmit = useRef(false)
  const recoveryDone = (report: ImportReadiness | null) => {
    if (resumeSubmit.current) { continueAfterRecovery(report); return }
    recover.close(); if (report) setReadiness(report)
  }
  const continueAfterRecovery = (report: ImportReadiness | null) => { resumeSubmit.current = false; recover.close(); setError(''); if (report) setReadiness(report); void submitRef.current?.('button', report) }
  const [recovery, recover] = useTranscriptionRecovery({ readiness: signal => studioApi.readinessProbe(signal), getRuntimeStatus: signal => speechApi.getRuntimeStatus(probeConfig(signal)), getModels: signal => speechApi.getModels(probeConfig(signal)), installRuntime: signal => speechApi.installRuntime({ signal }), downloadModel: (model, signal) => speechApi.downloadModel(model, { signal }) }, { onReady: report => recoveryDone(report), onReport: report => setReadiness(report) })
  recoverRef.current = recover
  const repairing = recovery.phase === 'installing' || recovery.phase === 'downloading'
  const changePlatforms = (next: string[]) => {
    setPlatforms(next)
    if (!next.includes('youtube_long')) setLongGate(prev => prev.open ? { ...prev, open: false } : prev)
    if (remembered) writeRememberedPlatforms(next)
    else platformSource.current = 'user'
    if (samePlatforms(next, initialPlatforms.current.platforms)) return
    platformSource.current = 'user'
    if (overridden.current) return
    // One event if either flag is assigned, so remembering and override tracking do not double count.
    if (!(flagAssigned('remember_platforms') || flagAssigned('track_overrides'))) return
    overridden.current = true
    trackAutoChoiceOverridden({ field: 'platform', stage: 'pre_import' }, true)
  }
  const readyToStart = (trigger: 'paste' | 'drop' | 'button', next?: { url?: string; file?: File | null }, readiness: ImportReadiness | null = currentReadiness, preview = urlPreview) => {
    if (blocked) { trackExperience('import_blocked', { reason: 'setup_required', placement: 'home_setup' }); setError(t("请先连接 AI 服务，再导入视频。")); onBlocked?.(); return false }
    const nextFile = next && 'file' in next ? next.file : file
    const nextUrl = next?.url ?? url
    const nextSource = next?.file ? 'file' : next?.url ? 'link' : effectiveSource
    if (nextSource === 'file' ? !nextFile && !activeRemote : !nextUrl.trim()) { setError(t("请先添加视频文件或链接")); return false }
    const previewNeedsLocalAsr = previewUrlRef.current === nextUrl.trim() && preview?.preview_route === 'local_transcription'
    const reason = submissionBlock(readiness, !!subtitle, settled, { source: nextSource, allowLinkWithoutWhisper: !previewNeedsLocalAsr && (allowLink || (previewUrlRef.current === nextUrl.trim() && preview?.preview_route === 'platform_subtitle')) })
    if (reason === 'pending') { setError(blockMessage(reason, readiness)); return false }
    trackAsrReadiness(asrReadinessProperties(readiness, !!subtitle))
    const check = readiness?.checks?.transcription
    if (reason === 'transcription' && !subtitle && !check?.skippable && isRecoveryCode(check?.code)) {
      setError(''); resumeSubmit.current = true; recover.open(check!.code, check!.model); return false
    }
    if (reason) { setError(blockMessage(reason, readiness)); return false }
    if (trigger !== 'button') setError('')
    return true
  }
  const clearPreview = () => {
    previewTicket.current += 1
    previewUrlRef.current = ''
    setUrlPreview(null)
    setPreviewLoading(false)
  }
  const inspectInFlight = useRef<{ url: string; ticket: number; promise: Promise<UrlInspectPreview | null> } | null>(null)
  const inspectTimedOut = useRef(false)
  const previewBrowserRef = useRef('')
  const inspect = async (nextUrl: string, _trigger: 'paste' | 'drop' | 'blur' = 'paste') => {
    const trimmed = parseImportUrl(nextUrl) || nextUrl.trim()
    if (!importUrlKind(trimmed)) { clearPreview(); return null }
    if (previewUrlRef.current === trimmed && previewBrowserRef.current === (browser || '') && urlPreview) return urlPreview
    const ticket = ++previewTicket.current
    previewUrlRef.current = trimmed
    previewBrowserRef.current = browser || ''
    inspectTimedOut.current = false
    setPreviewLoading(true)
    setPending(null)
    try {
      const result = await studioApi.inspectUrl({
        url: trimmed,
        ...(browser ? { browser } : {}),
      })
      if (ticket !== previewTicket.current) return null
      const preview = result as UrlInspectPreview
      setUrlPreview(preview)
      if (preview.preview_route === 'platform_subtitle' && (recoverRef.current?.state?.phase === 'failed' || recoverRef.current?.state?.phase === 'timeout' || recoverRef.current?.state?.phase === 'install_required')) {
        recoverRef.current.close()
      }
      setLongGate(prev => ({ ...prev, durationSec: typeof preview.duration === 'number' ? preview.duration : null }))
      trackImportPreviewShown({
        route: preview.preview_route,
        duration_bucket: durationBucket(preview.duration),
        has_platform_subtitle: !!(preview.has_manual_subtitle || preview.has_auto_subtitle),
      })
      return preview
    } catch (e) {
      if (ticket !== previewTicket.current) return null
      setUrlPreview(null)
      const errObj = e as { code?: string; response?: { status?: number } } | null
      const status = errObj?.response?.status
      inspectTimedOut.current = status === 504 || errObj?.code === 'ECONNABORTED' || errObj?.code === 'ETIMEDOUT'
      const code = errorCode(e)
      if (code && /^[a-z][a-z0-9_]{1,47}$/.test(code)) {
        try {
          if (typeof sessionStorage !== 'undefined') {
            sessionStorage.setItem('autoclip.feedback.recent_failure.v1', JSON.stringify({ errorCode: code, stage: 'ingest', at: Date.now() }))
          }
        } catch { /* ignore */ }
      }
      const message = t(errorText(e))
      if (browserCookieRecovery(code, errorText(e))) {
        stageBrowserCookieRecovery(trimmed)
        setCookieAssistLocal(true)
      }
      setError(message)
      return null
    } finally {
      if (ticket === previewTicket.current) setPreviewLoading(false)
    }
  }
  const runInspect = (nextUrl: string, trigger: 'paste' | 'drop' | 'blur') => {
    const url = nextUrl.trim()
    const pending = inspectInFlight.current
    if (pending?.url === url && pending.ticket === previewTicket.current) return pending.promise
    const promise = inspect(url, trigger)
    inspectInFlight.current = { url, ticket: previewTicket.current, promise }
    void promise.finally(() => { if (inspectInFlight.current?.promise === promise) inspectInFlight.current = null })
    return promise
  }
  const runInspectRef = useRef(runInspect)
  runInspectRef.current = runInspect
  useEffect(() => {
    if (source !== 'link' || busy || blocked || analysisBlocked) return
    const extracted = parseImportUrl(url)
    if (!extracted || !importUrlKind(extracted)) return
    if (previewUrlRef.current === extracted && previewBrowserRef.current === (browser || '')) return
    const timer = window.setTimeout(() => {
      void runInspectRef.current(extracted, 'paste')
    }, 400)
    return () => window.clearTimeout(timer)
  }, [url, source, browser, busy, blocked, analysisBlocked])
  const needsPreviewTranscriptionInstall = !!(
    urlPreview?.preview_route === 'local_transcription'
    && readiness?.checks?.transcription?.ok === false
    && !subtitle
    && !readiness?.checks?.transcription?.skippable
    && isRecoveryCode(readiness?.checks?.transcription?.code)
  )
  const arm = (trigger: 'paste' | 'drop', next: { url?: string; file?: File }) => {
    // drop, global paste and the file picker all come through here; while a submit is running
    // (including its readiness re-check) the source is locked, so what is shown is what gets uploaded.
    if (starting.current) return
    setRemote(undefined)
    if (next.file) {
      setFile(next.file); setUrl(''); setSource('file'); clearPreview()
      if (analysisBlocked) return
      if (!shouldAutoStart(pasteFlag, trigger)) return
      if (!readyToStart(trigger, next)) return
      setPending({ trigger })
      return
    }
    if (next.url) { setUrl(next.url); setFile(null); setSource('link') }
    // The setup card owns the zone. Keep the material, but do not start or reopen the overlay.
    if (analysisBlocked) return
    // F4: inspect first; autostart countdown begins only after the preview card is ready.
    void (async () => {
      const preview = await runInspect(next.url || '', trigger)
      if (!preview) return
      if (!shouldArmAutostart(pasteFlag, trigger, true)) return
      const needsInstall = preview.preview_route === 'local_transcription'
        && readiness?.checks?.transcription?.ok === false
        && !subtitle
        && !readiness?.checks?.transcription?.skippable
        && isRecoveryCode(readiness?.checks?.transcription?.code)
      if (needsInstall) return
      if (!readyToStart(trigger, next, readiness, preview)) return
      setPending({ trigger })
    })()
  }
  const undo = () => {
    const trigger = pending?.trigger
    setPending(null)
    if (trigger) trackOneClickUndone({ trigger }, flagAssigned('one_click_paste_start'))
  }
  const submit = async (trigger: 'paste' | 'drop' | 'button' = 'button', fresh?: ImportReadiness | null, confirmed = false) => {
    if (starting.current || inspectingSubmit.current) return
    if (trigger === 'button') setPending(null)
    let preview = urlPreview
    const normalizedUrl = source === 'link' ? (parseImportUrl(url) || url.trim()) : ''
    if (source === 'link' && normalizedUrl && normalizedUrl !== url) setUrl(normalizedUrl)
    if (source === 'link' && normalizedUrl && !importUrlKind(normalizedUrl)) {
      // Surface an immediate validation error instead of silently returning when inspect() rejects non-Bilibili/YouTube links (#831).
      setError(t('请输入有效的B站或YouTube视频链接'))
      return
    }
    if (source === 'link' && normalizedUrl && !preview) {
      inspectingSubmit.current = true
      setBusy(true)
      try {
        preview = await runInspect(normalizedUrl, 'blur')
      } finally {
        inspectingSubmit.current = false
        setBusy(false)
      }
      if (starting.current) return
      if (!preview && !inspectTimedOut.current) return
    }
    if (source === 'link' && preview?.preview_route === 'local_transcription'
      && readiness?.checks?.transcription?.ok === false
      && !subtitle
      && !readiness?.checks?.transcription?.skippable
      && isRecoveryCode(readiness?.checks?.transcription?.code)) {
      const check = readiness?.checks?.transcription
      resumeSubmit.current = true
      recover.open(check!.code, check!.model)
      return
    }
    if (platforms.includes('youtube_long') && !confirmed) {
      if (!readyToStart(trigger, undefined, fresh ?? readiness, preview)) return
      setLongGate(prev => ({ ...prev, open: true, trigger }))
      return
    }
    // T2: file import (or link without UrlPreview dual buttons) — ask before spending ASR on a long first source.
    const durationForWindow = source === 'link'
      ? (typeof preview?.duration === 'number' ? preview.duration : null)
      : longGate.durationSec
    if (
      !confirmed
      && !firstWindowDecided.current
      && shouldSuggestFirstWindow(hasSuccessHistory(), durationForWindow)
    ) {
      if (!readyToStart(trigger, undefined, fresh ?? readiness, preview)) return
      setFirstWindowGate({ open: true, trigger })
      return
    }
    // one busy state from the click on. The re-probe below can wait, and the inputs stay locked
    // (busy disables them) so the request carries exactly what the user saw when they clicked.
    starting.current = true
    setBusy(true)
    try {
      let report = fresh ?? readiness
      if (settled && !report) {
        // (PM): re-check up to 3 times; still unknown -> send the import and let the backend gate answer (422).
        report = await probeReadiness(() => studioApi.readiness())
        if (report) setReadiness(report)
      }
      if (!readyToStart(trigger, undefined, report, preview)) return
      setError('')
      const flowId = telemetryId()
      const body = new FormData()
      if (activeRemote?.kind === 'obs') {
        body.append('obs_capture_id', activeRemote.id)
        body.append('replay_source', 'obs')
      } else if (activeRemote && 'direct_video_id' in activeRemote && activeRemote.direct_video_id) {
        body.append('twitch_video_id', activeRemote.direct_video_id)
        body.append('channel_replay_id', activeRemote.id)
        body.append('replay_source', 'twitch_file')
      } else {
        if (replayOrigin && replayFile.current?.replay) body.append('channel_replay_id', replayFile.current.replay.id)
        if (replayOrigin) body.append('replay_source', replayOrigin + '_file')
      }
      body.append('goal', replayOrigin ? 'auto' : options.goal); body.append('language', options.language); body.append('instruction', options.instruction)
      if (options.skip_transcription) body.append('skip_transcription', 'true')
      platforms.forEach(platform => body.append('platforms', platform))
      body.append('auto_start', 'true')
      body.append('portrait_style', options.portrait_style || 'auto')
      const explicitNonPortrait = options.aspect === 'landscape' || options.aspect === 'original'
      const explicitPortrait = options.aspect === 'portrait'
      const portraitChosen = !explicitNonPortrait && (explicitPortrait || platforms.some(platform => !LANDSCAPE_PLATFORM_SET.has(platform) && platform !== 'original'))
      const landscapeChosen = !explicitPortrait && (explicitNonPortrait || platforms.some(platform => LANDSCAPE_PLATFORM_SET.has(platform) || platform === 'original'))
      const baseStyleKey = templatesOn
        ? (effectiveSource === 'file' ? (file ? `file:${file.name}:${file.size}:${file.lastModified}` : null) : (url.trim() ? `url:${url.trim()}` : null))
        : null
      const portraitSnap = readStyle('portrait')
      const landscapeSnap = readStyle('landscape')
      const validPortraitSnap = Boolean(baseStyleKey && portraitSnap.key === baseStyleKey && portraitSnap.status === 'ready' && portraitSnap.result && portraitSnap.result.reason_code !== 'timeout')
      const landscapeKey = baseStyleKey ? `landscape:${baseStyleKey}` : null
      const validLandscapeSnap = Boolean(landscapeKey && landscapeSnap.key === landscapeKey && landscapeSnap.status === 'ready' && landscapeSnap.result && landscapeSnap.result.reason_code !== 'timeout')
      const portraitRecommendation = validPortraitSnap ? portraitSnap.result?.template : undefined
      const landscapeRecommendation = validLandscapeSnap ? landscapeSnap.result?.template : undefined
      const portraitFields = portraitChosen ? templateImportFields(templatesOn, options.html_template, portraitRecommendation) : {}
      const landscapeTemplateValue = options.landscape_template || landscapeRecommendation || 'classic'
      const landscapeFields = landscapeChosen ? templateImportFields(templatesOn, landscapeTemplateValue, landscapeRecommendation) : {}
      const primaryHtmlTemplate = portraitChosen ? portraitFields.html_template : landscapeFields.html_template
      const primaryRecommendedTemplate = portraitChosen ? portraitFields.recommended_template : landscapeFields.recommended_template
      const primarySnap = portraitChosen ? (validPortraitSnap ? portraitSnap : null) : (validLandscapeSnap ? landscapeSnap : null)
      if (primaryHtmlTemplate) body.append('html_template', primaryHtmlTemplate)
      if (landscapeChosen && landscapeFields.html_template) body.append('landscape_template', landscapeFields.html_template)
      if (primaryRecommendedTemplate) body.append('recommended_template', primaryRecommendedTemplate)
      if (primarySnap?.result?.matcher_version) body.append('matcher_version', primarySnap.result.matcher_version)
      if (autoEditFlag) {
        body.append('workflow_mode', workflowMode)
        body.append('motion_skin', motionSkin)
      }
      const baseFeatures = featureSnapshot()
      const features = isLowSpecHardware() && !flagAssigned('render_top_first')
        ? { ...baseFeatures, render_top_first: 'top3' as const }
        : baseFeatures
      body.append('features', JSON.stringify(features))
      if (options.aspect) body.append('aspect', options.aspect)
      if (options.duration) body.append('duration', String(options.duration))
      if (features.studio_automotion_beta_v1 === false) body.append('auto_motion_mode', 'off')
      else if (options.auto_motion_mode) body.append('auto_motion_mode', options.auto_motion_mode)
      const windowChoice = sourceWindowOverride.current !== undefined ? sourceWindowOverride.current : options.source_window
      if (windowChoice && typeof windowChoice.end === 'number') {
        body.append('source_window_start', String(windowChoice.start ?? 0))
        body.append('source_window_end', String(windowChoice.end))
      }
      if (subtitle) body.append('subtitle', subtitle)
      body.append('name', (activeRemote ? activeRemote.title : file && effectiveSource === 'file' ? file.name.replace(/\.[^.]+$/, '') : t("智能剪辑")).slice(0, 180))
      if (effectiveSource === 'file' && file) body.append('video', file)
      else if (!activeRemote) { body.append('url', normalizedUrl || url.trim()); if (browser) body.append('browser', browser) }
      body.append('flow_id', flowId)
      const skippedWhisper = allowLink && effectiveSource !== 'file' && !!readiness && !readiness?.checks?.transcription?.ok && !subtitle
      const result = await studioApi.import(body)
      trackOneClickStarted({
        trigger, flow_id: flowId, platform_count: platforms.length, platform_source: platformSource.current,
        has_subtitle: !!subtitle, transcription_route: transcriptionRoute({
          hasSubtitle: !!subtitle,
          code: readiness?.checks?.transcription?.code,
          skippedWhisper,
          previewRoute: source === 'link' ? preview?.preview_route : undefined,
        }),
      }, flagAssigned('one_click_paste_start') || flagAssigned('remember_platforms') || flagAssigned('link_import_without_whisper') || flagAssigned('import_drop_zone') || flagEnabled('studio_one_click_launcher_v1'))
      trackQuickOutputPlatforms({ platform_count: platforms.length, selected_platforms: platforms, portrait_style: options.portrait_style || 'auto' })
      if (remembered) {
        writeRememberedPlatforms(platforms)
        if (portraitChosen && (portraitFields.html_template || options.html_template) && typeof writeRememberedTemplate === 'function') {
          writeRememberedTemplate(portraitFields.html_template || options.html_template)
        }
        if (landscapeChosen && (landscapeFields.html_template || options.landscape_template) && typeof writeRememberedTemplateForAspect === 'function') {
          writeRememberedTemplateForAspect('landscape', landscapeFields.html_template || options.landscape_template)
        }
      }
      // Project refresh should never make a successful import look like an upload failure.
      void onImported().catch(() => undefined)
      navigate(`/project/${result.project_id}`)
    } catch (e) {
      // the backend gate sends a stable code; the prompt is chosen from it, never from the text.
      const code = errorCode(e)
      if (isRecoveryCode(code)) { setError(''); resumeSubmit.current = true; recover.open(code as string, readiness?.checks?.transcription?.model) }
      else if (activeRemote?.kind === 'obs' && errorText(e) === 'replay_unavailable') setError(t('replays.requestError'))
      else if (activeRemote?.kind === 'twitch' && errorText(e) === 'channel_reconnect') setError(t('channels.reconnect'))
      else if (activeRemote?.kind === 'twitch' && ['channel_provider', 'channel_network', 'archive_unavailable', 'replay_download_failed', 'replay_download_busy', 'channel_mismatch'].includes(errorText(e))) setError(t('channels.directFailed'))
      else setError(t(errorText(e)))  // includes coded source refusals (source_unreadable ...): shown at once
    } finally { starting.current = false; setBusy(false) }
  }
  const [bilingualSrt, setBilingualSrt] = useState(false)
  const subtitleReadTicketRef = useRef(0)
  const clearSubtitle = () => {
    subtitleReadTicketRef.current += 1
    setSubtitle(null)
    setBilingualSrt(false)
  }
  const attachSubtitle = (picked?: File) => {
    if (!picked) return
    if (!picked.name.toLowerCase().endsWith('.srt') || !picked.size || picked.size > 2 * 1024 * 1024) {
      setError(t('请选择 2 MB 以内的非空 SRT 字幕文件。'))
      return
    }
    resumeSubmit.current = false
    recover.close()
    setError('')
    setPending(null)
    setSubtitle(picked)
    setBilingualSrt(false)
    const ticket = ++subtitleReadTicketRef.current
    if (typeof picked.slice === 'function') {
      void picked.slice(0, 65536).text().then(sample => {
        if (subtitleReadTicketRef.current !== ticket) return
        if (detectBilingualSrtText(sample)) {
          setBilingualSrt(true)
          setOptions(prev => ({ ...prev, subtitle_mode: 'bilingual' }))
        }
      }).catch(() => undefined)
    }
  }
  submitRef.current = submit
  const pickVideos = (files: File[]) => {
    if (starting.current || !files.length) return
    if (files.length === 1) {
      if (isVideoFile(files[0]) && files[0].size > 0) arm('drop', { file: files[0] })
      else setError(t('batchImport.invalid'))
      return
    }
    setPending(null); clearPreview(); setFile(null); setSubtitle(null); setRemote(undefined)
    const baseBatchOptions = autoEditFlag ? { ...options, workflow_mode: workflowMode, motion_skin: motionSkin } : options
    const batchOptions = featureSnapshot().studio_automotion_beta_v1 === false
      ? { ...baseBatchOptions, auto_motion_mode: 'off' as const }
      : baseBatchOptions
    batchSession.add(files, { options: batchOptions, platforms })
    setBatchActive(true)
  }
  const onDrop = (event: DragEvent<HTMLDivElement>) => {
    event.preventDefault()
    setDragging(false)
    const dropped = [...event.dataTransfer.files]
    if (dropped.length) { pickVideos(dropped); return }
    const text = event.dataTransfer.getData('text/uri-list') || event.dataTransfer.getData('text/plain')
    const extracted = parseImportUrl(text)
    if (extracted) arm('paste', { url: extracted })
  }
  const names = platforms.map(platformLabel).join(uiLocale().toLowerCase().startsWith('zh') ? '、' : ', ')
  const youtubeLongOnlyTooShort = longGate.durationSec != null && longGate.durationSec < YOUTUBE_LONG_MIN_SEC && platforms.length > 0 && platforms.every(platform => platform === 'youtube_long')
  const replayHandlers = {
    disabled: busy,
    onOpen: () => { setPending(null); previewTicket.current++; setPreviewLoading(false) },
    onRemote: (replay: RemoteReplay) => {
      if (starting.current) return
      setPending(null); clearPreview(); setFile(null); setUrl(''); setSubtitle(null); setSource('replay')
      replayFile.current = null; setRemote(replay); setError('')
      sourceWindowOverride.current = undefined; firstWindowDecided.current = false
    },
    onFile: (picked: File, origin: ReplayFileSource, replay?: ChannelReplay) => {
      if (starting.current) return
      setPending(null); clearPreview(); setSource('replay'); setFile(picked); setUrl(''); setSubtitle(null)
      setRemote(undefined); replayFile.current = { file: picked, source: origin, replay }
      setError(''); setLongGate({ open: false, durationSec: null, trigger: 'button' })
      sourceWindowOverride.current = undefined; firstWindowDecided.current = false
    },
  }
  const replayPicker = <LiveReplayPicker {...replayHandlers} />
  const replayOriginName = (origin?: 'obs' | ReplayFileSource) => origin === 'obs' ? 'OBS Studio'
    : origin === 'twitch' ? 'Twitch'
    : origin === 'youtube' ? 'YouTube'
    : origin === 'kick' ? 'Kick'
    : origin === 'discord' ? 'Discord'
    : t('replays.other')
  const selectedReplayTitle = activeRemote ? activeRemote.title
    : (file && replayFile.current?.file === file ? (replayFile.current.replay?.title || file.name) : '')
  const [batchActive, setBatchActive] = useState(() => batchSession.items.length > 0)
  const [remoteQueue, setRemoteQueue] = useState<DurableImportQueue | null>(null)
  const [remoteQueueRevision, setRemoteQueueRevision] = useState(0)
  const [styleOpen, setStyleOpen] = useState(false)
  const [dualStyleTab, setDualStyleTab] = useState<'landscape' | 'portrait'>('landscape')
  const [styleHoverOpen, setStyleHoverOpen] = useState(false)
  const [styleHoverPinned, setStyleHoverPinned] = useState(false)
  const lastStyleRequest = useRef(openStyleRequest)
  const explicitNonPortrait = options.aspect === 'landscape' || options.aspect === 'original'
  const explicitPortrait = options.aspect === 'portrait'
  const portraitChosen = !explicitNonPortrait && (explicitPortrait || platforms.some(platform => !LANDSCAPE_PLATFORM_SET.has(platform) && platform !== 'original'))
  const landscapeChosen = !explicitPortrait && (explicitNonPortrait || platforms.some(platform => LANDSCAPE_PLATFORM_SET.has(platform) || platform === 'original'))
  const styleAspectMode: 'landscape' | 'portrait' | 'dual' = landscapeChosen && portraitChosen ? 'dual' : (landscapeChosen ? 'landscape' : 'portrait')
  const onAspectModeChangeRef = useRef(onAspectModeChange)
  onAspectModeChangeRef.current = onAspectModeChange
  useEffect(() => {
    onAspectModeChangeRef.current?.(styleAspectMode)
  }, [styleAspectMode])
  useEffect(() => {
    if (openStyleRequest <= lastStyleRequest.current) return
    if (onOpenStyles) {
      lastStyleRequest.current = openStyleRequest
      onOpenStyles()
      return
    }
    if (!oneClickLauncher || batchActive) return
    lastStyleRequest.current = openStyleRequest
    setStyleOpen(true)
  }, [openStyleRequest, onOpenStyles, oneClickLauncher, batchActive])
  useEffect(() => {
    if (!readiness?.persistent_batch_import) return
    let active = true
    let retryTimer: ReturnType<typeof setTimeout> | null = null
    let generation = 0
    const load = async (attempt = 0) => {
      const currentGeneration = generation
      if (typeof studioApi.importQueue !== 'function') return
      try {
        const next = await studioApi.importQueue()
        if (active && currentGeneration === generation && typeof window !== 'undefined' && Array.isArray(next?.batches)) {
          setRemoteQueue(next)
          return
        }
      } catch { /* backend may still be starting after a preview restart */ }
      if (active && currentGeneration === generation && attempt < 4 && typeof window !== 'undefined') {
        retryTimer = setTimeout(() => {
          retryTimer = null
          void load(attempt + 1)
        }, 500 * (attempt + 1))
      }
    }
    const refresh = () => {
      generation += 1
      if (retryTimer) clearTimeout(retryTimer)
      retryTimer = null
      void load()
    }
    refresh()
    const onFocus = () => refresh()
    window.addEventListener('focus', onFocus)
    return () => {
      active = false
      if (retryTimer) clearTimeout(retryTimer)
      window.removeEventListener('focus', onFocus)
    }
  }, [remoteQueueRevision, readiness?.persistent_batch_import])
  const remoteBatches = Array.isArray(remoteQueue?.batches) ? remoteQueue.batches : []
  const remoteQueueCount = remoteBatches.reduce((count, batch) => count + (Array.isArray(batch.items) ? batch.items.length : 0), 0)
  const remoteActiveCount = remoteBatches.reduce((count, batch) =>
    count + (Array.isArray(batch.items) ? batch.items.filter(item => !['completed', 'partial', 'cancelled'].includes(item.status)).length : 0), 0)
  const persistentQueueBanner = remoteQueueCount > 0 ? <div className="studio-import-resume batch-persistent-summary" role="status">
    <b>{t('batchImport.persistentTitle')}</b>
    <span>{t('batchImport.persistentSummary', { active: remoteActiveCount, total: remoteQueueCount })}</span>
    <button type="button" className="studio-link" onClick={() => setBatchActive(true)}>{t('batchImport.viewQueue')}</button>
  </div> : null
  const closeBatchQueue = () => {
    setBatchActive(false)
    setRemoteQueueRevision(value => value + 1)
  }
  const [welcomeDroppedFile, setWelcomeDroppedFile] = useState<File | null>(null)
  const previewStyleLabel = selectedStyleMeta?.name || styleDisplayName(options.html_template)

  if (batchActive && (!blocked || remoteQueueCount > 0)) {
    return <BatchVideoImport onImported={onImported} onClose={closeBatchQueue} />
  }
  if (blocked) return <><section
    className="ac-welcome"
    aria-labelledby="welcome-title"
    onDragOver={e => {
      if (onLocalPreviewFile && Array.from(e.dataTransfer?.items || []).some(i => i.kind === 'file')) {
        e.preventDefault()
      }
    }}
    onDrop={e => {
      if (!onLocalPreviewFile) return
      const dropped = Array.from(e.dataTransfer?.files || []).find(f => /\.(mp4|mov|mkv|webm|m4v)$/i.test(f.name))
      if (!dropped) return
      e.preventDefault()
      setWelcomeDroppedFile(dropped)
    }}
  >
    <div className="ac-welcome-copy">
      <h1 id="welcome-title">{t('把长视频剪成精彩片段')}</h1>
      <p>{t('导入一段视频或粘贴链接，让 AI 帮你找到值得分享的片段。')}</p>
      <Btn variant="cta" onClick={onBlocked}>{t('剪自己的视频')}</Btn>
      {welcomeDroppedFile && onLocalPreviewFile ? (
        <div className="v4-local-preview-card" data-testid="import-blocked-preview-card">
          <div className="v4-local-preview-card__head">
            <span className="v4-local-preview-card__title">
              <span className="v4-local-preview-card__dot" aria-hidden="true" />
              {t('local_preview.blocked_card_prompt')}
            </span>
            <span className="v4-local-preview-card__file" title={welcomeDroppedFile.name}>
              {welcomeDroppedFile.name}
            </span>
          </div>
          <div className="v4-local-preview-card__actions">
            <button
              type="button"
              className="v4-local-preview-cta"
              disabled={localPreviewBusy}
              onClick={() => onLocalPreviewFile(welcomeDroppedFile)}
            >
              {t('local_preview.blocked_card_cta', { style: previewStyleLabel })}
            </button>
            <button type="button" className="v4-local-preview-secondary" onClick={onBlocked}>
              {t('local_preview.setup_key_secondary')}
            </button>
          </div>
        </div>
      ) : null}
    </div>
    <figure className="ac-welcome-sample" aria-labelledby="welcome-sample-title">
      <figcaption>
        <span>{t('示例项目')}</span>
        <strong id="welcome-sample-title">{t('Sam Altman 访谈')}</strong>
        <button type="button" className="ac-welcome-play" disabled={exampleBusy} aria-busy={exampleBusy} onClick={onExample}>
          {exampleBusy ? t('加载中…') : t('先看示例')}
        </button>
      </figcaption>
    </figure>
  </section>{persistentQueueBanner}</>
  if (analysisBlocked) {
    return <><section className="ac-creative-import">
      <div className="studio-import-box">
        {replayPicker}
        <ImportSetupCard onExample={onExample} exampleBusy={exampleBusy} keptMaterial={Boolean(url.trim() || file || activeRemote)} />
        {file && onLocalPreviewFile ? (
          <div className="v4-local-preview-card" data-testid="import-blocked-preview-card">
            <div className="v4-local-preview-card__head">
              <span className="v4-local-preview-card__title">
                <span className="v4-local-preview-card__dot" aria-hidden="true" />
                {t('local_preview.blocked_card_prompt')}
              </span>
              <span className="v4-local-preview-card__file" title={file.name}>{file.name}</span>
            </div>
            <div className="v4-local-preview-card__actions">
              <button
                type="button"
                className="v4-local-preview-cta"
                disabled={localPreviewBusy}
                onClick={() => onLocalPreviewFile(file)}
              >
                {t('local_preview.blocked_card_cta', { style: previewStyleLabel })}
              </button>
              <button type="button" className="v4-local-preview-secondary" onClick={() => navigate('/settings?section=analysis')}>
                {t('local_preview.setup_key_secondary')}
              </button>
            </div>
          </div>
        ) : null}
      </div>
    </section>{persistentQueueBanner}</>
  }
  const styleSourceKey = effectiveSource === 'file'
    ? (file ? `file:${file.name}:${file.size}:${file.lastModified}` : null)
    : (url.trim() ? `url:${url.trim()}` : null)
  const platformPillText = platforms.length <= 1
    ? platformLabel(platforms[0] || 'douyin')
    : `${platformLabel(platforms[0])} +${platforms.length - 1}`
  const matchedPortraitMeta = templatesOn && selectedStyleMeta && (!options.html_template || selectedStyleMeta.id === options.html_template)
    ? selectedStyleMeta
    : null
  const matchedLandscapeMeta = templatesOn && selectedLandscapeStyleMeta && (!options.landscape_template || selectedLandscapeStyleMeta.id === options.landscape_template)
    ? selectedLandscapeStyleMeta
    : null
  const matchedStyleMeta = styleAspectMode === 'landscape'
    ? matchedLandscapeMeta
    : styleAspectMode === 'portrait'
      ? matchedPortraitMeta
      : null
  const resolvedPortraitName = matchedPortraitMeta
    ? matchedPortraitMeta.name
    : (templatesOn ? styleDisplayName(options.html_template) : portraitStyleDisplayName(options.portrait_style))
  const resolvedLandscapeName = matchedLandscapeMeta
    ? matchedLandscapeMeta.name
    : styleDisplayName(options.landscape_template || 'classic')
  const resolvedStyleName = styleAspectMode === 'dual'
    ? t('styles_lib.dual_aspect_summary')
    : styleAspectMode === 'landscape'
      ? resolvedLandscapeName
      : resolvedPortraitName
  const styleKickerText = styleAspectMode === 'dual'
    ? t('styles_lib.dual_aspect_kicker')
    : styleAspectMode === 'landscape'
      ? t('styles_lib.aspect_landscape_kicker')
      : t('styles_lib.aspect_portrait_kicker')
  const stylePillText = styleAspectMode === 'dual'
    ? t('styles_lib.dual_aspect_summary')
    : t('风格：{{name}}', { name: resolvedStyleName })
  const styleLibraryTarget = `/styles?aspect=${styleAspectMode === 'dual' ? 'featured' : styleAspectMode}`
  const resolvedOutputLanguage = resolveLauncherOutputLanguage(options.language, platforms)
  const outputLanguageLabel = resolvedOutputLanguage.mode === 'explicit'
    ? (outputLanguages.find(l => l.code === resolvedOutputLanguage.code)?.native_name || resolvedOutputLanguage.code)
    : resolvedOutputLanguage.mode === 'platform_zh'
      ? t('studio.launcher.output_language_platform_zh')
      : resolvedOutputLanguage.mode === 'mixed'
        ? t('studio.launcher.output_language_mixed')
        : t('studio.launcher.output_language_source')
  const customOptionsCount = [
    Boolean(options.instruction.trim()),
    Boolean(subtitle),
    Boolean(browser),
    options.goal !== 'auto',
    options.language !== 'source',
    options.duration != null,
    options.aspect != null,
  ].filter(Boolean).length
  const rangeManaged = Boolean((rangeDurationSec != null && rangeDurationSec > 0) || activeRange !== null)
  const hidePrimaryCta = source === 'link'
    && Boolean(urlPreview)
    && (needsPreviewTranscriptionInstall || (!rangeManaged && shouldSuggestFirstWindow(hasSuccessHistory(), urlPreview?.duration ?? null)))

  if (!oneClickLauncher) {
    return <section className="ac-creative-import">
      <h1 className="ac-title">{t("放入视频，直接生成可发布成片。")}</h1>
      <p className="studio-muted">{t("选择发布平台，AI 会自动挑选内容、完成剪辑与渲染。生成后可直接下载或继续编辑。")}</p>
      <div className="studio-import-box">
        {autoEditFlag && <div className="studio-row" style={{ marginBottom: 8, gap: 10, alignItems: 'center', flexWrap: 'wrap' }}>
          <Segmented ariaLabel={t('studio.autoEdit.title')} value={workflowMode} onChange={v => { if (!busy) setWorkflowMode(v as 'clip' | 'auto_edit') }}
            options={[
              { value: 'clip', label: t('studio.mode.clip') },
              { value: 'auto_edit', label: t('studio.autoEdit.title') },
            ]} />
          {workflowMode === 'auto_edit' && <Select
            size="small"
            disabled={busy}
            aria-label={t('studio.autoEdit.skinLabel')}
            value={motionSkin}
            onChange={v => setMotionSkin(v)}
            style={{ minWidth: 168 }}
            options={[
              { value: 'kinetic_frameless', label: t('studio.autoEdit.skin.kinetic_frameless') },
              { value: 'warm_paper_collage', label: t('studio.autoEdit.skin.warm_paper_collage') },
              { value: 'swiss_editorial', label: t('studio.autoEdit.skin.swiss_editorial') },
            ]}
          />}
        </div>}
        {dropZone ? <>
          {activeRemote ? <div className="replay-selected-card">
            <div className="replay-selected-info">
              <strong>{activeRemote.title}</strong>
              <span>{activeRemote.kind === 'obs' ? 'OBS Studio' : 'Twitch'}</span>
            </div>
            <Btn size="sm" disabled={busy} onClick={() => setRemote(undefined)}>{t('移除')}</Btn>
          </div> : <div className={`ac-dropzone${dragging ? ' is-hot' : ''}`} onDragEnter={event => { event.preventDefault(); setDragging(true) }} onDragOver={event => { event.preventDefault(); setDragging(true) }} onDragLeave={() => setDragging(false)} onDrop={onDrop}>
            <p className="ac-dropzone-title">{t('把链接或视频放在这里')}</p>
            <p className="ac-dropzone-hint">{t('batchImport.dropHint')}</p>
            <label className="studio-field ac-dropzone-field"><span className="studio-sr">{t("视频链接")}</span><textarea placeholder={t("粘贴 B 站或 YouTube 视频链接")} value={url} onChange={event => { setPending(null); clearPreview(); setUrl(event.target.value); if (event.target.value) { setFile(null); setSource('link') } }} onBlur={event => { const value = event.target.value.trim(); if (importUrlKind(value)) void runInspect(value, 'blur') }} disabled={busy}/></label>
            {file && <p className="ac-dropzone-file"><span>{file.name}</span><button type="button" className="studio-link" disabled={busy} onClick={() => setFile(null)}>{t('移除')}</button></p>}
            <label className="studio-link ac-dropzone-file-label">{t('batchImport.choose')}<input type="file" multiple aria-label={t("视频文件")} accept="video/mp4,video/webm,video/quicktime,.mkv,.avi,.m4v,.flv,.ts,.mts,.m2ts,.mpg,.mpeg,.wmv" disabled={busy} onChange={event => { const picked = [...(event.target.files || [])]; event.target.value = ''; pickVideos(picked) }}/></label>
          </div>}
          <div style={{ marginTop: 10 }}>{replayPicker}</div>
        </> : <>
          <div className="studio-row"><Segmented ariaLabel={t("导入来源")} value={source} onChange={v => {
            if (busy || v === source) return
            clearPreview(); setPending(null)
            if (v !== 'replay') { setRemote(undefined); if (replayFile.current?.file === file) { replayFile.current = null; setFile(null) } }
            if (v === 'replay') { previewTicket.current++; setPreviewLoading(false) }
            setSource(v)
          }} options={[{value:'link',label:t("链接导入")},{value:'file',label:t("文件导入")},{value:'replay',label:<ReplayTabLabel active={source === 'replay'} />}]}/></div>
          {source === 'link' ? <label className="studio-field"><span className="studio-sr">{t("视频链接")}</span><textarea placeholder={t("粘贴 B 站或 YouTube 视频链接")} value={url} onChange={e=>{ setPending(null); clearPreview(); setUrl(e.target.value) }} onBlur={e => { const value = e.target.value.trim(); if (importUrlKind(value)) void runInspect(value, 'blur') }} onPaste={event => { const text = event.clipboardData.getData('text'); const extracted = parseImportUrl(text); if (extracted && importUrlKind(extracted)) { if (shouldAutoStart(pasteFlag, 'paste')) { event.preventDefault(); arm('paste', { url: extracted }) } else { void runInspect(extracted, 'paste') } } }} disabled={busy}/></label>
            : source === 'file' ? (
              <div className="studio-file">
                <input type="file" multiple hidden ref={videoInput} aria-label={t('视频文件')}
                  accept="video/mp4,video/webm,video/quicktime,.mkv,.avi,.m4v,.flv,.ts,.mts,.m2ts,.mpg,.mpeg,.wmv" disabled={busy}
                  onChange={event => {
                    const picked = [...(event.currentTarget.files || [])]
                    event.currentTarget.value = ''
                    pickVideos(picked)
                  }} />
                {file && <span className="studio-file-name" title={file.name} role="status">{file.name}</span>}
                <Btn size="sm" disabled={busy} aria-describedby="studio-video-formats" onClick={() => videoInput.current?.click()}>
                  {file ? t('换一个视频') : t('选择一段视频')}
                </Btn>
                <small id="studio-video-formats">MP4 / MOV / MKV / WEBM / AVI</small>
              </div>
            ) : selectedReplayTitle ? (
              <div className="replay-selected-card">
                <div className="replay-selected-info">
                  <strong title={selectedReplayTitle}>{selectedReplayTitle}</strong>
                  <span>{replayOriginName(replayOrigin)}</span>
                </div>
                <Btn size="sm" disabled={busy} onClick={() => { setRemote(undefined); replayFile.current = null; setFile(null); setError('') }}>{t('换一场')}</Btn>
              </div>
            ) : (
              <LiveReplayPicker inline {...replayHandlers} />
            )}
        </>}
        {(source !== 'replay' || !!selectedReplayTitle) && <div className="studio-source-subtitles">
          <input type="file" accept=".srt" hidden ref={subtitleInput} aria-label={t('已有字幕')} disabled={busy}
            onChange={event => { attachSubtitle(event.target.files?.[0]); event.target.value = '' }} />
          {needsSourceTranscript && recovery.phase === 'idle' && <span>{t('选择字幕来源')}</span>}
          {subtitleLabel && <span role="status">{t('将使用 {{name}}', { name: subtitleLabel })}</span>}
          <Btn size="sm" disabled={busy} onClick={() => subtitleInput.current?.click()}>{t(subtitle ? '更换字幕' : '上传 SRT 字幕')}</Btn>
          {needsSourceTranscript && recovery.phase === 'idle' && <>
            {transcriber?.repair === 'install_whisper' && <Btn size="sm" disabled={busy}
              onClick={() => { resumeSubmit.current = false; recover.open(transcriber.code, transcriber.model) }}>{t('本机转写')}</Btn>}
            <Btn size="sm" disabled={busy} onClick={() => openSettings(CLOUD_TRANSCRIPTION_DESTINATION)}>{t('改用云端转写')}</Btn>
          </>}
          {subtitle && <Btn size="sm" variant="text" disabled={busy} onClick={() => setSubtitle(null)}>{t('移除')}</Btn>}
        </div>}
        {templatesOn && visualOn && <StyleProbeLine sourceKey={styleSourceKey} />}
        {collapseClassicPlatforms ? <div className="ac-platform-line"><p>{t('为 {{names}} 制作', { names })}</p><button type="button" className="studio-link" disabled={busy} onClick={() => setPlatformOpen(open => !open)}>{t('改')}</button></div> : null}
        {(!collapseClassicPlatforms || platformOpen) && <PlatformPicker value={platforms} onChange={changePlatforms} disabled={busy}/>}
        {templatesOn && (styleAspectMode === 'landscape'
          ? <TemplatePicker visual={visualOn} aspect="landscape" disabled={busy} value={options.landscape_template || 'classic'} sourceKey={styleSourceKey} url={url} file={file} sourceKind={effectiveSource === 'file' ? (file ? 'file' : 'none') : (url.trim() ? 'link' : 'none')} onChange={changeLandscapeTemplate}/>
          : <TemplatePicker visual={visualOn} aspect="portrait" disabled={busy} value={options.html_template} sourceKey={styleSourceKey} url={url} file={file} sourceKind={effectiveSource === 'file' ? (file ? 'file' : 'none') : (url.trim() ? 'link' : 'none')} onChange={changeTemplate}/>)}
        {!templatesOn && portraitChosen && <div className="studio-field"><span>{t('竖版版式')}</span><Select aria-label={t('竖版版式')} disabled={busy} value={options.portrait_style || 'auto'} options={[{value:'auto',label:t('按平台默认')},{value:'interview',label:t('访谈式（人物窗口）')},{value:'podcast',label:t('播客式（满屏）')}]} onChange={portrait_style=>setOptions({...options,portrait_style})}/><small>{t('仅调整竖版布局，字幕与发布文案语言仍按平台。')}</small></div>}
        {templatesOn && chosenTemplate(options.html_template) === 'classic' && portraitChosen && <div className="studio-field"><span>{t('竖版版式')}</span><Select aria-label={t('竖版版式')} disabled={busy} value={options.portrait_style || 'auto'} options={[{value:'auto',label:t('按平台默认')},{value:'interview',label:t('访谈式（人物窗口）')},{value:'podcast',label:t('播客式（满屏）')}]} onChange={portrait_style=>setOptions({...options,portrait_style})}/><small>{t('仅调整竖版布局，字幕与发布文案语言仍按平台。')}</small></div>}
        <OutputCaptionsSwitch label={t('成片显示字幕')} hint={t('关闭后成片不带字幕。标题只在封面上，不会烧进视频。')} />
        <OutputBrandingSwitch label={t('自动添加品牌片尾')} hint={t('默认开启，为自动成片及修改后的导出添加 1.8 秒 AutoClip 动画。关闭后不影响已生成的视频。')} />
        <details className="studio-details"><summary>{t("有特别要求？（选填）")}</summary><label className="studio-field"><span className="studio-sr">{t("制作要求")}</span><input aria-label={t("制作要求")} placeholder={t("例如：保留完整观点或挑战过程")} maxLength={1000} value={options.instruction} disabled={busy} onChange={e=>setOptions({...options,instruction:e.target.value})}/></label></details>
        {needsSourceTranscript && recovery.phase === 'idle' && (
          <CalmAsrChoiceCard
            busy={busy}
            cloudCandidate={readiness?.cloud_asr_candidate}
            visionAvailable={Boolean(readiness?.vision_available)}
            hasWhisperInstall={transcriber?.repair === 'install_whisper'}
            hasSubtitle={Boolean(subtitle)}
            onEnableCloud={async (candidate) => {
              const current = await apiClient.get<unknown, Record<string, unknown>>('/settings/ai-models')
              await apiClient.put('/settings/ai-models', {
                ...current,
                transcription: {
                  provider: 'cloud',
                  connection_id: candidate.connection_id,
                  model: candidate.model,
                  model_source: 'preset',
                },
              })
              window.dispatchEvent(new Event(SETTINGS_SAVED_EVENT))
              const nextReadiness = await studioApi.readiness().catch(() => null)
              if (nextReadiness) setReadiness(nextReadiness)
            }}
            onInstallLocal={() => {
              resumeSubmit.current = false
              recover.open(transcriber?.code || 'whisper_not_installed', transcriber?.model)
              void recover.install()
            }}
            onAttachSrt={() => subtitleInput.current?.click()}
            onOpenCloudSettings={(dest) => openSettings(dest)}
            onSkipTranscription={() => {
              setOptions(prev => ({ ...prev, skip_transcription: true }))
              setError('')
            }}
          />
        )}
        {issues.filter(item => !(needsSourceTranscript && item.key === 'transcription')).length > 0 && <div className="studio-readiness" role="status">
          {issues.filter(item => !(needsSourceTranscript && item.key === 'transcription')).map(item => <div className="studio-readiness-row" key={item.key}>
            <StatusDot tone={item.code === 'whisper_installing' || item.code === 'whisper_model_downloading' ? 'accent' : 'muted'} label={issueCopy(item)} />
            {item.repair !== 'none' && <Btn size="sm" disabled={busy || repairing} loading={repairing && item.repair === 'install_whisper'} onClick={() => void repair(item)}>{repairLabel(item)}</Btn>}
          </div>)}
        </div>}
        {effectiveSource === 'file' && !!file && !subtitle && typeof longGate.durationSec === 'number' && longGate.durationSec > FIRST_WINDOW_END_SEC && !String(transcriber?.code || '').startsWith('cloud') && !shouldSuggestFirstWindow(hasSuccessHistory(), longGate.durationSec) && (
          <div className="studio-url-preview" role="status" data-testid="file-long-local-asr-tip">
            <p className="studio-url-preview-warn" role="note">{t('视频超过 30 分钟且需要本地转写，低配电脑耗时较长；可先处理前 30 分钟，或在设置中改用 base 模型 / 云端转写。')}</p>
            <div className="studio-actions studio-url-preview-actions">
              <Btn size="sm" variant="default" disabled={busy || !settled} data-testid="file-long-local-window-partial" onClick={() => {
                firstWindowDecided.current = true
                sourceWindowOverride.current = { start: 0, end: FIRST_WINDOW_END_SEC }
                setOptions(prev => ({ ...prev, source_window: { start: 0, end: FIRST_WINDOW_END_SEC } }))
                setPending(null)
                void submit('button', undefined, true)
              }}>{t('只处理前 30 分钟')}</Btn>
            </div>
          </div>
        )}
        {(rangeDurationSec != null && rangeDurationSec > 0 || activeRange !== null) && (
        <SmartRangePicker
          durationSec={rangeDurationSec}
          chapters={rangeChapters}
          thumbnailUrl={effectiveSource === 'link' ? urlPreview?.thumbnail : null}
          localFile={effectiveSource === 'file' ? file : null}
          value={activeRange}
          fromUrlTimestamp={rangeFromTimestamp}
          open={rangeOpen}
          disabled={busy}
          onOpenChange={setRangeOpen}
          onChange={next => setSmartRange(next, false)}
        />
      )}

      {(source === 'link' && (previewLoading || urlPreview)) && <UrlPreview
          preview={urlPreview}
          loading={previewLoading}
          busy={busy}
          settled={settled}
          needsTranscriptionInstall={needsPreviewTranscriptionInstall}
          installing={repairing}
          rangeManaged={rangeManaged}
          suggestFirstWindow={shouldSuggestFirstWindow(hasSuccessHistory(), urlPreview?.duration ?? null)}
          onInstallTranscription={() => {
            const check = readiness?.checks?.transcription
            resumeSubmit.current = false
            setError('')
            recover.open(check?.code || 'whisper_not_installed', check?.model)
            void recover.install()
          }}
          onConfirmFirstWindow={() => {
            firstWindowDecided.current = true
            sourceWindowOverride.current = { start: 0, end: FIRST_WINDOW_END_SEC }
            setOptions(prev => ({ ...prev, source_window: { start: 0, end: FIRST_WINDOW_END_SEC } }))
            setPending(null)
            void submit('button', undefined, true)
          }}
          onConfirmFull={() => {
            firstWindowDecided.current = true
            sourceWindowOverride.current = null
            setOptions(prev => ({ ...prev, source_window: null }))
            setPending(null)
            void submit('button', undefined, true)
          }}
          onDismiss={() => { clearPreview(); setUrl(''); setPending(null); firstWindowDecided.current = false }}
        />}
        {platforms.includes('youtube_long') && <p className="studio-muted" role="note">{longFormNotice(longGate.durationSec, platforms)}</p>}
        {assist && <details className="studio-details" open><summary>{t("下载遇到登录限制时")}</summary><BrowserCookieControl assist browser={browser} busy={busy} onChange={setBrowser} selectRef={browserRef} onUploadLocal={() => { setCookieAssistLocal(false); setError(''); setSource('file') }} /></details>}
        {pending && <div className="ac-undo" role="status"><span>{t('即将开始制作。')}</span><button type="button" className="ac-undo-action" onClick={undo}>{t('撤销')}</button></div>}
        <div className="studio-row studio-import-bottom"><div><span className="studio-muted">{t('会按所选平台自动制作，数量由素材内容决定。')}</span>{!hidePreferences && <button className="studio-link studio-preferences-link" disabled={busy} onClick={()=>setPreferences(true)}>{t("高级偏好")}</button>}</div>{!hidePrimaryCta && <Btn variant="cta" disabled={!settled} loading={busy} onClick={() => submit('button')}>{!settled ? t('正在确认导入条件…') : busy && activeRemote ? t('channels.directWorking') : busy ? t("正在生成") : replayOrigin ? t("replays.generate") : t("生成成片")}</Btn>}</div>
        <TranscriptionGatePrompt state={recovery} busy={busy} onInstall={() => recover.install()} onRetry={() => recover.retry()} onContinue={() => continueAfterRecovery(null)} navigate={openSettings} onAttach={() => subtitleInput.current?.click()}/>
        {error&&<p className="studio-error" role="alert">{error}</p>}
      </div>
      {persistentQueueBanner}
      <Dialog open={preferences} onClose={()=>setPreferences(false)} title={t("制作偏好")} description={t("默认由 AI 匹配。你指定的选项优先，生成后也可以修改。")} footer={<div className="studio-actions"><Btn onClick={()=>{setOptions({...defaultImportOptions,instruction:options.instruction});clearSubtitle();setBrowser('')}}>{t("恢复自动")}</Btn><Btn variant="cta" onClick={()=>setPreferences(false)}>{t("完成")}</Btn></div>}>
        <ImportPreferences value={options} onChange={setOptions} bilingualSrtDetected={bilingualSrt}/>
        {source==='link'&&<details className="studio-details"><summary>{t("下载遇到登录限制时")}</summary><BrowserCookieControl browser={browser} busy={busy} onChange={setBrowser} assist={false} /></details>}
      </Dialog>
      <Dialog open={longGate.open} onClose={() => setLongGate(prev => ({ ...prev, open: false }))} title={t('YouTube 横屏')} description={youtubeLongOnlyTooShort ? <>{longFormNotice(longGate.durationSec, platforms)} {t('请再选一个其他平台。')}</> : longFormNotice(longGate.durationSec, platforms)} footer={youtubeLongOnlyTooShort ? <div className="studio-actions"><Btn onClick={() => setLongGate(prev => ({ ...prev, open: false }))}>{t('知道了')}</Btn></div> : <div className="studio-actions"><Btn onClick={() => setLongGate(prev => ({ ...prev, open: false }))}>{t('取消')}</Btn><Btn variant="cta" onClick={() => { const trigger = longGate.trigger || 'button'; setLongGate(prev => ({ ...prev, open: false })); void submit(trigger, undefined, true) }}>{t('确认并开始')}</Btn></div>} />
      <Dialog open={firstWindowGate.open} onClose={() => setFirstWindowGate(prev => ({ ...prev, open: false }))} title={t('首次素材建议')} description={t('第一次建议先试 30 分钟以内，确认模型配置没问题')} footer={<div className="studio-actions" data-testid="t2-first-window-dialog"><Btn onClick={() => setFirstWindowGate(prev => ({ ...prev, open: false }))}>{t('取消')}</Btn><Btn onClick={() => { firstWindowDecided.current = true; sourceWindowOverride.current = null; setOptions(prev => ({ ...prev, source_window: null })); setFirstWindowGate(prev => ({ ...prev, open: false })); void submit(firstWindowGate.trigger || 'button', undefined, true) }}>{t('处理全片')}</Btn><Btn variant="cta" onClick={() => { firstWindowDecided.current = true; sourceWindowOverride.current = { start: 0, end: FIRST_WINDOW_END_SEC }; setOptions(prev => ({ ...prev, source_window: { start: 0, end: FIRST_WINDOW_END_SEC } })); setFirstWindowGate(prev => ({ ...prev, open: false })); void submit(firstWindowGate.trigger || 'button', undefined, true) }}>{t('只处理前 30 分钟')}</Btn></div>} />
    </section>
  }

  return <section className="ac-creative-import">
    <h1 className="ac-title">{t("放入视频，直接生成可发布成片。")}</h1>
    <p className="studio-muted ac-launcher-subtitle">{t("选择发布平台，AI 会自动挑选内容、完成剪辑与渲染。生成后可直接下载或继续编辑。")}</p>
    <div
      className={`studio-import-box ac-launcher ac-dropzone${dragging ? ' is-dragging is-hot' : ''}`}
      data-testid="one-click-launcher"
      onDragEnter={event => { event.preventDefault(); setDragging(true) }}
      onDragOver={event => { event.preventDefault(); setDragging(true) }}
      onDragLeave={event => {
        if (!event.currentTarget.contains(event.relatedTarget as Node | null)) setDragging(false)
      }}
      onDrop={onDrop}
    >
      <input
        type="file"
        multiple
        hidden
        ref={videoInput}
        aria-label={t('视频文件')}
        accept="video/mp4,video/webm,video/quicktime,.mkv,.avi,.m4v,.flv,.ts,.mts,.m2ts,.mpg,.mpeg,.wmv"
        disabled={busy}
        onChange={event => {
          const picked = [...(event.currentTarget.files || [])]
          event.currentTarget.value = ''
          pickVideos(picked)
        }}
      />
      <input
        type="file"
        accept=".srt"
        hidden
        ref={subtitleInput}
        aria-label={t('已有字幕')}
        disabled={busy}
        onChange={event => { attachSubtitle(event.target.files?.[0]); event.target.value = '' }}
      />

      {dragging && (
        <div className="ac-launcher-drop-overlay" aria-hidden="true">
          <span>{t('松开鼠标以导入视频')}</span>
        </div>
      )}

      {autoEditFlag && <div className="studio-row ac-launcher-mode-bar">
        <Segmented ariaLabel={t('studio.autoEdit.title')} value={workflowMode} onChange={v => { if (!busy) setWorkflowMode(v as 'clip' | 'auto_edit') }}
          options={[
            { value: 'clip', label: t('studio.mode.clip') },
            { value: 'auto_edit', label: t('studio.autoEdit.title') },
          ]} />
        {workflowMode === 'auto_edit' && <Select
          size="small"
          disabled={busy}
          aria-label={t('studio.autoEdit.skinLabel')}
          value={motionSkin}
          onChange={v => setMotionSkin(v)}
          style={{ minWidth: 168 }}
          options={[
            { value: 'kinetic_frameless', label: t('studio.autoEdit.skin.kinetic_frameless') },
            { value: 'warm_paper_collage', label: t('studio.autoEdit.skin.warm_paper_collage') },
            { value: 'swiss_editorial', label: t('studio.autoEdit.skin.swiss_editorial') },
          ]}
        />}
      </div>}

      {source === 'replay' && !selectedReplayTitle ? (
        <div className="ac-launcher-replay-panel">
          <div className="ac-launcher-replay-head">
            <strong>{t('直播回放')}</strong>
            <Btn size="sm" variant="text" disabled={busy} onClick={() => { setSource('link'); setRemote(undefined) }}>{t('返回')}</Btn>
          </div>
          <LiveReplayPicker inline {...replayHandlers} />
        </div>
      ) : (
        <div className="ac-launcher-input-area">
          {source === 'replay' && selectedReplayTitle ? (
            <div className="ac-launcher-file-chip" role="status">
              <span className="ac-launcher-chip-icon" aria-hidden="true">◉</span>
              <strong className="ac-launcher-chip-name" title={selectedReplayTitle}>{selectedReplayTitle}</strong>
              <span className="ac-launcher-chip-meta">{replayOriginName(replayOrigin)}</span>
              <button
                type="button"
                className="ac-launcher-chip-action"
                disabled={busy}
                onClick={() => { setRemote(undefined); replayFile.current = null; setFile(null); setError('') }}
              >{t('换一场')}</button>
              <button
                type="button"
                className="ac-launcher-chip-remove"
                aria-label={t('移除')}
                disabled={busy}
                onClick={() => { setRemote(undefined); replayFile.current = null; setFile(null); setSource('link'); setError('') }}
              >×</button>
            </div>
          ) : (
            <>
              <div className="ac-launcher-textarea-wrap">
                <label className="ac-launcher-field">
                  <span className="studio-sr">{t("视频链接")}</span>
                  <textarea
                    rows={2}
                    placeholder={t("粘贴 B 站 / YouTube 链接，或拖拽本地视频到这里")}
                    value={url}
                    onChange={event => {
                      setPending(null)
                      clearPreview()
                      setUrl(event.target.value)
                      if (event.target.value) { setFile(null); setSource('link') }
                    }}
                    onBlur={event => {
                      const value = event.target.value.trim()
                      if (importUrlKind(value)) void runInspect(value, 'blur')
                    }}
                    onPaste={event => {
                      const text = event.clipboardData.getData('text')
                      const extracted = parseImportUrl(text)
                      if (extracted && importUrlKind(extracted)) {
                        if (shouldAutoStart(pasteFlag, 'paste')) {
                          event.preventDefault()
                          arm('paste', { url: extracted })
                        } else {
                          void runInspect(extracted, 'paste')
                        }
                      }
                    }}
                    onKeyDown={event => {
                      if (event.key === 'Enter' && (!event.shiftKey || event.metaKey || event.ctrlKey)) {
                        if ((url.trim() || file || activeRemote) && !busy && settled) {
                          event.preventDefault()
                          void submit('button')
                        }
                      }
                    }}
                    disabled={busy}
                  />
                </label>
                <div className="ac-launcher-quick-sources">
                  <button
                    type="button"
                    className="ac-launcher-source-btn"
                    data-testid="launcher-local-file-btn"
                    disabled={busy}
                    onClick={() => videoInput.current?.click()}
                  >{t('本地文件')}</button>
                  <button
                    type="button"
                    className="ac-launcher-source-btn"
                    data-testid="launcher-replay-btn"
                    disabled={busy}
                    onClick={() => {
                      if (busy) return
                      try { localStorage.setItem(REPLAY_TAB_SEEN_KEY, '1') } catch { /* ignore */ }
                      clearPreview(); setPending(null)
                      previewTicket.current++; setPreviewLoading(false)
                      setSource('replay')
                    }}
                  ><ReplayTabLabel active={false} /></button>
                </div>
              </div>

              {(file || subtitle) && (
                <div className="ac-launcher-chips">
                  {file && (
                    <div className="ac-launcher-file-chip" data-testid="launcher-file-chip" role="status">
                      <span className="ac-launcher-chip-icon" aria-hidden="true">▶</span>
                      <span className="ac-launcher-chip-name" title={file.name}>{file.name}</span>
                      {file.size > 0 && <span className="ac-launcher-chip-meta">{formatFileSize(file.size)}</span>}
                      <button
                        type="button"
                        className="ac-launcher-chip-action"
                        disabled={busy}
                        onClick={() => videoInput.current?.click()}
                      >{t('换一个视频')}</button>
                      <button
                        type="button"
                        className="ac-launcher-chip-remove"
                        aria-label={t('移除')}
                        disabled={busy}
                        onClick={() => { setFile(null); setSource('link') }}
                      >×</button>
                    </div>
                  )}
                  {subtitle && (
                    <div className="ac-launcher-file-chip ac-launcher-file-chip--srt" role="status">
                      <span className="ac-launcher-chip-name" title={subtitle.name}>{t('将使用 {{name}}', { name: subtitle.name })}</span>
                      <button
                        type="button"
                        className="ac-launcher-chip-remove"
                        aria-label={t('移除')}
                        disabled={busy}
                        onClick={() => setSubtitle(null)}
                      >×</button>
                    </div>
                  )}
                </div>
              )}
            </>
          )}
        </div>
      )}

      {(rangeDurationSec != null && rangeDurationSec > 0 || activeRange !== null) && (
        <SmartRangePicker
          durationSec={rangeDurationSec}
          chapters={rangeChapters}
          thumbnailUrl={effectiveSource === 'link' ? urlPreview?.thumbnail : null}
          localFile={effectiveSource === 'file' ? file : null}
          value={activeRange}
          fromUrlTimestamp={rangeFromTimestamp}
          open={rangeOpen}
          disabled={busy}
          onOpenChange={setRangeOpen}
          onChange={next => setSmartRange(next, false)}
        />
      )}

      {(source === 'link' && (previewLoading || urlPreview)) && <UrlPreview
        preview={urlPreview}
        loading={previewLoading}
        busy={busy}
        settled={settled}
        needsTranscriptionInstall={needsPreviewTranscriptionInstall}
        installing={repairing}
        rangeManaged={rangeManaged}
        suggestFirstWindow={shouldSuggestFirstWindow(hasSuccessHistory(), urlPreview?.duration ?? null)}
        onInstallTranscription={() => {
          const check = readiness?.checks?.transcription
          resumeSubmit.current = false
          setError('')
          recover.open(check?.code || 'whisper_not_installed', check?.model)
          void recover.install()
        }}
        onConfirmFirstWindow={() => {
          firstWindowDecided.current = true
          sourceWindowOverride.current = { start: 0, end: FIRST_WINDOW_END_SEC }
          setOptions(prev => ({ ...prev, source_window: { start: 0, end: FIRST_WINDOW_END_SEC } }))
          setPending(null)
          void submit('button', undefined, true)
        }}
        onConfirmFull={() => {
          firstWindowDecided.current = true
          sourceWindowOverride.current = null
          setOptions(prev => ({ ...prev, source_window: null }))
          setPending(null)
          void submit('button', undefined, true)
        }}
        onDismiss={() => { clearPreview(); setUrl(''); setPending(null); firstWindowDecided.current = false }}
      />}

      {needsSourceTranscript && recovery.phase === 'idle' && (
        <CalmAsrChoiceCard
          busy={busy}
          cloudCandidate={readiness?.cloud_asr_candidate}
          visionAvailable={Boolean(readiness?.vision_available)}
          hasWhisperInstall={transcriber?.repair === 'install_whisper'}
          hasSubtitle={Boolean(subtitle)}
          onEnableCloud={async (candidate) => {
            const current = await apiClient.get<unknown, Record<string, unknown>>('/settings/ai-models')
            await apiClient.put('/settings/ai-models', {
              ...current,
              transcription: {
                provider: 'cloud',
                connection_id: candidate.connection_id,
                model: candidate.model,
                model_source: 'preset',
              },
            })
            window.dispatchEvent(new Event(SETTINGS_SAVED_EVENT))
            const nextReadiness = await studioApi.readiness().catch(() => null)
            if (nextReadiness) setReadiness(nextReadiness)
          }}
          onInstallLocal={() => {
            resumeSubmit.current = false
            recover.open(transcriber?.code || 'whisper_not_installed', transcriber?.model)
            void recover.install()
          }}
          onAttachSrt={() => subtitleInput.current?.click()}
          onOpenCloudSettings={(dest) => openSettings(dest)}
          onSkipTranscription={() => {
            setOptions(prev => ({ ...prev, skip_transcription: true }))
            setError('')
          }}
        />
      )}

      {issues.filter(item => !(needsSourceTranscript && item.key === 'transcription')).length > 0 && <div className="studio-readiness" role="status">
        {issues.filter(item => !(needsSourceTranscript && item.key === 'transcription')).map(item => <div className="studio-readiness-row" key={item.key}>
          <StatusDot tone={item.code === 'whisper_installing' || item.code === 'whisper_model_downloading' ? 'accent' : 'muted'} label={issueCopy(item)} />
          {item.repair !== 'none' && <Btn size="sm" disabled={busy || repairing} loading={repairing && item.repair === 'install_whisper'} onClick={() => void repair(item)}>{repairLabel(item)}</Btn>}
        </div>)}
      </div>}

      {effectiveSource === 'file' && !!file && !subtitle && typeof longGate.durationSec === 'number' && longGate.durationSec > FIRST_WINDOW_END_SEC && !String(transcriber?.code || '').startsWith('cloud') && !shouldSuggestFirstWindow(hasSuccessHistory(), longGate.durationSec) && (
        <div className="studio-url-preview ac-launcher-preview" role="status" data-testid="file-long-local-asr-tip">
          <p className="studio-url-preview-warn" role="note">{t('视频超过 30 分钟且需要本地转写，低配电脑耗时较长；可先处理前 30 分钟，或在设置中改用 base 模型 / 云端转写。')}</p>
          <div className="studio-actions studio-url-preview-actions">
            <Btn size="sm" variant="default" disabled={busy || !settled} data-testid="file-long-local-window-partial" onClick={() => {
              firstWindowDecided.current = true
              sourceWindowOverride.current = { start: 0, end: FIRST_WINDOW_END_SEC }
              setOptions(prev => ({ ...prev, source_window: { start: 0, end: FIRST_WINDOW_END_SEC } }))
              setPending(null)
              void submit('button', undefined, true)
            }}>{t('只处理前 30 分钟')}</Btn>
          </div>
        </div>
      )}

      {platforms.includes('youtube_long') && <p className="studio-muted ac-launcher-note" role="note">{longFormNotice(longGate.durationSec, platforms)}</p>}
      {assist && <details className="studio-details" open><summary>{t("下载遇到登录限制时")}</summary><BrowserCookieControl assist browser={browser} busy={busy} onChange={setBrowser} selectRef={browserRef} onUploadLocal={() => { setCookieAssistLocal(false); setError(''); setSource('file') }} /></details>}
      {pending && <div className="ac-undo" role="status"><span>{t('即将开始制作。')}</span><button type="button" className="ac-undo-action" onClick={undo}>{t('撤销')}</button></div>}
      <TranscriptionGatePrompt state={recovery} busy={busy} onInstall={() => recover.install()} onRetry={() => recover.retry()} onContinue={() => continueAfterRecovery(null)} navigate={openSettings} onAttach={() => subtitleInput.current?.click()}/>
      {error && <p className="studio-error" role="alert">{error}</p>}

      <div className="ac-launcher-toolbar" data-testid="launcher-toolbar">
        <div className="ac-launcher-pills">
          <button
            type="button"
            className="ac-launcher-pill"
            data-testid="launcher-platform-pill"
            title={names}
            aria-haspopup="dialog"
            aria-expanded={platformOpen}
            disabled={busy}
            onClick={() => setPlatformOpen(true)}
          >
            <span>{platformPillText}</span>
            <span className="ac-launcher-caret" aria-hidden="true"><Icon.ChevronDown size={14} /></span>
          </button>

          <span
            className="ac-launcher-style-wrap"
            onMouseEnter={() => { if (matchedStyleMeta) setStyleHoverOpen(true) }}
            onMouseLeave={() => setStyleHoverOpen(false)}
            onFocus={() => { if (matchedStyleMeta) setStyleHoverOpen(true) }}
            onBlur={event => {
              if (!event.currentTarget.contains(event.relatedTarget as Node | null)) {
                setStyleHoverOpen(false)
                setStyleHoverPinned(false)
              }
            }}
            onKeyDown={event => {
              if (event.key === 'Escape') {
                setStyleHoverOpen(false)
                setStyleHoverPinned(false)
              }
            }}
          >
            <button
              type="button"
              className={`ac-launcher-pill${(matchedStyleMeta || styleAspectMode === 'dual' || styleAspectMode === 'landscape') ? ' ac-launcher-pill--style-thumb' : ''}${styleAspectMode === 'dual' ? ' ac-launcher-pill--dual-style' : ''}`}
              data-testid="launcher-style-pill"
              data-aspect-mode={styleAspectMode}
              title={styleAspectMode === 'dual' ? `16:9 ${resolvedLandscapeName} · 9:16 ${resolvedPortraitName}` : resolvedStyleName}
              aria-haspopup={onOpenStyles ? undefined : 'dialog'}
              aria-expanded={onOpenStyles ? undefined : styleOpen}
              disabled={busy}
              onClick={() => {
                setStyleHoverOpen(false)
                setStyleHoverPinned(false)
                if (onOpenStyles) onOpenStyles()
                else setStyleOpen(true)
              }}
            >
              {styleAspectMode === 'dual' ? (
                <>
                  <span className="ac-launcher-dual-thumbs" data-testid="launcher-style-dual-thumbs" aria-hidden="true">
                    <span className="ac-launcher-dual-thumb is-landscape">
                      {matchedLandscapeMeta?.poster && <img src={matchedLandscapeMeta.poster} alt="" draggable={false} />}
                    </span>
                    <span className="ac-launcher-dual-thumb is-portrait">
                      {matchedPortraitMeta?.poster && <img src={matchedPortraitMeta.poster} alt="" draggable={false} />}
                    </span>
                  </span>
                  <span className="ac-launcher-style-copy">
                    <span className="ac-launcher-style-kicker">{styleKickerText}</span>
                    <strong className="ac-launcher-style-name" data-testid="launcher-style-name">{resolvedStyleName}</strong>
                  </span>
                  <span className="ac-launcher-caret" aria-hidden="true"><Icon.ChevronDown size={14} /></span>
                </>
              ) : (matchedStyleMeta || styleAspectMode === 'landscape') ? (
                <>
                  {matchedStyleMeta?.poster ? (
                    <img
                      className={`ac-launcher-style-thumb${styleAspectMode === 'landscape' ? ' ac-launcher-style-thumb--landscape' : ''}`}
                      src={matchedStyleMeta.poster}
                      alt=""
                      aria-hidden="true"
                      draggable={false}
                      data-testid="launcher-style-thumb"
                    />
                  ) : styleAspectMode === 'landscape' ? (
                    <span className="ac-launcher-style-thumb ac-launcher-style-thumb--landscape ac-launcher-style-thumb--placeholder" aria-hidden="true" data-testid="launcher-style-thumb" />
                  ) : null}
                  <span className="ac-launcher-style-copy">
                    <span className="ac-launcher-style-kicker">{styleKickerText}</span>
                    <strong className="ac-launcher-style-name" data-testid="launcher-style-name">{resolvedStyleName}</strong>
                  </span>
                  <span className="ac-launcher-caret" aria-hidden="true"><Icon.ChevronDown size={14} /></span>
                </>
              ) : (
                <>
                  <span>{stylePillText}</span>
                  <span className="ac-launcher-caret" aria-hidden="true"><Icon.ChevronDown size={14} /></span>
                </>
              )}
            </button>
            {matchedStyleMeta && matchedStyleMeta.poster && (
              <div
                className={`ac-launcher-style-popover${(styleHoverOpen || styleHoverPinned) ? ' is-open' : ''}${styleAspectMode === 'landscape' ? ' is-landscape' : ''}`}
                data-testid="launcher-style-popover"
                aria-hidden="true"
              >
                <div className="ac-launcher-style-popover-media">
                  <img
                    className="ac-launcher-style-popover-poster"
                    src={matchedStyleMeta.poster}
                    alt=""
                    draggable={false}
                  />
                  {(styleHoverOpen || styleHoverPinned) && matchedStyleMeta.previewUrl && (
                    <video
                      className="ac-launcher-style-popover-video"
                      src={matchedStyleMeta.previewUrl}
                      muted
                      loop
                      playsInline
                      autoPlay
                    />
                  )}
                  <div className="ac-launcher-style-popover-scrim">
                    <span className="ac-launcher-style-popover-name">{resolvedStyleName}</span>
                  </div>
                </div>
              </div>
            )}
          </span>

          {(rangeDurationSec != null && rangeDurationSec > 0 || activeRange !== null) && (
            <button
              type="button"
              className={`ac-launcher-pill${activeRange ? ' ac-launcher-pill--range-active' : ''}`}
              data-testid="launcher-range-pill"
              aria-expanded={rangeOpen}
              disabled={busy}
              onClick={() => setRangeOpen(prev => !prev)}
            >
              <span className={activeRange ? 'ac-mono' : undefined}>
                {activeRange
                  ? `${formatRangeClock(activeRange.start)} – ${formatRangeClock(activeRange.end)}`
                  : t('处理范围')}
              </span>
              <span className="ac-launcher-caret" aria-hidden="true">{rangeOpen ? '▴' : <Icon.ChevronDown size={14} />}</span>
            </button>
          )}

          <button
            type="button"
            className={`ac-launcher-pill${options.language !== 'source' ? ' is-customized' : ''}`}
            data-testid="launcher-language-pill"
            data-output-language-mode={resolvedOutputLanguage.mode}
            data-output-language-code={resolvedOutputLanguage.code}
            title={t('studio.launcher.output_language_hint')}
            aria-haspopup="dialog"
            aria-expanded={languageOpen}
            disabled={busy}
            onClick={() => setLanguageOpen(true)}
          >
            <span>{t('studio.launcher.output_language_pill', { language: outputLanguageLabel })}</span>
            <span className="ac-launcher-caret" aria-hidden="true"><Icon.ChevronDown size={14} /></span>
          </button>

          {!hidePreferences && (
            <button
              type="button"
              className={`ac-launcher-pill${customOptionsCount > 0 ? ' is-customized' : ''}`}
              data-testid="launcher-options-pill"
              aria-haspopup="dialog"
              aria-expanded={preferences}
              disabled={busy}
              onClick={() => setPreferences(true)}
            >
              <span className="ac-launcher-pill-icon" aria-hidden="true"><Icon.Settings size={14} /></span>
              <span>{t('偏好')}</span>
              {customOptionsCount > 0 && <span className="ac-launcher-pill-badge">{customOptionsCount}</span>}
            </button>
          )}
        </div>

        <div className="ac-launcher-cta">
          {!hidePrimaryCta && (
            <Btn variant="cta" data-testid="launcher-submit-btn" disabled={!settled} loading={busy} onClick={() => { setRangeOpen(false); void submit('button') }}>
              {!settled ? t('正在确认导入条件…') : busy && activeRemote ? t('channels.directWorking') : busy ? t("正在生成") : replayOrigin ? t("replays.generate") : t("生成成片")}
            </Btn>
          )}
        </div>
      </div>
    </div>
    {persistentQueueBanner}

    <Dialog
      open={languageOpen}
      onClose={() => setLanguageOpen(false)}
      title={t('studio.launcher.output_language_title')}
      description={t('studio.launcher.output_language_hint')}
      closable
      closeLabel={t('关闭')}
      className="ac-launcher-dialog"
      footer={<div className="ac-launcher-dialog-foot is-end"><Btn variant="cta" onClick={() => setLanguageOpen(false)}>{t('完成')}</Btn></div>}
    >
      <div className="ac-launcher-lang-grid" data-testid="launcher-language-dialog" style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(150px, 1fr))', gap: 8 }}>
        {[
          { code: 'source', label: t('沿用素材语言（推荐）') },
          ...outputLanguages.map(item => ({ code: item.code, label: item.native_name })),
        ].map(item => {
          const active = options.language === item.code
          return (
            <button
              key={item.code}
              type="button"
              className={`ac-launcher-pill${active ? ' is-customized' : ''}`}
              data-testid={`launcher-language-option-${item.code}`}
              aria-pressed={active}
              disabled={busy}
              style={{ justifyContent: 'space-between', width: '100%' }}
              onClick={() => {
                const nextLang = item.code as ImportOptions['language']
                setOptions(prev => ({
                  ...prev,
                  ui_locale: prev.ui_locale || uiLocale(),
                  language: nextLang,
                  ...(nextLang === 'source' && !bilingualSrt ? { subtitle_mode: 'single' } : {}),
                }))
                setLanguageOpen(false)
              }}
            >
              <span>{item.label}</span>
              {active && <span aria-hidden="true">✓</span>}
            </button>
          )
        })}
      </div>
    </Dialog>

    <Dialog
      open={platformOpen}
      onClose={() => setPlatformOpen(false)}
      title={t('准备发布到哪里？')}
      closable
      closeLabel={t('关闭')}
      className="ac-launcher-dialog ac-launcher-dialog--platforms"
      footer={<div className="ac-launcher-dialog-foot is-end"><Btn variant="cta" onClick={() => setPlatformOpen(false)}>{t('完成')}</Btn></div>}
    >
      <PlatformPicker value={platforms} onChange={changePlatforms} disabled={busy} hideLegend />
    </Dialog>

    <Dialog
      open={styleOpen}
      onClose={() => setStyleOpen(false)}
      title={t('editing_style.title')}
      closable
      closeLabel={t('关闭')}
      className="ac-launcher-dialog ac-launcher-dialog--wide"
      footer={
        <div className="ac-launcher-dialog-foot is-end" style={{ justifyContent: 'space-between' }}>
          <button
            type="button"
            className="studio-link"
            data-testid="launcher-open-styles-lib"
            onClick={() => {
              setStyleOpen(false)
              settingsDraft = latestDraft.current
              navigate(styleLibraryTarget)
            }}
          >
            {t('styles_lib.open_all_link')}
          </button>
          <Btn variant="cta" onClick={() => setStyleOpen(false)}>{t('完成')}</Btn>
        </div>
      }
    >
      {templatesOn && visualOn && <StyleProbeLine sourceKey={styleSourceKey} />}
      {templatesOn && styleAspectMode === 'dual' ? (
        <div className="ac-launcher-dual-sections" data-testid="launcher-dual-style-sections">
          <div className="ac-launcher-dual-tabs" role="tablist" aria-label={t('styles_lib.dual_aspect_kicker')} data-testid="launcher-dual-style-tabs">
            <button
              type="button"
              role="tab"
              aria-selected={dualStyleTab === 'landscape'}
              data-testid="launcher-dual-tab-landscape"
              className={`ac-launcher-dual-tab${dualStyleTab === 'landscape' ? ' is-active' : ''}`}
              onClick={() => setDualStyleTab('landscape')}
            >
              <span aria-hidden="true">▭</span>
              <span>{t('styles_lib.dual_tab_landscape', { name: resolvedLandscapeName })}</span>
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={dualStyleTab === 'portrait'}
              data-testid="launcher-dual-tab-portrait"
              className={`ac-launcher-dual-tab${dualStyleTab === 'portrait' ? ' is-active' : ''}`}
              onClick={() => setDualStyleTab('portrait')}
            >
              <span aria-hidden="true">▯</span>
              <span>{t('styles_lib.dual_tab_portrait', { name: resolvedPortraitName })}</span>
            </button>
          </div>
          {dualStyleTab === 'landscape' ? (
            <TemplatePicker
              key="dual-landscape"
              visual={visualOn}
              aspect="landscape"
              disabled={busy}
              value={options.landscape_template || 'classic'}
              sourceKey={styleSourceKey}
              url={url}
              file={file}
              sourceKind={effectiveSource === 'file' ? (file ? 'file' : 'none') : (url.trim() ? 'link' : 'none')}
              hideLegend
              onChange={changeLandscapeTemplate}
            />
          ) : (
            <TemplatePicker
              key="dual-portrait"
              visual={visualOn}
              aspect="portrait"
              disabled={busy}
              value={options.html_template}
              sourceKey={styleSourceKey}
              url={url}
              file={file}
              sourceKind={effectiveSource === 'file' ? (file ? 'file' : 'none') : (url.trim() ? 'link' : 'none')}
              hideLegend
              onChange={changeTemplate}
            />
          )}
        </div>
      ) : templatesOn ? (
        <TemplatePicker
          visual={visualOn}
          aspect={styleAspectMode === 'landscape' ? 'landscape' : 'portrait'}
          disabled={busy}
          value={styleAspectMode === 'landscape' ? (options.landscape_template || 'classic') : options.html_template}
          sourceKey={styleSourceKey}
          url={url}
          file={file}
          sourceKind={effectiveSource === 'file' ? (file ? 'file' : 'none') : (url.trim() ? 'link' : 'none')}
          hideLegend
          onChange={styleAspectMode === 'landscape' ? changeLandscapeTemplate : changeTemplate}
        />
      ) : null}
      {(!templatesOn || chosenTemplate(options.html_template) === 'classic') && portraitChosen && (styleAspectMode !== 'dual' || dualStyleTab === 'portrait') && (
        <div className="studio-field">
          <span>{t('竖版版式')}</span>
          <Select
            aria-label={t('竖版版式')}
            disabled={busy}
            value={options.portrait_style || 'auto'}
            options={[
              { value: 'auto', label: t('按平台默认') },
              { value: 'interview', label: t('访谈式（人物窗口）') },
              { value: 'podcast', label: t('播客式（满屏）') },
            ]}
            onChange={portrait_style => setOptions({ ...options, portrait_style })}
          />
          <small>{t('仅调整竖版布局，字幕与发布文案语言仍按平台。')}</small>
        </div>
      )}
    </Dialog>

    <Dialog
      open={preferences}
      onClose={() => setPreferences(false)}
      title={t("制作偏好")}
      description={t("默认由 AI 匹配。你指定的选项优先，生成后也可以修改。")}
      closable
      closeLabel={t('关闭')}
      className="ac-launcher-dialog"
      footer={
        <div className="ac-launcher-dialog-foot">
          <Btn onClick={() => {
            if (typeof clearRememberedTemplate === 'function') clearRememberedTemplate()
            if (typeof clearRememberedTemplateForAspect === 'function') clearRememberedTemplateForAspect('landscape')
            hasExplicitTemplateChoiceRef.current = false
            hasExplicitLandscapeChoiceRef.current = false
            autoRecommendedRef.current = null
            autoRecommendedLandscapeRef.current = null
            setOptions({ ...defaultImportOptions })
            setSubtitle(null)
            setBrowser('')
          }}>{t("恢复自动")}</Btn>
          <Btn variant="cta" onClick={() => setPreferences(false)}>{t("完成")}</Btn>
        </div>
      }
    >
      <label className="studio-field ac-launcher-instruction-field">
        <span>{t("有特别要求？（选填）")}</span>
        <input
          aria-label={t("制作要求")}
          placeholder={t("例如：保留完整观点或挑战过程")}
          maxLength={1000}
          value={options.instruction}
          disabled={busy}
          onChange={e => setOptions({ ...options, instruction: e.target.value })}
        />
      </label>
      <div className="ac-launcher-srt-row">
        <div className="ac-launcher-srt-info">
          <b>{t('已有字幕')}</b>
          <small>{subtitleLabel ? t('将使用 {{name}}', { name: subtitleLabel }) : t('可选：附带 SRT 字幕文件')}</small>
        </div>
        <div className="studio-actions">
          <Btn size="sm" disabled={busy} onClick={() => subtitleInput.current?.click()}>{t(subtitle ? '更换字幕' : '上传 SRT 字幕')}</Btn>
          {subtitle && <Btn size="sm" variant="text" disabled={busy} onClick={clearSubtitle}>{t('移除')}</Btn>}
        </div>
      </div>
      <OutputCaptionsSwitch label={t('成片显示字幕')} hint={t('关闭后成片不带字幕。标题只在封面上，不会烧进视频。')} />
      <OutputBrandingSwitch label={t('自动添加品牌片尾')} hint={t('默认开启，为自动成片及修改后的导出添加 1.8 秒 AutoClip 动画。关闭后不影响已生成的视频。')} />
      <ImportPreferences value={options} onChange={setOptions} bilingualSrtDetected={bilingualSrt} />
      {source === 'link' && <details className="studio-details"><summary>{t("下载遇到登录限制时")}</summary><BrowserCookieControl browser={browser} busy={busy} onChange={setBrowser} assist={false} /></details>}
    </Dialog>

    <Dialog open={longGate.open} onClose={() => setLongGate(prev => ({ ...prev, open: false }))} title={t('YouTube 横屏')} description={youtubeLongOnlyTooShort ? <>{longFormNotice(longGate.durationSec, platforms)} {t('请再选一个其他平台。')}</> : longFormNotice(longGate.durationSec, platforms)} footer={youtubeLongOnlyTooShort ? <div className="studio-actions"><Btn onClick={() => setLongGate(prev => ({ ...prev, open: false }))}>{t('知道了')}</Btn></div> : <div className="studio-actions"><Btn onClick={() => setLongGate(prev => ({ ...prev, open: false }))}>{t('取消')}</Btn><Btn variant="cta" onClick={() => { const trigger = longGate.trigger || 'button'; setLongGate(prev => ({ ...prev, open: false })); void submit(trigger, undefined, true) }}>{t('确认并开始')}</Btn></div>} />
    <Dialog open={firstWindowGate.open} onClose={() => setFirstWindowGate(prev => ({ ...prev, open: false }))} title={t('首次素材建议')} description={t('第一次建议先试 30 分钟以内，确认模型配置没问题')} footer={<div className="studio-actions" data-testid="t2-first-window-dialog"><Btn onClick={() => setFirstWindowGate(prev => ({ ...prev, open: false }))}>{t('取消')}</Btn><Btn onClick={() => { firstWindowDecided.current = true; sourceWindowOverride.current = null; setOptions(prev => ({ ...prev, source_window: null })); setFirstWindowGate(prev => ({ ...prev, open: false })); void submit(firstWindowGate.trigger || 'button', undefined, true) }}>{t('处理全片')}</Btn><Btn variant="cta" onClick={() => { firstWindowDecided.current = true; sourceWindowOverride.current = { start: 0, end: FIRST_WINDOW_END_SEC }; setOptions(prev => ({ ...prev, source_window: { start: 0, end: FIRST_WINDOW_END_SEC } })); setFirstWindowGate(prev => ({ ...prev, open: false })); void submit(firstWindowGate.trigger || 'button', undefined, true) }}>{t('只处理前 30 分钟')}</Btn></div>} />
  </section>
}
