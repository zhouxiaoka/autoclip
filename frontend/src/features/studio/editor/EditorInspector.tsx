import { useMemo, useState } from 'react'
import { Modal, Switch } from 'antd'
import { getLocale, t } from '../../../i18n'
import { pipInstallErrorText } from '../../../utils/pipInstallError'
import { Btn, ProgressLine, Row, Segmented, StatusDot, fmtDuration } from '../../../ui'
import { useFlag } from '../../../analytics/flags'
import {
  CropPoint,
  Draft,
  Packaging,
  Scene,
  SubtitleCue,
  frameModeAt,
  shotIndexAt,
} from '../types'
import { isBuiltinTemplate } from '../editingStyle'
import { posterForTemplate } from '../editingStyleMedia'
import {
  installRemoteTemplate,
  resolveLocalizedCopy,
  useTemplateCatalog,
} from '../templateCatalogClient'
import TemplateCloneModal from '../TemplateCloneModal'
import type { FramingState, SilenceTrimState } from '../DraftSettingsPanel'
import { cuesInScenes, upsertEditableCueText } from './virtualTimeline'

export type InspectorTab = 'style' | 'text' | 'cover'

const TITLE_MAX: Record<Packaging['audience_language'], number> = { zh: 12, en: 36, ja: 16 }

const BoltSvg = () => (
  <svg width="12" height="12" viewBox="0 0 16 16" fill="none" aria-hidden="true">
    <path d="M9 2L4 9h4l-1 5 5-7H8l1-5Z" stroke="currentColor" strokeWidth="1.4" strokeLinejoin="round" />
  </svg>
)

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
  activeTab,
  onTabChange,
  scene,
  currentTime,
  cues,
  sourceCues,
  onSeekSourceTime,
  onShot,
  framing,
  onAutoFrame,
  onInstallFraming,
  silenceTrim,
  onTrimSilences,
  onUndoSilenceTrim,
  coverControl,
  onExportForCover,
  exportBusy,
  instruction,
  onInstructionChange,
  onRewrite,
  rewriteBusy,
  onExtendStartToCue,
  onExtendEndToCue,
  onTrimFirstCue,
  onTrimLastCue,
}: {
  draft: Draft
  patch: (changes: Partial<Draft>, coalesceKey?: string) => void
  templateEditable?: boolean
  activeTab?: InspectorTab
  onTabChange?: (tab: InspectorTab) => void
  scene?: Scene
  currentTime: number
  cues: SubtitleCue[]
  sourceCues: SubtitleCue[]
  onSeekSourceTime: (sourceSec: number) => void
  onShot: (sceneId: string, changes: Partial<CropPoint>, coalesceKey?: string) => void
  framing: FramingState
  onAutoFrame: () => void
  onInstallFraming: () => void
  silenceTrim?: SilenceTrimState
  onTrimSilences?: () => void
  onUndoSilenceTrim?: () => void
  coverControl?: React.ReactNode
  onExportForCover?: () => void
  exportBusy?: boolean
  instruction: string
  onInstructionChange: (value: string) => void
  onRewrite: () => void
  rewriteBusy: boolean
  onExtendStartToCue: (cue: SubtitleCue) => void
  onExtendEndToCue: (cue: SubtitleCue) => void
  onTrimFirstCue: () => void
  onTrimLastCue: () => void
}) {
  const [innerTab, setInnerTab] = useState<InspectorTab>('style')
  const [galleryOpen, setGalleryOpen] = useState(false)
  const [cloneOpen, setCloneOpen] = useState(false)
  const [installingId, setInstallingId] = useState<string | null>(null)
  const [rewriteOpen, setRewriteOpen] = useState(false)
  const [editingCue, setEditingCue] = useState<{ key: string; value: string } | null>(null)

  const tab = activeTab ?? innerTab
  const setTab = (next: InspectorTab) => {
    setInnerTab(next)
    onTabChange?.(next)
  }

  const clonerEnabled = useFlag('studio_template_cloner_v1') === true
  const { items: catalogItems, installed } = useTemplateCatalog()
  const locale = getLocale()

  const showTemplate = Boolean(templateEditable)
  const selectTemplate = (templateId: string) => {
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
  const updatePkg = (changes: Partial<Packaging>) => {
    if (!pkg) return
    patch({ packaging: { ...pkg, ...changes } })
  }

  const subtitlesOn = pkg ? pkg.captions_enabled !== false : draft.subtitles
  const pkgCues = pkg?.cues?.length ? pkg.cues : null
  const displayCues = useMemo(
    () => cuesInScenes(pkgCues || cues, draft.scenes),
    [pkgCues, cues, draft.scenes],
  )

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

  // Featured 3 vertical templates in sidebar (always include currently selected template first if not in top 3)
  const featuredTemplates = useMemo(() => {
    const selectedId = draft.html_template || 'classic'
    const top = installed.slice(0, 3)
    if (top.some(i => i.id === selectedId)) return top
    const active = installed.find(i => i.id === selectedId)
    return active ? [active, ...installed.filter(i => i.id !== selectedId).slice(0, 2)] : top
  }, [installed, draft.html_template])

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

  const titleMax = pkg ? (TITLE_MAX[pkg.audience_language] ?? 24) : 120
  const titleLines = pkg ? [pkg.title_lines[0] ?? '', pkg.title_lines[1] ?? ''] : [draft.hook ?? '']
  const setPkgTitleLine = (index: number, value: string) => {
    if (!pkg) return
    const next = [...titleLines]
    next[index] = value.slice(0, titleMax)
    updatePkg({ title_lines: next[1]?.trim() ? [next[0], next[1]] : [next[0]] })
  }

  return (
    <aside className="studio-wb-inspector" aria-label={t('成片设置')}>
      <div className="studio-wb-inspector-tabs studio-wb-inspector-tabs--3">
        <Segmented
          size="sm"
          ariaLabel={t('成片设置')}
          value={tab}
          options={[
            { value: 'style', label: t('样式') },
            { value: 'text', label: t('文案与字幕') },
            { value: 'cover', label: t('封面') },
          ]}
          onChange={value => setTab(value as InspectorTab)}
        />
      </div>

      <div className="studio-wb-inspector-body">
        {tab === 'style' ? (
          <div className="studio-wb-stack">
            {showTemplate && installed.length > 0 && (
              <div className="studio-wb-section">
                <div className="studio-wb-sec-head">
                  <span className="studio-wb-sec-label">{t('模板')}</span>
                  <div className="studio-wb-sec-actions">
                    {clonerEnabled && (
                      <button type="button" className="studio-wb-pill-btn" onClick={() => setCloneOpen(true)}>
                        {t('editing_style.clone.btn')}
                      </button>
                    )}
                    {catalogItems.length > 3 && (
                      <button type="button" className="studio-wb-pill-btn" onClick={() => setGalleryOpen(true)}>
                        {t('editing_style.view_all', { count: catalogItems.length })} ›
                      </button>
                    )}
                  </div>
                </div>
                <div className="studio-wb-tpl-grid-916" role="radiogroup" aria-label={t('模板')}>
                  {featuredTemplates.map(item => {
                    const checked = (draft.html_template || 'classic') === item.id
                    return (
                      <button
                        type="button"
                        key={item.id}
                        role="radio"
                        aria-checked={checked}
                        className="studio-wb-tpl-card"
                        onClick={() => selectTemplate(item.id)}
                      >
                        <div className="studio-wb-tpl-thumb-916">
                          <img src={posterForTemplate(item.id, item)} alt="" loading="lazy" />
                        </div>
                        <span className="studio-wb-tpl-name">{templateName(item)}</span>
                      </button>
                    )
                  })}
                </div>
              </div>
            )}

            <div className="studio-wb-section ac-rows">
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
                  onChange={value => patch({ aspect: value, ...(value === 'portrait' ? { layout: 'crop' as const } : {}) })}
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
                    onChange={value => patch({ layout: value })}
                  />
                </Row>
              )}

              {cropping && (
                <Row label={t('人物居中')}>
                  <div className="studio-actions" style={{ gap: 6 }}>
                    {runtime === 'not_installed' && (
                      <Btn size="sm" onClick={onInstallFraming}>{t('安装自动取景')}</Btn>
                    )}
                    {runtime === 'installing' && (
                      <div style={{ width: 120 }}><ProgressLine percent={framing.status?.progress ?? 5} /></div>
                    )}
                    {runtime === 'error' && (
                      <>
                        <StatusDot tone="error" label={pipInstallErrorText(t, framing.status)} />
                        <Btn size="sm" onClick={onInstallFraming}>{t('重试')}</Btn>
                      </>
                    )}
                    {runtime === 'installed' && (
                      <Btn size="sm" loading={framing.busy} disabled={framing.busy} onClick={onAutoFrame}>
                        {t('自动取景')}
                      </Btn>
                    )}
                    {scene && tracked && (
                      <Segmented
                        size="sm"
                        ariaLabel={t('当前镜头显示方式')}
                        value={shotMode}
                        disabled={framing.busy}
                        options={[
                          { value: 'crop', label: t('裁切') },
                          { value: 'fit', label: t('完整') },
                        ]}
                        onChange={value => onShot(scene.id, { mode: value as CropPoint['mode'] })}
                      />
                    )}
                  </div>
                </Row>
              )}
              {cropping && tracked && scene && (
                <div className="studio-wb-micro-meta ac-mono">
                  {t('镜头 {{n}}/{{total}}', { n: shotIndex + 1, total: scene.crop_track!.length })}
                </div>
              )}
            </div>

            <div className="studio-wb-section ac-rows">
              <Row label={t('字幕')}>
                <Switch
                  size="small"
                  checked={subtitlesOn}
                  onChange={checked => {
                    if (pkg) updatePkg({ captions_enabled: checked })
                    else patch({ subtitles: checked })
                  }}
                />
              </Row>
              {pkg && (
                <Row label={t('顶部标题')}>
                  <Switch
                    size="small"
                    checked={pkg.title_enabled !== false}
                    onChange={checked => updatePkg({ title_enabled: checked })}
                  />
                </Row>
              )}
              {pkg && (Boolean(pkg.issue) || pkg.issue_enabled === false || (pkg.template as string) === 'editorial') && (
                <Row label={t('出处标注')}>
                  <Switch
                    size="small"
                    checked={pkg.issue_enabled !== false}
                    onChange={checked => updatePkg({ issue_enabled: checked })}
                  />
                </Row>
              )}
              <Row label={t('原声')}>
                <Switch
                  size="small"
                  checked={draft.original_audio}
                  onChange={checked => patch({ original_audio: checked })}
                />
              </Row>
            </div>
          </div>
        ) : tab === 'cover' ? (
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
        ) : (
          <div className="studio-wb-stack">
            <div className="studio-wb-section">
              <div className="studio-wb-sec-head">
                <span className="studio-wb-sec-label">{t('画面标题')}</span>
                <button
                  type="button"
                  className={`studio-wb-pill-btn${rewriteOpen ? ' is-on' : ''}`}
                  onClick={() => setRewriteOpen(v => !v)}
                >
                  ✨ {t('AI 润色')}
                </button>
              </div>
              {pkg ? (
                <div className="studio-wb-title-lines">
                  <input
                    className="ac-input"
                    aria-label={t('标题第 {{n}} 行', { n: 1 })}
                    maxLength={titleMax}
                    value={titleLines[0]}
                    placeholder={t('第一行')}
                    onChange={e => setPkgTitleLine(0, e.target.value)}
                  />
                  <input
                    className="ac-input studio-wb-title-accent"
                    aria-label={t('标题第 {{n}} 行', { n: 2 })}
                    maxLength={titleMax}
                    value={titleLines[1] ?? ''}
                    placeholder={t('第二行（可选）')}
                    onChange={e => setPkgTitleLine(1, e.target.value)}
                  />
                </div>
              ) : (
                <textarea
                  className="ac-input ac-textarea"
                  rows={2}
                  aria-label={t('片头标题文字')}
                  maxLength={120}
                  value={draft.hook}
                  placeholder={t('输入画面标题（留空则不显示）')}
                  onChange={e => patch({ hook: e.target.value }, 'hook')}
                />
              )}

              {rewriteOpen && (
                <div className="studio-wb-rewrite-box">
                  <input
                    className="ac-input"
                    aria-label={t('文案修改要求')}
                    placeholder={t('例如：改成更抓人的反问句')}
                    value={instruction}
                    onChange={e => onInstructionChange(e.target.value)}
                    onKeyDown={e => { if (e.key === 'Enter' && instruction.trim()) onRewrite() }}
                  />
                  <Btn size="sm" variant="cta" loading={rewriteBusy} disabled={!instruction.trim()} onClick={onRewrite}>
                    {t('改写')}
                  </Btn>
                </div>
              )}
            </div>

            <div className="studio-wb-section studio-wb-transcript-sec">
              <div className="studio-wb-sec-head">
                <span className="studio-wb-sec-label">{t('台词与字幕')}</span>
                {draft.original_audio && onTrimSilences && (
                  silenceTrim?.canUndo && onUndoSilenceTrim ? (
                    <button type="button" className="studio-wb-pill-btn" disabled={silenceTrim.busy} onClick={onUndoSilenceTrim}>
                      {t('还原停顿')}
                    </button>
                  ) : (
                    <button
                      type="button"
                      className="studio-wb-pill-btn"
                      disabled={silenceTrim?.busy}
                      onClick={onTrimSilences}
                    >
                      <BoltSvg />
                      <span>{silenceTrim?.busy ? t('处理中…') : t('去停顿')}</span>
                    </button>
                  )
                )}
              </div>

              {prevSourceCue && (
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
              ) : (
                <div className="studio-wb-transcript">
                  {displayCues.map((cue, idx) => {
                    const cueKey = `${cue.start.toFixed(2)}-${cue.end.toFixed(2)}`
                    const isActive = currentTime >= cue.start && currentTime <= cue.end
                    const isFirst = idx === 0 && displayCues.length > 1
                    const isLast = idx === displayCues.length - 1 && displayCues.length > 1
                    const cueValue = editingCue?.key === cueKey ? editingCue.value : cue.text
                    return (
                      <div
                        key={`${cueKey}-${idx}`}
                        className={`studio-wb-cue-card${isActive ? ' is-active' : ''}`}
                        onClick={() => onSeekSourceTime(cue.start)}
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
                            setEditingCue({ key: cueKey, value: cue.text })
                            onSeekSourceTime(cue.start)
                          }}
                          onBlur={() => setEditingCue(null)}
                          onChange={e => {
                            const val = e.target.value
                            setEditingCue({ key: cueKey, value: val })
                            autoGrowTextarea(e.currentTarget)
                            const nextPkg = upsertEditableCueText(draft, displayCues, cue, val)
                            if (nextPkg) patch({ packaging: nextPkg }, `cue:${cueKey}`)
                          }}
                        />
                      </div>
                    )
                  })}
                </div>
              )}

              {nextSourceCue && (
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
            </div>
          </div>
        )}
      </div>

      <Modal
        open={galleryOpen}
        onCancel={() => setGalleryOpen(false)}
        footer={null}
        centered
        width={880}
        title={t('editing_style.gallery_title')}
        className="studio-style-gallery-modal"
      >
        <div className="studio-style-modal-grid">
          {catalogItems.map(item => {
            const checked = (draft.html_template || 'classic') === item.id
            const busy = installingId === item.id
            return (
              <div
                key={item.id}
                className={`studio-style-card${checked ? ' is-selected' : ''}${!item.installed ? ' studio-style-card--remote' : ''}`}
                onClick={() => {
                  if (item.installed) {
                    selectTemplate(item.id)
                    setGalleryOpen(false)
                  }
                }}
              >
                <div className="studio-style-thumb">
                  <img src={posterForTemplate(item.id, item)} alt="" loading="lazy" />
                  {!item.installed && (
                    <button
                      type="button"
                      className="studio-style-install-btn"
                      disabled={busy}
                      onClick={e => { e.stopPropagation(); void handleInstallAndSelect(item.id) }}
                    >
                      {busy ? t('editing_style.installing') : t('editing_style.install')}
                    </button>
                  )}
                  {item.installed && (
                    <span className={`studio-style-radio${checked ? ' is-on' : ''}`} aria-hidden="true">{checked ? '✓' : ''}</span>
                  )}
                </div>
                <div className="studio-style-name">{templateName(item)}</div>
              </div>
            )
          })}
        </div>
      </Modal>

      {clonerEnabled && (
        <TemplateCloneModal
          open={cloneOpen}
          onClose={() => setCloneOpen(false)}
          onSaved={id => {
            setCloneOpen(false)
            patch({ html_template: id })
          }}
        />
      )}
    </aside>
  )
}
