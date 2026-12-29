import { useEffect, useMemo, useRef, useState } from 'react'
import { Switch } from 'antd'
import { getLocale, t } from '../../../i18n'
import { pipInstallErrorText } from '../../../utils/pipInstallError'
import { Btn, Dialog, ProgressLine, Row, Segmented, StatusDot, acToast, fmtDuration } from '../../../ui'
import { useFlag } from '../../../analytics/flags'
import {
  CropPoint,
  Draft,
  Scene,
  SubtitleCue,
  frameModeAt,
  shotIndexAt,
} from '../types'
import { isBuiltinTemplate } from '../editingStyle'
import { hasBilingualCapability } from '../bilingualSrt'
import {
  CAPTION_COLOR_OPTIONS,
  CAPTION_FONT_OPTIONS,
  CAPTION_POSITION_OPTIONS,
  CAPTION_SIZE_OPTIONS,
  type CaptionAppearance,
  isDefaultCaptionAppearance,
  normalizeCaptionAppearance,
} from '../captionAppearance'
import { posterForTemplate } from '../editingStyleMedia'
import {
  installRemoteTemplate,
  resolveLocalizedCopy,
  useTemplateCatalog,
} from '../templateCatalogClient'
import TemplateCloneModal from '../TemplateCloneModal'
import type { FramingState, SilenceTrimState } from '../DraftSettingsPanel'
import { copyText } from '../outputShare'
import FullTranscriptEditor from './FullTranscriptEditor'
import { buildOpeningHeadlinePatch, captionKey, cuesInPlaybackOrder, cuesInScenes, formatOpeningHeadlineInput, formatTranscriptText, replaceTranscriptText, upsertEditableCueText, withoutEndingPunctuation, type SubtitlePreviewPosition } from './virtualTimeline'

export type InspectorTab = 'frame' | 'captions' | 'cover'

const PlusSvg = () => (
  <svg width="12" height="12" viewBox="0 0 16 16" fill="none" aria-hidden="true">
    <path d="M8 3.2v9.6M3.2 8h9.6" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" />
  </svg>
)

const MinusSvg = () => (
  <svg width="12" height="12" viewBox="0 0 16 16" fill="none" aria-hidden="true">
    <path d="M3.5 8h9" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" />
  </svg>
)

function autoGrowTextarea(el: HTMLTextAreaElement | null) {
  if (!el) return
  el.style.height = 'auto'
  el.style.height = `${el.scrollHeight}px`
}

export default function EditorInspector({
  draft,
  patch,
  templateEditable,
  effectiveTemplate,
  activeTab,
  onTabChange,
  getSubtitlePosition,
  editableTimeline,
  scene,
  currentTime,
  cues,
  sourceLineLimit,
  sourceCues,
  onSeekSubtitle,
  onPlaySubtitle,
  onShot,
  framing,
  onAutoFrame,
  onCancelAutoFrame,
  onInstallFraming,
  silenceTrim,
  onTrimSilences,
  onUndoSilenceTrim,
  coverControl,
  onExportForCover,
  exportBusy,
  onExtendStartToCue,
  onExtendEndToCue,
  onTrimFirstCue,
  onTrimLastCue,
  canRemix = false,
  remixPanel,
  onRemixModeChange,
  otherDraftCount = 0,
  onApplyCaptionStyleToProject,
}: {
  draft: Draft
  patch: (changes: Partial<Draft>, coalesceKey?: string) => void
  templateEditable?: boolean
  effectiveTemplate?: string
  activeTab?: InspectorTab
  onTabChange?: (tab: InspectorTab) => void
  getSubtitlePosition: (cue: SubtitleCue) => SubtitlePreviewPosition | null
  editableTimeline: boolean
  scene?: Scene
  currentTime: number
  cues: SubtitleCue[]
  sourceLineLimit?: number
  sourceCues: SubtitleCue[]
  onSeekSubtitle: (cue: SubtitleCue) => void
  onPlaySubtitle: (cue: SubtitleCue) => void
  onShot: (sceneId: string, changes: Partial<CropPoint>, coalesceKey?: string) => void
  framing: FramingState
  onAutoFrame: () => void
  onCancelAutoFrame?: () => void
  onInstallFraming: () => void
  silenceTrim?: SilenceTrimState
  onTrimSilences?: () => void
  onUndoSilenceTrim?: () => void
  coverControl?: React.ReactNode
  onExportForCover?: () => void
  exportBusy?: boolean
  onExtendStartToCue: (cue: SubtitleCue) => void
  onExtendEndToCue: (cue: SubtitleCue) => void
  onTrimFirstCue: () => void
  onTrimLastCue: () => void
  canRemix?: boolean
  remixPanel?: React.ReactNode
  onRemixModeChange?: (active: boolean) => void
  otherDraftCount?: number
  onApplyCaptionStyleToProject?: () => Promise<number>
}) {
  const [innerTab, setInnerTab] = useState<InspectorTab>('frame')
  const [galleryOpen, setGalleryOpen] = useState(false)
  const [cloneOpen, setCloneOpen] = useState(false)
  const [installingId, setInstallingId] = useState<string | null>(null)
  const [transcriptMode, setTranscriptMode] = useState<'segments' | 'full' | 'remix'>('segments')
  const [transcriptInput, setTranscriptInput] = useState<string | null>(null)
  const [transcriptError, setTranscriptError] = useState('')
  const [editingCue, setEditingCue] = useState<{ key: string; value: string } | null>(null)
  const [copiedSubtitles, setCopiedSubtitles] = useState(false)
  const [appearanceOpen, setAppearanceOpen] = useState(false)
  const [captionStyleTouched, setCaptionStyleTouched] = useState(false)
  const [batchSyncing, setBatchSyncing] = useState(false)
  const copiedTimerRef = useRef<number | null>(null)

  useEffect(() => () => {
    if (copiedTimerRef.current !== null) window.clearTimeout(copiedTimerRef.current)
  }, [])

  const tab = activeTab ?? innerTab
  const setTab = (next: InspectorTab) => {
    if (next !== 'captions' && transcriptMode === 'remix') {
      setTranscriptMode('segments')
      onRemixModeChange?.(false)
    }
    setInnerTab(next)
    onTabChange?.(next)
  }

  useEffect(() => {
    if ((!canRemix || tab !== 'captions') && transcriptMode === 'remix') {
      setTranscriptMode('segments')
      onRemixModeChange?.(false)
    }
  }, [canRemix, tab, transcriptMode, onRemixModeChange])

  const clonerEnabled = useFlag('studio_template_cloner_v1') === true
  const { items: rawCatalogItems, installed: rawInstalled } = useTemplateCatalog()
  const locale = getLocale()

  const draftTemplateAspect: 'landscape' | 'portrait' = draft.aspect === 'landscape' ? 'landscape' : 'portrait'
  const matchesDraftAspect = (item: (typeof rawCatalogItems)[number]) => {
    if (Array.isArray(item.aspects) && item.aspects.length > 0) {
      return item.aspects.includes(draftTemplateAspect)
    }
    if (item.id === 'classic') return true
    const isLandscapeSlug = /_16x9$|_landscape$|^landscape_/.test(item.id)
    return draftTemplateAspect === 'landscape' ? isLandscapeSlug : !isLandscapeSlug
  }
  const catalogItems = useMemo(() => rawCatalogItems.filter(matchesDraftAspect), [rawCatalogItems, draftTemplateAspect])
  const installed = useMemo(() => rawInstalled.filter(matchesDraftAspect), [rawInstalled, draftTemplateAspect])

  const showTemplate = Boolean(templateEditable)
  const selectTemplate = (templateId: string) => {
    if (draft.aspect === 'landscape') {
      patch({ html_template: templateId })
      return
    }
    if (draft.aspect !== 'portrait') {
      patch({
        html_template: templateId,
        aspect: 'portrait',
        layout: draft.layout === 'fit' ? 'crop' : draft.layout,
      })
    } else {
      patch({ html_template: templateId })
    }
  }
  const cropping = draft.aspect !== 'original' && draft.layout === 'crop'
  const tracked = !!scene?.crop_track?.length
  const shotMode = frameModeAt(scene, currentTime)
  const shotIndex = shotIndexAt(scene, currentTime)
  const runtime = framing.status?.status

  const pkg = draft.packaging
  const storedHeadline = pkg?.title_enabled === false
    ? ''
    : pkg?.title_lines?.length
      ? formatOpeningHeadlineInput(pkg.title_lines)
      : (draft.hook || '')
  const [headlineTyping, setHeadlineTyping] = useState<string | null>(null)
  useEffect(() => {
    setHeadlineTyping(null)
  }, [draft.id])
  const headlineValue = headlineTyping ?? storedHeadline
  const subtitlesOn = pkg ? pkg.captions_enabled !== false : draft.subtitles
  const displayCues = useMemo(() => cuesInScenes(cues, draft.scenes), [cues, draft.scenes])
  const fullTranscript = transcriptMode === 'full'
  const remixTranscript = transcriptMode === 'remix' && canRemix && Boolean(remixPanel)
  const orderedCues = useMemo(() => cuesInPlaybackOrder(displayCues, draft.scenes), [displayCues, draft.scenes])
  const stripPunctuation = Boolean(draft.strip_caption_punctuation)
  const showBilingualToggle = hasBilingualCapability(draft, cues)
  const bilingualOn = draft.subtitle_mode === 'bilingual'
  const appearance = normalizeCaptionAppearance(draft.caption_appearance)

  const updateAppearance = (changes: Partial<CaptionAppearance>) => {
    const next = { ...appearance, ...changes }
    patch({ caption_appearance: isDefaultCaptionAppearance(next) ? null : next })
    setCaptionStyleTouched(true)
  }

  const appearanceSummary = [
    t(CAPTION_FONT_OPTIONS.find(o => o.value === appearance.font_preset)?.labelKey || 'studio.caption_appearance.font_default'),
    t(CAPTION_SIZE_OPTIONS.find(o => o.value === appearance.size_preset)?.labelKey || 'studio.caption_appearance.size_medium'),
    t(CAPTION_POSITION_OPTIONS.find(o => o.value === appearance.position_preset)?.labelKey || 'studio.caption_appearance.position_bottom'),
  ].join(' · ')

  const handleBatchSyncCaptionStyle = async () => {
    if (!onApplyCaptionStyleToProject || batchSyncing) return
    setBatchSyncing(true)
    try {
      const updated = await onApplyCaptionStyleToProject()
      setCaptionStyleTouched(false)
      acToast.success(
        updated > 0
          ? t('studio.caption_appearance.batch_sync_done', { count: updated })
          : t('studio.caption_appearance.batch_sync_noop'),
      )
    } catch {
      acToast.error(t('studio.caption_appearance.batch_sync_failed'))
    } finally {
      setBatchSyncing(false)
    }
  }
  const transcriptText = useMemo(() => formatTranscriptText(orderedCues, stripPunctuation), [orderedCues, stripPunctuation])
  const transcriptValue = transcriptInput ?? transcriptText

  const completeSourceCues = sourceCues.length ? sourceCues : cues

  const editTranscript = (value: string) => {
    setTranscriptInput(value)
    const result = replaceTranscriptText(draft, orderedCues, value, sourceLineLimit, completeSourceCues)
    switch (result.status) {
      case 'updated':
        setTranscriptError('')
        patch({ packaging: result.packaging }, 'transcript:full')
        break
      case 'unchanged':
        setTranscriptError('')
        break
      case 'line_count':
        setTranscriptError(t('studio.workbench.transcript_line_count', { expected: result.expected, actual: result.actual }))
        break
      case 'line_length':
        setTranscriptError(t('studio.workbench.transcript_line_length', { line: result.line }))
        break
      case 'too_many_cues':
        setTranscriptError(t('studio.workbench.transcript_too_many'))
        break
    }
  }

  const editCueText = (cue: SubtitleCue, value: string, key: string) => {
    setEditingCue({ key, value })
    setTranscriptInput(null)
    setTranscriptError('')
    const nextPkg = upsertEditableCueText(draft, displayCues, cue, value, sourceLineLimit, completeSourceCues)
    if (nextPkg) patch({ packaging: nextPkg }, `cue:${key}`)
  }

  const changeTranscriptMode = (mode: 'segments' | 'full' | 'remix') => {
    if (mode === 'remix' && (!canRemix || !!transcriptError || exportBusy)) return
    setEditingCue(null)
    setTranscriptInput(null)
    setTranscriptError('')
    setTranscriptMode(mode)
    onRemixModeChange?.(mode === 'remix')
  }

  const handleCopyTranscript = async () => {
    if (!transcriptValue.trim()) return
    const ok = await copyText(transcriptValue)
    if (ok) {
      setCopiedSubtitles(true)
      if (copiedTimerRef.current !== null) window.clearTimeout(copiedTimerRef.current)
      copiedTimerRef.current = window.setTimeout(() => {
        setCopiedSubtitles(false)
        copiedTimerRef.current = null
      }, 2000)
      acToast.success(t('已复制完整字幕'))
    } else {
      acToast.error(t('复制失败，请稍后重试'))
    }
  }

  // Neighboring source sentences strictly outside firstScene.start / lastScene.end
  const firstStart = draft.scenes[0]?.start ?? 0
  const lastEnd = draft.scenes[draft.scenes.length - 1]?.end ?? 0

  const { prevSourceCue, nextSourceCue } = useMemo(() => {
    if (!sourceCues.length || !draft.scenes.length) return { prevSourceCue: null, nextSourceCue: null }
    const shownKeys = new Set(displayCues.map(c => `${c.start.toFixed(2)}:${c.end.toFixed(2)}`))
    let prev: SubtitleCue | null = null
    let next: SubtitleCue | null = null
    for (const c of sourceCues) {
      if (shownKeys.has(`${c.start.toFixed(2)}:${c.end.toFixed(2)}`)) continue
      if (c.end <= firstStart + 0.08 && c.start < firstStart - 0.08) {
        if (!prev || c.end > prev.end) prev = c
      }
      if (c.start >= lastEnd - 0.08 && c.end > lastEnd + 0.08) {
        if (!next || c.start < next.start) next = c
      }
    }
    return { prevSourceCue: prev, nextSourceCue: next }
  }, [sourceCues, displayCues, draft.scenes.length, firstStart, lastEnd])

  const selectedTemplateId = effectiveTemplate || draft.html_template || 'classic'

  // Featured 3 vertical templates in sidebar (always include currently selected template first if not in top 3)
  const featuredTemplates = useMemo(() => {
    const top = installed.slice(0, 3)
    if (top.some(i => i.id === selectedTemplateId)) return top
    const active = installed.find(i => i.id === selectedTemplateId)
    return active ? [active, ...installed.filter(i => i.id !== selectedTemplateId).slice(0, 2)] : top
  }, [installed, selectedTemplateId])

  const templateName = (item: (typeof catalogItems)[number]) =>
    isBuiltinTemplate(item.id)
      ? t(`editing_style.${item.id}.name`)
      : resolveLocalizedCopy(item.name, locale, item.id)

  const handleInstallAndSelect = async (id: string) => {
    if (installingId) return
    setInstallingId(id)
    try {
      await installRemoteTemplate(id)
      selectTemplate(id)
      setGalleryOpen(false)
    } finally {
      setInstallingId(null)
    }
  }

  return (
    <aside id="studio-workbench-inspector" className="studio-wb-inspector" aria-label={t('成片设置')}>
      <div className="studio-wb-inspector-tabs studio-wb-inspector-tabs--3">
        <Segmented
          size="sm"
          ariaLabel={t('成片设置')}
          value={tab}
          options={[
            { value: 'frame', label: t('画面') },
            { value: 'captions', label: t('字幕') },
            { value: 'cover', label: t('封面') },
          ]}
          onChange={value => setTab(value as InspectorTab)}
        />
      </div>

      <div className="studio-wb-inspector-body">
        {tab === 'frame' ? (
          <div className="studio-wb-stack">
            {showTemplate && installed.length > 0 && (
              <div className="studio-wb-section" data-testid="editor-template-section" data-template-aspect={draftTemplateAspect}>
                <div className="studio-wb-sec-head">
                  <span className="studio-wb-sec-label">
                    {t('模板')}
                    <span className="studio-wb-aspect-lock" data-testid="editor-aspect-lock-badge">
                      {draftTemplateAspect === 'landscape' ? t('editor.aspect_lock_16_9') : t('editor.aspect_lock_9_16')}
                    </span>
                  </span>
                  <div className="studio-wb-sec-actions">
                    {clonerEnabled && (
                      <button type="button" className="studio-wb-pill-btn" onClick={() => setCloneOpen(true)}>
                        {t('editing_style.clone.btn')}
                        <span className="ac-beta-pill">Beta</span>
                      </button>
                    )}
                    {catalogItems.length > 3 && (
                      <button type="button" className="studio-wb-pill-btn" onClick={() => setGalleryOpen(true)}>
                        {t('editing_style.view_all', { count: catalogItems.length })} ›
                      </button>
                    )}
                    <button
                      type="button"
                      className="studio-wb-pill-btn"
                      data-testid="editor-more-templates-link"
                      onClick={() => {
                        const target = `/styles?aspect=${draftTemplateAspect}`
                        if (typeof window === 'undefined') return
                        if (window.location?.hash?.startsWith('#/')) {
                          window.location.hash = `#${target}`
                        } else if (typeof window.history?.pushState === 'function') {
                          window.history.pushState(null, '', target)
                          window.dispatchEvent(new PopStateEvent('popstate'))
                        } else {
                          window.location.assign(target)
                        }
                      }}
                    >
                      {draftTemplateAspect === 'landscape' ? t('editor.more_landscape_templates') : t('editor.more_portrait_templates')}
                    </button>
                  </div>
                </div>
                <div
                  className={draftTemplateAspect === 'landscape' ? 'studio-wb-tpl-grid-169' : 'studio-wb-tpl-grid-916'}
                  data-testid="editor-template-grid"
                  data-aspect={draftTemplateAspect}
                  role="radiogroup"
                  aria-label={t('模板')}
                >
                  {featuredTemplates.map(item => {
                    const checked = selectedTemplateId === item.id
                    return (
                      <button
                        type="button"
                        key={item.id}
                        role="radio"
                        aria-checked={checked}
                        data-style-id={item.id}
                        className={`studio-wb-tpl-card${draftTemplateAspect === 'landscape' ? ' is-landscape' : ''}`}
                        onClick={() => selectTemplate(item.id)}
                      >
                        <div className={draftTemplateAspect === 'landscape' ? 'studio-wb-tpl-thumb-169' : 'studio-wb-tpl-thumb-916'}>
                          <img src={draftTemplateAspect === 'landscape' ? posterForTemplate(item.id, item, 'landscape') : posterForTemplate(item.id, item)} alt="" loading="lazy" />
                        </div>
                        <span className="studio-wb-tpl-name">{templateName(item)}</span>
                      </button>
                    )
                  })}
                </div>
              </div>
            )}

            <div className="studio-wb-section">
              <Row label={t('画幅')}>
                <Segmented
                  size="sm"
                  ariaLabel={t('画幅')}
                  value={draft.aspect}
                  options={[
                    { value: 'original', label: t('原画幅') },
                    { value: 'portrait', label: '9:16' },
                    { value: 'landscape', label: '16:9' },
                  ]}
                  onChange={aspect => {
                    const a = aspect as Draft['aspect']
                    const next: Partial<Draft> = {
                      aspect: a,
                      layout: a === 'original' ? 'fit' : draft.aspect === 'original' ? 'crop' : draft.layout,
                    }
                    patch(next)
                  }}
                />
              </Row>

              {draft.aspect !== 'original' && (
                <Row label={t('构图')}>
                  <Segmented
                    size="sm"
                    ariaLabel={t('构图')}
                    value={draft.layout}
                    options={[
                      { value: 'crop', label: t('满屏') },
                      { value: 'blur', label: t('模糊') },
                      { value: 'fit', label: t('留边') },
                    ]}
                    onChange={layout => patch({ layout: layout as Draft['layout'] })}
                  />
                </Row>
              )}

              {cropping && (
                <>
                  <Row label={t('人物居中')}>
                    <div className="studio-actions">
                      {runtime === 'installed' && (
                        <>
                          <Btn size="sm" loading={framing.busy} disabled={framing.busy || silenceTrim?.busy} onClick={onAutoFrame}>
                            {t(framing.busy ? '分析中…' : '自动取景')}
                          </Btn>
                          {framing.busy && onCancelAutoFrame && (
                            <Btn size="sm" variant="text" data-testid="inspector-cancel-autoframe-btn" onClick={onCancelAutoFrame}>
                              {t('取消')}
                            </Btn>
                          )}
                        </>
                      )}
                      {runtime === 'not_installed' && (
                        <Btn size="sm" onClick={onInstallFraming}>{t('安装自动取景')}</Btn>
                      )}
                      {runtime === 'installing' && (
                        <div style={{ width: 120 }}><ProgressLine percent={framing.status?.progress ?? 5} /></div>
                      )}
                      {scene && tracked && (
                        <Segmented
                          size="sm"
                          ariaLabel={t('人物居中')}
                          value={shotMode}
                          options={[
                            { value: 'crop', label: t('裁切') },
                            { value: 'fit', label: t('完整') },
                          ]}
                          onChange={mode => onShot(scene.id, { mode: mode as 'crop' | 'fit' })}
                        />
                      )}
                    </div>
                  </Row>
                  {runtime === 'error' && (
                    <div className="studio-actions">
                      <StatusDot tone="error" label={pipInstallErrorText(t, framing.status)} />
                      <Btn size="sm" onClick={onInstallFraming}>{t('重试')}</Btn>
                    </div>
                  )}
                  {framing.error && (
                    <p className="studio-error" role="alert">{framing.error}</p>
                  )}
                  {scene && tracked && (
                    <div className="studio-wb-micro-meta ac-mono">
                      {t('镜头 {{n}}/{{total}}', { n: shotIndex + 1, total: scene.crop_track!.length })}
                    </div>
                  )}
                </>
              )}
            </div>

            <div className="studio-wb-section">
              {pkg ? (
                <Row label={t('画面标题')}>
                  <Switch
                    size="small"
                    data-testid="inspector-title-enabled-switch"
                    aria-label={t('显示画面标题')}
                    checked={pkg.title_enabled !== false}
                    onChange={checked => patch({ packaging: { ...pkg, title_enabled: checked } })}
                  />
                </Row>
              ) : (
                <span className="studio-wb-sec-label">{t('画面标题')}</span>
              )}
              <input
                className="ac-input"
                aria-label={t('画面标题')}
                maxLength={120}
                value={headlineValue}
                placeholder={t('输入画面标题（留空则不显示）')}
                onChange={e => {
                  setHeadlineTyping(e.target.value)
                  patch(buildOpeningHeadlinePatch(draft, e.target.value), 'hook')
                }}
                onBlur={() => setHeadlineTyping(null)}
              />
            </div>

            <div className="studio-wb-section">
              <Row label={t('原声')} hint={t('关闭后成片静音。')}>
                <Switch
                  size="small"
                  data-testid="inspector-original-audio-switch"
                  aria-label={t('原声')}
                  checked={draft.original_audio}
                  onChange={checked => patch({ original_audio: checked })}
                />
              </Row>
              {draft.original_audio && onTrimSilences && (
                <Row
                  stack
                  label={t('去停顿')}
                  hint={
                    <span
                      role={silenceTrim?.error ? 'alert' : 'status'}
                      aria-live="polite"
                      data-testid="inspector-silence-trim-status"
                    >
                      {silenceTrim?.busy ? t('正在检测画面中的长停顿…')
                        : silenceTrim?.error ? silenceTrim.error
                          : silenceTrim?.result
                            ? (silenceTrim.result.removed_count > 0
                              ? t('已剪掉 {{count}} 处长停顿，共省去 {{sec}} 秒。', {
                                count: silenceTrim.result.removed_count,
                                sec: silenceTrim.result.removed_sec.toFixed(1),
                              })
                              : t('当前片段已经很紧凑，没有明显长停顿。'))
                            : t('自动剪掉口播中的长停顿与气口，保留自然换气，不影响字幕同步。')}
                    </span>
                  }
                >
                  <div className="studio-actions">
                    <Btn
                      size="sm"
                      data-testid="inspector-trim-silences-btn"
                      loading={silenceTrim?.busy}
                      disabled={silenceTrim?.busy || framing.busy}
                      onClick={onTrimSilences}
                    >
                      {t('一键去停顿')}
                    </Btn>
                    {silenceTrim?.canUndo && onUndoSilenceTrim && (
                      <Btn
                        size="sm"
                        variant="text"
                        data-testid="inspector-undo-silence-trim-btn"
                        disabled={silenceTrim?.busy || framing.busy}
                        onClick={onUndoSilenceTrim}
                      >
                        {t('还原停顿')}
                      </Btn>
                    )}
                  </div>
                </Row>
              )}
            </div>
          </div>
        ) : tab === 'captions' ? (
          <div className="studio-wb-stack">
            <div className="studio-wb-captions-toggle">
              <Row label={t('显示字幕')}>
                <Switch
                  size="small"
                  checked={subtitlesOn}
                  aria-label={t('显示字幕')}
                  onChange={checked => {
                    if (pkg) {
                      patch({
                        subtitles: checked,
                        packaging: { ...pkg, captions_enabled: checked, ...(checked ? { burned_captions: false } : {}) },
                      })
                    } else {
                      patch({ subtitles: checked })
                    }
                  }}
                />
              </Row>
              {showBilingualToggle && (
                <Row label={t('studio.subtitle_mode.bilingual_toggle')}>
                  <Switch
                    size="small"
                    checked={bilingualOn}
                    aria-label={t('studio.subtitle_mode.bilingual_toggle')}
                    onChange={checked => {
                      patch({ subtitle_mode: checked ? 'bilingual' : 'single' })
                      setCaptionStyleTouched(true)
                    }}
                  />
                </Row>
              )}
              <Row label={t('studio.workbench.strip_caption_punctuation')}>
                <Switch
                  size="small"
                  aria-label={t('studio.workbench.strip_caption_punctuation')}
                  checked={stripPunctuation}
                  onChange={checked => {
                    setEditingCue(null)
                    setTranscriptInput(null)
                    setTranscriptError('')
                    patch({ strip_caption_punctuation: checked })
                    setCaptionStyleTouched(true)
                  }}
                />
              </Row>
            </div>

            <div className="studio-wb-appearance-wrap">
              <button
                type="button"
                className={`studio-wb-appearance-summary${appearanceOpen ? ' is-open' : ''}`}
                aria-expanded={appearanceOpen}
                data-testid="caption-appearance-toggle"
                onClick={() => setAppearanceOpen(v => !v)}
              >
                <span className="studio-wb-appearance-label">
                  {t('studio.caption_appearance.summary_label')}：{appearanceSummary}
                </span>
                <span className="studio-wb-appearance-caret" aria-hidden="true">
                  {appearanceOpen ? '▴' : '▾'}
                </span>
              </button>
              {appearanceOpen && (
                <div className="studio-wb-appearance-panel" data-testid="caption-appearance-panel">
                  <div className="studio-wb-appearance-row">
                    <span className="studio-wb-appearance-key">{t('studio.caption_appearance.font')}</span>
                    <div className="studio-wb-appearance-pills" role="group" aria-label={t('studio.caption_appearance.font')}>
                      {CAPTION_FONT_OPTIONS.map(opt => (
                        <button
                          key={opt.value}
                          type="button"
                          className={`studio-wb-pill-btn${appearance.font_preset === opt.value ? ' is-on' : ''}`}
                          aria-pressed={appearance.font_preset === opt.value}
                          onClick={() => updateAppearance({ font_preset: opt.value })}
                        >
                          {t(opt.labelKey)}
                        </button>
                      ))}
                    </div>
                  </div>
                  <div className="studio-wb-appearance-row">
                    <span className="studio-wb-appearance-key">{t('studio.caption_appearance.size')}</span>
                    <div className="studio-wb-appearance-pills" role="group" aria-label={t('studio.caption_appearance.size')}>
                      {CAPTION_SIZE_OPTIONS.map(opt => (
                        <button
                          key={opt.value}
                          type="button"
                          className={`studio-wb-pill-btn${appearance.size_preset === opt.value ? ' is-on' : ''}`}
                          aria-pressed={appearance.size_preset === opt.value}
                          onClick={() => updateAppearance({ size_preset: opt.value })}
                        >
                          {t(opt.labelKey)}
                        </button>
                      ))}
                    </div>
                  </div>
                  <div className="studio-wb-appearance-row">
                    <span className="studio-wb-appearance-key">{t('studio.caption_appearance.color')}</span>
                    <div className="studio-wb-appearance-dots" role="group" aria-label={t('studio.caption_appearance.color')}>
                      {CAPTION_COLOR_OPTIONS.map(opt => (
                        <button
                          key={opt.value}
                          type="button"
                          className={`studio-wb-color-dot${appearance.color_preset === opt.value ? ' is-on' : ''}`}
                          title={t(opt.labelKey)}
                          aria-label={t(opt.labelKey)}
                          aria-pressed={appearance.color_preset === opt.value}
                          onClick={() => updateAppearance({ color_preset: opt.value })}
                        >
                          <span
                            className="studio-wb-color-swatch"
                            style={{
                              backgroundColor: opt.swatch,
                              ...(opt.ring ? { boxShadow: `inset 0 0 0 1.5px ${opt.ring}` } : {}),
                            }}
                          />
                        </button>
                      ))}
                    </div>
                  </div>
                  <div className="studio-wb-appearance-row">
                    <span className="studio-wb-appearance-key">{t('studio.caption_appearance.position')}</span>
                    <div className="studio-wb-appearance-pills" role="group" aria-label={t('studio.caption_appearance.position')}>
                      {CAPTION_POSITION_OPTIONS.map(opt => (
                        <button
                          key={opt.value}
                          type="button"
                          className={`studio-wb-pill-btn${appearance.position_preset === opt.value ? ' is-on' : ''}`}
                          aria-pressed={appearance.position_preset === opt.value}
                          onClick={() => updateAppearance({ position_preset: opt.value })}
                        >
                          {t(opt.labelKey)}
                        </button>
                      ))}
                    </div>
                  </div>
                </div>
              )}
              {captionStyleTouched && otherDraftCount > 0 && onApplyCaptionStyleToProject && (
                <div className="studio-wb-batch-sync" role="status" data-testid="caption-batch-sync-bar">
                  <span className="studio-wb-batch-sync-text">{t('studio.caption_appearance.modified_hint')}</span>
                  <button
                    type="button"
                    className="studio-wb-batch-sync-btn"
                    disabled={batchSyncing}
                    onClick={() => void handleBatchSyncCaptionStyle()}
                  >
                    {batchSyncing
                      ? t('studio.caption_appearance.batch_syncing')
                      : t('studio.caption_appearance.apply_to_others', { count: otherDraftCount })}
                  </button>
                </div>
              )}
            </div>

            <div className="studio-wb-section studio-wb-transcript-sec">
              <div className="studio-wb-sec-head">
                <span className="studio-wb-sec-label">{t('字幕')}</span>
                <div className="studio-wb-sec-head-actions">
                  {fullTranscript && (
                    <button
                      type="button"
                      className={`studio-wb-copy-btn${copiedSubtitles ? ' is-on' : ''}`}
                      data-testid="copy-full-transcript-btn"
                      disabled={!transcriptValue.trim()}
                      onClick={() => void handleCopyTranscript()}
                    >
                      {copiedSubtitles ? t('studio.workbench.transcript_copied') : t('studio.workbench.transcript_copy')}
                    </button>
                  )}
                  <Segmented<'segments' | 'full' | 'remix'>
                    ariaLabel={t('字幕')}
                    size="sm"
                    value={remixTranscript ? 'remix' : fullTranscript ? 'full' : 'segments'}
                    options={[
                      { value: 'segments', label: t('studio.workbench.transcript_segmented') },
                      { value: 'full', label: t('studio.workbench.transcript_full') },
                      ...(canRemix ? [{ value: 'remix' as const, label: t('studio.workbench.transcript_remix') }] : []),
                    ]}
                    onChange={changeTranscriptMode}
                  />
                </div>
              </div>
              {remixTranscript ? (
                remixPanel
              ) : (
                <>
              {editableTimeline && !fullTranscript && prevSourceCue && (
                <div className="studio-wb-edge-nudge">
                  <span className="studio-wb-edge-preview" title={prevSourceCue.text}>
                    {prevSourceCue.text}
                  </span>
                  <button
                    type="button"
                    className="studio-wb-cue-icon-btn studio-wb-cue-icon-btn--add"
                    aria-label={t('收进开头')}
                    title={t('收进开头')}
                    onClick={() => onExtendStartToCue(prevSourceCue)}
                  >
                    <PlusSvg />
                  </button>
                </div>
              )}

              {displayCues.length === 0 ? (
                <div className="studio-muted" style={{ padding: '12px 0' }}>
                  {t('暂无字幕台词')}
                </div>
              ) : fullTranscript ? (
                <>
                  <FullTranscriptEditor
                    value={transcriptValue}
                    cues={orderedCues}
                    getSubtitlePosition={getSubtitlePosition}
                    currentTime={currentTime}
                    invalid={Boolean(transcriptError)}
                    onChange={editTranscript}
                    onCommit={() => { if (!transcriptError) setTranscriptInput(null) }}
                    onPlaySubtitle={onPlaySubtitle}
                  />
                  {transcriptError && (
                    <p id="studio-transcript-error" className="studio-error studio-wb-transcript-error" role="status">
                      {transcriptError}
                    </p>
                  )}
                </>
              ) : (
                <div className="studio-wb-transcript">
                  {orderedCues.map((cue, idx) => {
                    const cueKey = cue.source_page_id ?? `${captionKey(cue)}:${idx}`
                    const isActive = currentTime >= cue.start && currentTime <= cue.end
                    const isFirst = editableTimeline && idx === 0 && orderedCues.length > 1
                      && cuesInScenes(orderedCues, [draft.scenes[0]]).length > 1
                    const isLast = editableTimeline && idx === orderedCues.length - 1 && idx > 0
                      && cuesInScenes(orderedCues, [draft.scenes[draft.scenes.length - 1]]).length > 1
                    const shownText = stripPunctuation ? withoutEndingPunctuation(cue.text) : cue.text
                    const cueValue = editingCue?.key === cueKey ? editingCue.value : shownText
                    return (
                      <div
                        key={`${cueKey}-${idx}`}
                        className={`studio-wb-cue-card${isActive ? ' is-active' : ''}`}
                        onClick={() => onSeekSubtitle(cue)}
                      >
                        <div className="studio-wb-cue-head">
                          <span className="studio-wb-cue-time ac-mono">
                            {fmtDuration(cue.start)} – {fmtDuration(cue.end)}
                          </span>
                          {isFirst && (
                            <button
                              type="button"
                              className="studio-wb-cue-icon-btn studio-wb-cue-icon-btn--remove"
                              aria-label={t('裁掉开头')}
                              title={t('裁掉开头')}
                              onClick={e => { e.stopPropagation(); onTrimFirstCue() }}
                            >
                              <MinusSvg />
                            </button>
                          )}
                          {isLast && (
                            <button
                              type="button"
                              className="studio-wb-cue-icon-btn studio-wb-cue-icon-btn--remove"
                              aria-label={t('裁掉结尾')}
                              title={t('裁掉结尾')}
                              onClick={e => { e.stopPropagation(); onTrimLastCue() }}
                            >
                              <MinusSvg />
                            </button>
                          )}
                        </div>
                        <textarea
                          className="studio-wb-cue-textarea"
                          rows={Math.max(1, Math.ceil(cueValue.length / 26))}
                          aria-label={t('修改台词')}
                          value={cueValue}
                          ref={autoGrowTextarea}
                          onClick={e => e.stopPropagation()}
                          onFocus={() => {
                            setEditingCue({ key: cueKey, value: shownText })
                            onSeekSubtitle(cue)
                          }}
                          onBlur={() => setEditingCue(null)}
                          onChange={e => {
                            editCueText(cue, e.target.value, cueKey)
                            autoGrowTextarea(e.currentTarget)
                          }}
                        />
                      </div>
                    )
                  })}
                </div>
              )}

              {editableTimeline && !fullTranscript && nextSourceCue && (
                <div className="studio-wb-edge-nudge">
                  <span className="studio-wb-edge-preview" title={nextSourceCue.text}>
                    {nextSourceCue.text}
                  </span>
                  <button
                    type="button"
                    className="studio-wb-cue-icon-btn studio-wb-cue-icon-btn--add"
                    aria-label={t('收进结尾')}
                    title={t('收进结尾')}
                    onClick={() => onExtendEndToCue(nextSourceCue)}
                  >
                    <PlusSvg />
                  </button>
                </div>
              )}
              {fullTranscript && (
                <div className="studio-wb-transcript-actions">
                  <button
                    type="button"
                    className={`studio-wb-pill-btn${copiedSubtitles ? ' is-on' : ''}`}
                    disabled={!transcriptValue.trim()}
                    onClick={() => void handleCopyTranscript()}
                  >
                    {copiedSubtitles ? t('已复制完整字幕') : t('studio.workbench.transcript_copy')}
                  </button>
                </div>
              )}
                </>
              )}
            </div>
          </div>
        ) : (
          <div className="studio-wb-stack">
            {coverControl ?? (
              <div className="studio-cover-empty">
                <p className="studio-muted">{t('导出成片后会自动生成对应比例的封面')}</p>
                {onExportForCover && (
                  <Btn size="sm" variant="cta" loading={exportBusy} disabled={exportBusy} onClick={onExportForCover}>
                    {t('导出并生成封面')}
                  </Btn>
                )}
              </div>
            )}
          </div>
        )}
      </div>

      <Dialog
        open={galleryOpen}
        onClose={() => setGalleryOpen(false)}
        closable
        closeLabel={t('关闭')}
        title={t('editing_style.gallery_title')}
        className="studio-style-gallery-modal"
      >
        <div className="studio-style-modal-grid">
          {catalogItems.map(item => {
            const checked = selectedTemplateId === item.id
            const busy = installingId === item.id
            return (
              <div
                key={item.id}
                className={`studio-style-card${checked ? ' is-selected' : ''}${!item.installed ? ' studio-style-card--remote' : ''}`}
                onClick={() => {
                  if (item.installed) {
                    selectTemplate(item.id)
                    setGalleryOpen(false)
                  } else {
                    void handleInstallAndSelect(item.id)
                  }
                }}
              >
                <div className={`studio-style-thumb ${draftTemplateAspect === 'landscape' ? 'studio-style-thumb--169' : 'studio-style-thumb--916'}`}>
                  <img src={draftTemplateAspect === 'landscape' ? posterForTemplate(item.id, item, 'landscape') : posterForTemplate(item.id, item)} alt="" loading="lazy" />
                  {!item.installed && (
                    <button
                      type="button"
                      className="studio-style-install-btn"
                      disabled={busy}
                      onClick={e => {
                        e.stopPropagation()
                        void handleInstallAndSelect(item.id)
                      }}
                    >
                      {busy ? t('editing_style.installing') : `↓ ${t('styles_lib.action_get')}`}
                    </button>
                  )}
                </div>
                <div className="studio-style-meta">
                  <span className="studio-style-name">{templateName(item)}</span>
                </div>
              </div>
            )
          })}
        </div>
      </Dialog>

      {clonerEnabled && (
        <TemplateCloneModal
          open={cloneOpen}
          onClose={() => setCloneOpen(false)}
          onSaved={id => {
            selectTemplate(id)
            setCloneOpen(false)
          }}
        />
      )}
    </aside>
  )
}
