import { useState } from 'react'
import { Select, Switch } from 'antd'
import { getLocale, t } from '../../../i18n'
import { pipInstallErrorText } from '../../../utils/pipInstallError'
import { Btn, ProgressLine, Row, Segmented, StatusDot, fmtDuration } from '../../../ui'
import {
  CropPoint,
  Draft,
  Scene,
  SubtitleCue,
  cropAt,
  frameModeAt,
  languages,
  shotIndexAt,
  subtitleStyles,
} from '../types'
import { titlePresets, titleVersions, isArtworkStyle, titleDesignThumbnails } from '../titlePresets'
import { isBuiltinTemplate } from '../editingStyle'
import { posterForTemplate } from '../editingStyleMedia'
import { resolveLocalizedCopy, useTemplateCatalog } from '../templateCatalogClient'
import PackagingSettings from '../PackagingSettings'
import type { FramingState, SilenceTrimState } from '../DraftSettingsPanel'
import type { SourcePreview } from '../api'
import { patchPackagingCueText } from './virtualTimeline'
import HookPanel from './HookPanel'

const ACCENT_DEFAULT: Record<string, string> = {
  comic: '#ffe52d',
  neon: '#ccff00',
  editorial: '#ff4826',
  pixel: '#ed327c',
  frosted: '#00e6dc',
}

export type InspectorTab = 'frame' | 'subtitle' | 'hook' | 'packaging' | 'ai'

export default function EditorInspector({
  projectId,
  draft,
  patch,
  templateEditable,
  hookEnabled = true,
  activeTab,
  onTabChange,
  onPreviewOpening,
  onVersionsCreated,
  scene,
  currentTime,
  cues,
  onSeekSourceTime,
  onShot,
  framing,
  onAutoFrame,
  onInstallFraming,
  onPortrait,
  silenceTrim,
  onTrimSilences,
  onUndoSilenceTrim,
  coverControl,
  instruction,
  onInstructionChange,
  onRewrite,
  rewriteBusy,
  sourcePreview,
  playbackError,
  showRendered,
  onPreparePreview,
}: {
  projectId: string
  draft: Draft
  templateEditable?: boolean
  hookEnabled?: boolean
  activeTab?: InspectorTab
  onTabChange?: (tab: InspectorTab) => void
  onPreviewOpening: () => void
  onVersionsCreated: () => void
  patch: (changes: Partial<Draft>, coalesceKey?: string) => void
  scene?: Scene
  currentTime: number
  cues: SubtitleCue[]
  onSeekSourceTime: (sourceSec: number) => void
  onShot: (sceneId: string, changes: Partial<CropPoint>, coalesceKey?: string) => void
  framing: FramingState
  onAutoFrame: () => void
  onInstallFraming: () => void
  onPortrait: () => void
  silenceTrim?: SilenceTrimState
  onTrimSilences?: () => void
  onUndoSilenceTrim?: () => void
  coverControl?: React.ReactNode
  instruction: string
  onInstructionChange: (value: string) => void
  onRewrite: () => void
  rewriteBusy: boolean
  sourcePreview: SourcePreview
  playbackError: boolean
  showRendered: boolean
  onPreparePreview: () => void
}) {
  const [innerTab, setInnerTab] = useState<InspectorTab>('frame')
  const tab = activeTab ?? innerTab
  const effectiveTab: InspectorTab = tab === 'hook' && !hookEnabled ? 'frame' : tab
  const setTab = (next: InspectorTab) => {
    setInnerTab(next)
    onTabChange?.(next)
  }
  const tabOptions: { value: InspectorTab; label: string }[] = [
    { value: 'frame', label: t('studio.workbench.tab_frame') },
    { value: 'subtitle', label: t('studio.workbench.tab_subtitle') },
    ...(hookEnabled ? [{ value: 'hook' as const, label: t('studio.hook.tabLabel') }] : []),
    { value: 'packaging', label: t('studio.workbench.tab_packaging') },
    { value: 'ai', label: t('studio.workbench.tab_ai') },
  ]
  const { installed } = useTemplateCatalog()
  const locale = getLocale()

  const showTemplate = templateEditable && draft.aspect === 'portrait'
  const designed = showTemplate && !!draft.html_template && draft.html_template !== 'classic'
  const artwork = isArtworkStyle(draft.title_style)
  const style = draft.title_style || 'plain'
  const cropping = draft.aspect !== 'original' && draft.layout === 'crop'
  const sceneCrop = cropAt(scene, currentTime, draft.crop_x ?? 0.5)
  const tracked = !!scene?.crop_track?.length
  const shotMode = frameModeAt(scene, currentTime)
  const shotIndex = shotIndexAt(scene, currentTime)
  const runtime = framing.status?.status

  const pkgCues = draft.packaging?.cues?.length ? draft.packaging.cues : null
  const displayCues = pkgCues || cues
  const quickPrompts = [
    t('studio.workbench.prompt_hook'),
    t('studio.workbench.prompt_short'),
    t('studio.workbench.prompt_casual'),
  ]

  return (
    <aside className="studio-wb-inspector" aria-label={t('成片设置')}>
      <div className={`studio-wb-inspector-tabs${hookEnabled ? '' : ' is-4-tabs'}`}>
        <Segmented
          size="sm"
          ariaLabel={t('成片设置')}
          value={effectiveTab}
          options={tabOptions}
          onChange={value => setTab(value as InspectorTab)}
        />
      </div>

      <div className="studio-wb-inspector-body">
        <div className="ac-rows">
          {effectiveTab === 'frame' && (
            <>
              {showTemplate && installed.length > 0 && (
                <Row stack label={t('editing_style.title')}>
                  <div className="studio-wb-style-grid" role="radiogroup" aria-label={t('editing_style.title')}>
                    {installed.map(item => {
                      const label = isBuiltinTemplate(item.id)
                        ? t(`editing_style.${item.id}.name`)
                        : resolveLocalizedCopy(item.name, locale, item.id)
                      const checked = (draft.html_template || 'classic') === item.id
                      return (
                        <button
                          type="button"
                          key={item.id}
                          role="radio"
                          aria-checked={checked}
                          className="studio-wb-style-card"
                          onClick={() => patch({ html_template: item.id })}
                        >
                          <div className="studio-wb-style-thumb">
                            <img src={posterForTemplate(item.id, item)} alt="" loading="lazy" />
                          </div>
                          <span className="studio-wb-style-name">{label}</span>
                        </button>
                      )
                    })}
                  </div>
                </Row>
              )}

              <Row label={t('画幅')}>
                <div className="studio-actions" style={{ gap: 6 }}>
                  {draft.aspect !== 'portrait' && (
                    <Btn size="sm" variant="text" onClick={onPortrait}>{t('一键竖屏')}</Btn>
                  )}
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
                </div>
              </Row>

              {draft.aspect !== 'original' && (
                <Row
                  label={t('构图')}
                  hint={cropping ? t('主体铺满画面，自动对准说话的人。') : t('保留完整画面，两侧留边或模糊背景。')}
                >
                  <Segmented
                    size="sm"
                    ariaLabel={t('构图')}
                    value={draft.layout}
                    options={[
                      { value: 'crop', label: t('满屏') },
                      { value: 'blur', label: t('模糊背景') },
                      { value: 'fit', label: t('留边') },
                    ]}
                    onChange={value => patch({ layout: value })}
                  />
                </Row>
              )}

              {cropping && (
                <Row
                  stack
                  label={t('取景')}
                  hint={
                    runtime === 'not_installed'
                      ? t('首次使用需下载人物识别组件（约 {{size}} MB），之后按镜头自动对准说话的人；没有人物的画面（引用卡、PPT）会完整显示。', { size: framing.status?.size_mb ?? 45 })
                      : runtime === 'installing'
                        ? (framing.status?.message || t('正在下载人物识别组件…'))
                        : framing.busy
                          ? t('正在按镜头识别人物位置…')
                          : framing.error
                            ? framing.error
                            : framing.result
                              ? (framing.result.framed
                                ? t('已按 {{shots}} 个镜头自动取景，{{fit}} 个没有人物的镜头改为完整显示。播放到某个镜头时可单独调整它。', framing.result)
                                : t('没有识别到人物，请手动调整取景位置。'))
                              : tracked
                                ? t('studio.workbench.crop_drag_hint')
                                : t('studio.workbench.crop_drag_hint')
                  }
                >
                  {runtime === 'not_installed' && <Btn size="sm" onClick={onInstallFraming}>{t('下载并自动取景')}</Btn>}
                  {runtime === 'installing' && <ProgressLine percent={framing.status?.progress ?? 5} />}
                  {runtime === 'error' && <StatusDot tone="error" label={pipInstallErrorText(t, framing.status)} />}
                  {runtime === 'error' && <Btn size="sm" onClick={onInstallFraming}>{t('重新安装')}</Btn>}
                  {runtime === 'installed' && !framing.busy && (
                    <Btn size="sm" onClick={onAutoFrame}>
                      {framing.result ? t('重新自动取景') : t('自动取景')}
                    </Btn>
                  )}
                  {scene && (
                    <div className="studio-shot-controls">
                      {tracked && (
                        <span className="studio-muted ac-mono">
                          {t('镜头 {{n}}/{{total}}', { n: shotIndex + 1, total: scene.crop_track!.length })}
                        </span>
                      )}
                      <Segmented
                        size="sm"
                        ariaLabel={t('当前镜头显示方式')}
                        value={shotMode}
                        disabled={framing.busy}
                        options={[
                          { value: 'crop', label: t('对准人物') },
                          { value: 'fit', label: t('完整画面') },
                        ]}
                        onChange={value => onShot(scene.id, { mode: value })}
                      />
                    </div>
                  )}
                  <input
                    aria-label={t('取景位置')}
                    type="range"
                    min="0"
                    max="1"
                    step=".01"
                    value={sceneCrop}
                    disabled={framing.busy || shotMode === 'fit'}
                    onChange={e => {
                      let next = Number(e.target.value)
                      if (Math.abs(next - 0.5) < 0.015) next = 0.5
                      if (scene) onShot(scene.id, { crop_x: next }, `crop:${scene.id}`)
                      else patch({ crop_x: next }, 'crop:draft')
                    }}
                  />
                </Row>
              )}
            </>
          )}

          {effectiveTab === 'subtitle' && (
            <>
              {draft.packaging ? (
                <Row label={t('字幕')} hint={t('关闭后成片不压字幕，标题和名牌保留。')}>
                  <Switch
                    size="small"
                    checked={draft.packaging.captions_enabled !== false}
                    onChange={checked => patch({ packaging: { ...draft.packaging!, captions_enabled: checked } })}
                    aria-label={t('字幕')}
                  />
                </Row>
              ) : (
                <Row label={t('字幕')} hint={t('把字幕压进画面，整条成片统一样式。')}>
                  <Switch size="small" checked={draft.subtitles} onChange={value => patch({ subtitles: value })} />
                </Row>
              )}

              {!draft.packaging && !designed && draft.subtitles && (
                <Row stack label={t('字幕样式')}>
                  <div className="studio-tiles" role="radiogroup" aria-label={t('字幕样式')}>
                    {subtitleStyles.map(preset => (
                      <button
                        type="button"
                        key={preset.value}
                        className="studio-tile"
                        role="radio"
                        aria-checked={(draft.subtitle_style || 'clean') === preset.value}
                        onClick={() => patch({ subtitle_style: preset.value })}
                      >
                        <span className="studio-tile-sample">
                          <span className={`studio-caption studio-caption--${preset.value}`}>{t('这里是字幕效果')}</span>
                        </span>
                        <span className="studio-tile-label">{t(preset.label)}</span>
                      </button>
                    ))}
                  </div>
                </Row>
              )}

              {!draft.packaging && (
                <Row label={t('文字语言')} hint={t('选择翻译语言后，渲染时会翻译片头文字与字幕。')}>
                  <Select
                    aria-label={t('文字语言')}
                    size="small"
                    style={{ width: 140 }}
                    value={draft.language}
                    options={languages.map(l => ({ value: l.value, label: l.value === 'source' ? t('原语言') : l.label }))}
                    onChange={value => patch({ language: value as Draft['language'] })}
                  />
                </Row>
              )}

              <Row
                stack
                label={t('studio.workbench.transcript_title')}
                hint={pkgCues ? t('studio.workbench.transcript_edit_hint') : t('studio.workbench.transcript_jump_hint')}
              >
                {displayCues.length === 0 ? (
                  <p className="studio-muted" style={{ margin: 0 }}>{t('studio.workbench.transcript_empty')}</p>
                ) : (
                  <div className="studio-wb-cue-list">
                    {displayCues.map((cue, idx) => {
                      const isActive = cue.start <= currentTime && currentTime < cue.end
                      return (
                        <div
                          key={`${cue.start}-${idx}`}
                          className={`studio-wb-cue-card${isActive ? ' is-active' : ''}`}
                          onClick={() => onSeekSourceTime(cue.start + 0.05)}
                        >
                          <div className="studio-wb-cue-head ac-mono">
                            <span>{fmtDuration(cue.start)} – {fmtDuration(cue.end)}</span>
                            <span>{pkgCues ? t('studio.workbench.editable') : t('studio.workbench.jump')}</span>
                          </div>
                          {pkgCues ? (
                            <input
                              className="studio-wb-cue-input"
                              aria-label={`${t('studio.workbench.transcript_line')} ${idx + 1}`}
                              value={cue.text}
                              onClick={e => {
                                e.stopPropagation()
                                onSeekSourceTime(cue.start + 0.05)
                              }}
                              onChange={e => {
                                const nextPkg = patchPackagingCueText(draft, idx, e.target.value)
                                if (nextPkg) patch({ packaging: nextPkg }, `cue:${idx}`)
                              }}
                            />
                          ) : (
                            <p className="studio-wb-cue-readonly">{cue.text}</p>
                          )}
                        </div>
                      )
                    })}
                  </div>
                )}
              </Row>
            </>
          )}

          {effectiveTab === 'hook' && hookEnabled && (
            <HookPanel
              projectId={projectId}
              draft={draft}
              cues={cues}
              patch={patch}
              onPreviewOpening={onPreviewOpening}
              onAuditionSource={onSeekSourceTime}
              onVersionsCreated={onVersionsCreated}
            />
          )}

          {effectiveTab === 'packaging' && (
            <>
              <Row stack label={t('成片名称')}>
                <input
                  className="ac-input"
                  aria-label={t('成片名称')}
                  maxLength={200}
                  value={draft.title}
                  onChange={e => patch({ title: e.target.value }, 'title')}
                />
              </Row>

              {draft.packaging ? (
                <PackagingSettings draft={draft} patch={changes => patch(changes)} />
              ) : !designed && (
                <details className="ac-disclosure" open={!!draft.hook.trim() || undefined}>
                  <summary>{t('片头文字（可选）')}</summary>
                  <Row stack label={t('片头文字')} hint={t('在第一个镜头上显示最多 4 秒的大字，适合游戏、推广类内容；访谈、讲解可以留空。')}>
                    <textarea
                      className="ac-input ac-textarea"
                      style={{ minHeight: 56 }}
                      aria-label={t('片头标题文字')}
                      maxLength={120}
                      value={draft.hook}
                      placeholder={t('例如：一个问题，或一句结论')}
                      onChange={e => patch({ hook: e.target.value }, 'hook')}
                    />
                  </Row>
                  {!!draft.hook.trim() && (
                    <>
                      <Row stack label={t('片头样式')} hint={t('缩略图为设计参考，实际文字效果见左侧预览。')}>
                        <div className="studio-tiles studio-tiles--3" role="radiogroup" aria-label={t('片头样式')}>
                          {titlePresets.map(preset => (
                            <button
                              type="button"
                              key={preset.value}
                              className="studio-tile"
                              role="radio"
                              aria-checked={style === preset.value}
                              onClick={() => patch({ title_style: preset.value, title_template_version: isArtworkStyle(preset.value) ? 6 : 1, title_accent: null })}
                            >
                              {titleDesignThumbnails[preset.value]
                                ? <img className="studio-tile-image" src={titleDesignThumbnails[preset.value]} alt="" width={360} height={240} />
                                : <span className="studio-tile-sample studio-tile-sample--center"><span className={`studio-hook studio-hook--${preset.value}`}>{t('片头')}</span></span>}
                              <span className="studio-tile-label">{t(preset.label)}</span>
                            </button>
                          ))}
                        </div>
                      </Row>
                      {artwork && (
                        <details className="ac-disclosure">
                          <summary>{t('调整文字样式')}</summary>
                          <Row label={t('样式版本')}>
                            <Select
                              aria-label={t('样式版本')}
                              size="small"
                              style={{ width: 160 }}
                              value={draft.title_template_version ?? 1}
                              options={titleVersions(draft.title_style).map(v => ({ value: v.value, label: t(v.label) }))}
                              onChange={value => patch({ title_template_version: value as Draft['title_template_version'] })}
                            />
                          </Row>
                          <Row label={t('强调色')}>
                            <input
                              type="color"
                              aria-label={t('标题强调色')}
                              value={draft.title_accent || ACCENT_DEFAULT[style] || '#dfff00'}
                              onChange={e => patch({ title_accent: e.target.value }, 'title_accent')}
                            />
                          </Row>
                          <Row stack label={t('文字大小')}>
                            <input
                              type="range"
                              aria-label={t('文字大小')}
                              min=".75"
                              max="1.2"
                              step=".05"
                              value={draft.title_scale ?? 1}
                              onChange={e => patch({ title_scale: Number(e.target.value) }, 'title_scale')}
                            />
                          </Row>
                          <Row stack label={t('文字位置')}>
                            <input
                              type="range"
                              aria-label={t('文字位置')}
                              min=".06"
                              max=".70"
                              step=".01"
                              value={draft.title_y ?? 0.12}
                              onChange={e => patch({ title_y: Number(e.target.value) }, 'title_y')}
                            />
                          </Row>
                          {!['pixel', 'frosted'].includes(style) && (
                            <Row label={t('入场动效')} hint={t('翻译与动效以渲染结果为准；支持手动换行。')}>
                              <Switch size="small" checked={draft.title_motion ?? true} onChange={value => patch({ title_motion: value })} />
                            </Row>
                          )}
                        </details>
                      )}
                    </>
                  )}
                </details>
              )}

              <Row label={t('原声')} hint={t('关闭后成片静音。')}>
                <Switch size="small" checked={draft.original_audio} onChange={value => patch({ original_audio: value })} />
              </Row>

              <Row label={t('封面')}>
                {coverControl ?? t('导出时自动生成')}
              </Row>
            </>
          )}

          {effectiveTab === 'ai' && (
            <>
              <Row stack label={t('文案修改要求')}>
                <textarea
                  className="ac-input ac-textarea"
                  style={{ minHeight: 72 }}
                  aria-label={t('文案修改要求')}
                  placeholder={t('告诉 AI 怎么改文案，例如：开头改成一个简短的问题')}
                  value={instruction}
                  onChange={e => onInstructionChange(e.target.value)}
                />
                <div className="studio-wb-chips">
                  {quickPrompts.map(q => (
                    <button
                      type="button"
                      key={q}
                      className="studio-wb-chip"
                      onClick={() => onInstructionChange(q)}
                    >
                      {q}
                    </button>
                  ))}
                </div>
                <Btn variant="cta" size="sm" loading={rewriteBusy} disabled={!instruction.trim()} onClick={onRewrite}>
                  {t('改一版文案')}
                </Btn>
              </Row>

              {draft.original_audio && onTrimSilences && (
                <Row
                  stack
                  label={t('去停顿')}
                  hint={
                    silenceTrim?.busy ? t('正在检测画面中的长停顿…')
                      : silenceTrim?.error ? silenceTrim.error
                        : silenceTrim?.result
                          ? (silenceTrim.result.removed_count > 0
                            ? t('已剪掉 {{count}} 处长停顿，共省去 {{sec}} 秒。', { count: silenceTrim.result.removed_count, sec: silenceTrim.result.removed_sec.toFixed(1) })
                            : t('当前片段已经很紧凑，没有明显长停顿。'))
                          : t('自动剪掉口播中的长停顿与气口，保留自然换气，不影响字幕同步。')
                  }
                >
                  <div className="studio-actions">
                    <Btn size="sm" loading={silenceTrim?.busy} disabled={silenceTrim?.busy} onClick={onTrimSilences}>
                      {t('一键去停顿')}
                    </Btn>
                    {silenceTrim?.canUndo && onUndoSilenceTrim && (
                      <Btn size="sm" variant="text" disabled={silenceTrim?.busy} onClick={onUndoSilenceTrim}>
                        {t('还原停顿')}
                      </Btn>
                    )}
                  </div>
                </Row>
              )}

              {!showRendered && (sourcePreview.status !== 'completed' || playbackError) && (
                <Row stack label={t('生成兼容预览')}>
                  <details
                    open={playbackError || ['queued', 'running', 'failed'].includes(sourcePreview.status)}
                    className="studio-muted"
                  >
                    <summary style={{ cursor: 'pointer', fontSize: 12 }}>{t('生成兼容预览')}</summary>
                    <p style={{ margin: '6px 0 8px' }}>{t('原片无法播放时，可生成兼容预览；原片不变，不调用模型。')}</p>
                    {sourcePreview.error && <p className="studio-error">{t(sourcePreview.error)}</p>}
                    <Btn
                      size="sm"
                      disabled={['queued', 'running'].includes(sourcePreview.status)}
                      onClick={onPreparePreview}
                    >
                      {t(['queued', 'running'].includes(sourcePreview.status) ? '正在生成兼容预览，长视频可能需要几分钟…' : '生成兼容预览')}
                    </Btn>
                  </details>
                </Row>
              )}
            </>
          )}
        </div>
      </div>
    </aside>
  )
}
