import { useMemo, useState } from 'react'
import { Switch } from 'antd'
import { useTranslation } from 'react-i18next'
import { Btn, Icon, fmtDuration } from '../../../ui'
import { trackHookApplied } from '../../../analytics/studio'
import { errorText, studioApi } from '../api'
import { isArtworkStyle, titlePresets } from '../titlePresets'
import type { Draft, HookAngle, HookHighlight, HookPackage, HookVariant, SubtitleCue } from '../types'
import {
  applyHighlightLeadIn,
  buildOpeningHeadlinePatch,
  findHighlightLeadIn,
  removeHighlightLeadIn,
} from './virtualTimeline'

const ANGLE_LABEL_KEY: Record<HookAngle, string> = {
  contrarian: 'studio.hook.angleContrarian',
  result: 'studio.hook.angleResult',
  question: 'studio.hook.angleQuestion',
}

const STYLE_CHIPS: readonly { value: NonNullable<Draft['title_style']>; label: string; dot?: string }[] = [
  { value: 'editorial', label: '极简大字', dot: '#FF4826' },
  { value: 'comic', label: '漫画冲击', dot: '#FFE52D' },
  { value: 'neon', label: '霓虹发光', dot: '#9EE600' },
  { value: 'frosted', label: '磨砂玻璃', dot: '#56D8D8' },
  { value: 'arena', label: '电竞高光', dot: '#C084FC' },
  { value: 'plain', label: '纯文字' },
]

interface Props {
  projectId: string
  draft: Draft
  cues: SubtitleCue[]
  patch: (changes: Partial<Draft>, coalesceKey?: string) => void
  onPreviewOpening: () => void
  onAuditionSource: (sourceSec: number) => void
  onVersionsCreated: () => void
}

function buildLocalFallbackHighlights(draft: Draft, cues: SubtitleCue[]): HookHighlight[] {
  const mains = draft.scenes.filter(s => s.role !== 'hook')
  const scenes = mains.length ? mains : draft.scenes
  const total = scenes.reduce((sum, s) => sum + Math.max(0.1, s.end - s.start), 0)
  const minOffset = total >= 10 ? Math.min(3, total * 0.2) : 1.5
  const out: HookHighlight[] = []
  let cursor = 0
  let seq = 1
  for (const sc of scenes) {
    for (const c of cues) {
      if (c.end <= sc.start || c.start >= sc.end) continue
      const a = Math.max(sc.start, c.start)
      const b = Math.min(sc.end, c.end)
      const dur = b - a
      const offset = cursor + (a - sc.start)
      const text = (c.text || '').replace(/\n/g, ' ').trim()
      if (offset >= minOffset && dur >= 1.5 && text.length >= 6) {
        const clampedDur = Math.min(dur, 4.2)
        out.push({
          id: `L${seq++}`,
          scene_id: sc.id,
          start: Math.round(a * 10) / 10,
          end: Math.round((a + clampedDur) * 10) / 10,
          clip_start: Math.round(offset * 10) / 10,
          duration: Math.round(clampedDur * 10) / 10,
          quote: text.slice(0, 120),
        })
      }
      if (out.length >= 3) return out
    }
    cursor += Math.max(0.1, sc.end - sc.start)
  }
  return out
}

export default function HookPanel({
  projectId,
  draft,
  cues,
  patch,
  onPreviewOpening,
  onAuditionSource,
  onVersionsCreated,
}: Props) {
  const { t } = useTranslation()
  const [pkg, setPkg] = useState<HookPackage | null>(null)
  const [activeId, setActiveId] = useState<string>('')
  const [checkedIds, setCheckedIds] = useState<string[]>([])
  const [generating, setGenerating] = useState(false)
  const [creatingProgress, setCreatingProgress] = useState<{ done: number; total: number } | null>(null)
  const [error, setError] = useState('')
  const [statusMsg, setStatusMsg] = useState('')
  const [styleOpen, setStyleOpen] = useState(true)

  const leadInScene = useMemo(() => findHighlightLeadIn(draft.scenes), [draft.scenes])
  const leadInOn = !!leadInScene
  const activeStyle = draft.title_style || 'plain'
  const activeStyleLabel = useMemo(
    () => titlePresets.find(p => p.value === activeStyle)?.label || '纯文字',
    [activeStyle],
  )
  const headlineValue = draft.packaging?.title_lines?.length
    ? draft.packaging.title_lines.join('\n')
    : draft.hook

  const highlights = useMemo<HookHighlight[]>(() => {
    if (pkg?.highlights?.length) return pkg.highlights
    const sourceCues = draft.packaging?.cues?.length ? draft.packaging.cues : cues
    return buildLocalFallbackHighlights(draft, sourceCues)
  }, [pkg, draft, cues])

  const activeVariant = pkg?.variants.find(v => v.id === activeId) || null

  const applyVariant = (variant: HookVariant) => {
    setActiveId(variant.id)
    setStatusMsg('')
    patch(buildOpeningHeadlinePatch(draft, variant.text, variant.recommended_style))
    onPreviewOpening()
    trackHookApplied(projectId, {
      hook_angle: variant.angle,
      has_lead_in: leadInOn,
      created_versions: 0,
      aspect: draft.aspect,
    })
  }

  const handleGenerate = async () => {
    setGenerating(true)
    setError('')
    setStatusMsg('')
    try {
      const result = await studioApi.hookVariants(projectId, draft)
      setPkg(result)
      setStyleOpen(false)
      if (result.variants.length) {
        const first = result.variants[0]
        setActiveId(first.id)
        setCheckedIds([first.id])
        patch(buildOpeningHeadlinePatch(draft, first.text, first.recommended_style))
        onPreviewOpening()
      }
    } catch (e) {
      setError(t(errorText(e)))
    } finally {
      setGenerating(false)
    }
  }

  const toggleChecked = (id: string) => {
    setCheckedIds(prev => (prev.includes(id) ? prev.filter(x => x !== id) : [...prev, id]))
  }

  const applyHighlight = (hl: HookHighlight) => {
    const nextScenes = applyHighlightLeadIn(
      draft,
      hl,
      `hook-${Date.now().toString(36)}`,
      t('studio.hook.leadInSceneLabel'),
    )
    patch({ scenes: nextScenes })
    onPreviewOpening()
    trackHookApplied(projectId, {
      hook_angle: activeVariant?.angle || 'custom',
      has_lead_in: true,
      created_versions: 0,
      aspect: draft.aspect,
    })
  }

  const handleToggleLeadIn = (checked: boolean) => {
    setStatusMsg('')
    if (!checked) {
      patch({ scenes: removeHighlightLeadIn(draft.scenes) })
      return
    }
    if (highlights.length) {
      applyHighlight(highlights[0])
    }
  }

  const handleCreateVersions = async () => {
    const selectedVariants = (pkg?.variants || []).filter(v => checkedIds.includes(v.id))
    const targets: HookVariant[] = selectedVariants.length
      ? selectedVariants
      : [{
          id: 'custom',
          angle: activeVariant?.angle || 'contrarian',
          text: headlineValue.replace(/\n/g, ' ').trim() || draft.title,
          recommended_style: draft.title_style,
        }]

    setCreatingProgress({ done: 0, total: targets.length })
    setError('')
    setStatusMsg('')
    let created = 0
    try {
      for (const variant of targets) {
        const angleName = t(ANGLE_LABEL_KEY[variant.angle])
        const nextTitle = `${draft.title.slice(0, 150)} · ${angleName}`
        const draftCopy: Draft = {
          ...draft,
          ...buildOpeningHeadlinePatch(draft, variant.text, variant.recommended_style),
          title: nextTitle,
        }
        await studioApi.duplicate(projectId, draftCopy, nextTitle, draft.language)
        created += 1
        setCreatingProgress({ done: created, total: targets.length })
      }
      onVersionsCreated()
      setStatusMsg(t('studio.hook.createdSuccess', { count: created }))
      trackHookApplied(projectId, {
        hook_angle: targets.length === 1 ? targets[0].angle : 'custom',
        has_lead_in: leadInOn,
        created_versions: created,
        aspect: draft.aspect,
      })
    } catch (e) {
      setError(t(errorText(e)))
    } finally {
      setCreatingProgress(null)
    }
  }

  const checkedCount = checkedIds.length
  const createLabel = creatingProgress
    ? t('studio.hook.creatingProgress', { done: creatingProgress.done, total: creatingProgress.total })
    : checkedCount >= 2
      ? t('studio.hook.createNVersions', { count: checkedCount })
      : t('studio.hook.saveAsNewVersion')

  return (
    <div className="wb-hook">
      <div className="wb-hook__head">
        <div>
          <h4 className="wb-hook__title">{t('studio.hook.title')}</h4>
          <p className="wb-hook__sub">{t('studio.hook.subtitle')}</p>
        </div>
        {pkg && (
          <button
            type="button"
            className="wb-hook__ghost"
            disabled={generating || !!creatingProgress}
            onClick={() => void handleGenerate()}
          >
            <Icon.Refresh size={12} />
            <span>{t('studio.hook.regenerate')}</span>
          </button>
        )}
      </div>

      {/* Block 1: Opening Headline (Visual layer, instant preview + multi-select batch versions) */}
      {generating ? (
        <div className="wb-hook__skeletons" aria-busy="true" aria-label={t('studio.hook.generating')}>
          {[0, 1, 2].map(i => (
            <div key={i} className="wb-hook__skel-row">
              <div className="wb-hook__skel-line is-short" />
              <div className="wb-hook__skel-line" />
            </div>
          ))}
        </div>
      ) : !pkg ? (
        <div className="wb-hook__empty">
          <div className="wb-hook__empty-list">
            <div className="wb-hook__empty-row">
              <b>{t('studio.hook.angleContrarian')}</b>
              <span>{t('studio.hook.angleContrarianDesc')}</span>
            </div>
            <div className="wb-hook__empty-row">
              <b>{t('studio.hook.angleResult')}</b>
              <span>{t('studio.hook.angleResultDesc')}</span>
            </div>
            <div className="wb-hook__empty-row">
              <b>{t('studio.hook.angleQuestion')}</b>
              <span>{t('studio.hook.angleQuestionDesc')}</span>
            </div>
          </div>
          <Btn
            variant="cta"
            loading={generating}
            disabled={generating}
            onClick={() => void handleGenerate()}
          >
            {t('studio.hook.generateCta')}
          </Btn>
          <span className="wb-hook__empty-foot">{t('studio.hook.generateFoot')}</span>
        </div>
      ) : (
        <div className="wb-hook__block">
          <div className="wb-hook__section-head">
            <span>{t('studio.hook.variantsHeading')}</span>
            <span className="wb-hook__hint">{t('studio.hook.variantsMultiHint')}</span>
          </div>

          <div className="wb-hook__group" role="list">
            {pkg.variants.map(variant => {
              const isActive = variant.id === activeId
              const isChecked = checkedIds.includes(variant.id)
              const styleName = titlePresets.find(p => p.value === variant.recommended_style)?.label
              return (
                <div
                  key={variant.id}
                  role="listitem"
                  className={`wb-hook__row${isActive ? ' is-active' : ''}`}
                >
                  <input
                    type="checkbox"
                    className="wb-hook__check"
                    checked={isChecked}
                    aria-label={t('studio.hook.selectVariantAria', { angle: t(ANGLE_LABEL_KEY[variant.angle]) })}
                    onChange={() => toggleChecked(variant.id)}
                  />
                  <button
                    type="button"
                    className="wb-hook__row-btn"
                    onClick={() => applyVariant(variant)}
                  >
                    <span className="wb-hook__row-meta">
                      <span className="wb-hook__angle">{t(ANGLE_LABEL_KEY[variant.angle])}</span>
                      {styleName && <span className="wb-hook__style-note">{t(styleName)}</span>}
                    </span>
                    <span className="wb-hook__headline">{variant.text}</span>
                  </button>
                </div>
              )
            })}
          </div>

          <div className="wb-hook__batch-bar">
            <span className="wb-hook__batch-copy">
              {checkedCount >= 2
                ? t('studio.hook.batchSelectedCopy', { count: checkedCount })
                : t('studio.hook.batchSingleCopy')}
            </span>
            <Btn
              size="sm"
              loading={!!creatingProgress}
              disabled={generating || !!creatingProgress}
              onClick={() => void handleCreateVersions()}
            >
              {createLabel}
            </Btn>
          </div>
        </div>
      )}

      {statusMsg && (
        <div className="wb-hook__status" role="status">
          <Icon.Check size={13} />
          <span>{statusMsg}</span>
        </div>
      )}

      {error && <p className="studio-error" role="alert">{error}</p>}

      {/* Block 2: Highlight Lead-In (Editing layer — completely decoupled, expands only when ON) */}
      <div className="wb-hook__divider-block">
        <div className="wb-hook__switch-row">
          <div className="wb-hook__switch-copy">
            <b>{t('studio.hook.leadInTitle')}</b>
            <span>
              {leadInScene
                ? t('studio.hook.leadInActiveDesc', {
                    start: fmtDuration(leadInScene.start),
                    duration: (leadInScene.end - leadInScene.start).toFixed(1),
                  })
                : t('studio.hook.leadInDesc')}
            </span>
          </div>
          <Switch
            size="small"
            checked={leadInOn}
            disabled={!leadInOn && !highlights.length}
            aria-label={t('studio.hook.leadInTitle')}
            onChange={handleToggleLeadIn}
          />
        </div>

        {leadInOn && (
          highlights.length ? (
            <div className="wb-hook__hl-list" role="radiogroup" aria-label={t('studio.hook.leadInPickAria')}>
              {highlights.map(hl => {
                const selected = !!leadInScene
                  && Math.abs(leadInScene.start - hl.start) < 0.25
                  && Math.abs(leadInScene.end - hl.end) < 0.25
                return (
                  <div key={hl.id} className={`wb-hook__hl-row${selected ? ' is-active' : ''}`}>
                    <button
                      type="button"
                      className="wb-hook__hl-play"
                      title={t('studio.hook.auditionQuote')}
                      onClick={() => onAuditionSource(hl.start)}
                    >
                      ▸ {fmtDuration(hl.start)}
                    </button>
                    <button
                      type="button"
                      role="radio"
                      aria-checked={selected}
                      className="wb-hook__hl-pick"
                      onClick={() => applyHighlight(hl)}
                    >
                      <span className="wb-hook__hl-quote">“{hl.quote}”</span>
                      <span className="wb-hook__hl-dur">{hl.duration.toFixed(1)}s</span>
                    </button>
                  </div>
                )
              })}
            </div>
          ) : (
            <p className="wb-hook__muted-note">{t('studio.hook.leadInNoCues')}</p>
          )
        )}
      </div>

      {/* Block 3: Fine Opening Text & Style (collapsible so comparison view stays airy) */}
      <div className="wb-hook__divider-block">
        <button
          type="button"
          className="wb-hook__disclosure"
          aria-expanded={styleOpen}
          onClick={() => setStyleOpen(v => !v)}
        >
          <b>{t('studio.hook.styleDisclosure')}</b>
          <span>
            {t(activeStyleLabel)} · {styleOpen ? t('studio.hook.collapse') : t('studio.hook.expand')}
          </span>
        </button>

        {styleOpen && (
          <div className="wb-hook__style-body">
            <textarea
              className="ac-input ac-textarea"
              style={{ minHeight: 54 }}
              aria-label={t('片头标题文字')}
              maxLength={120}
              value={headlineValue}
              placeholder={t('studio.hook.manualPlaceholder')}
              onChange={e => patch(buildOpeningHeadlinePatch(draft, e.target.value), 'hook')}
            />

            {!draft.packaging && (
              <>
                <div className="wb-hook__style-grid" role="radiogroup" aria-label={t('片头样式')}>
                  {STYLE_CHIPS.map(chip => (
                    <button
                      key={chip.value}
                      type="button"
                      role="radio"
                      aria-checked={activeStyle === chip.value}
                      className={`wb-hook__style-chip${activeStyle === chip.value ? ' is-active' : ''}`}
                      onClick={() => patch({
                        title_style: chip.value,
                        title_template_version: isArtworkStyle(chip.value) ? 6 : 1,
                        title_accent: null,
                      })}
                    >
                      {chip.dot && <i style={{ background: chip.dot }} aria-hidden />}
                      <span>{t(chip.label)}</span>
                    </button>
                  ))}
                </div>

                {isArtworkStyle(activeStyle) && (
                  <div className="wb-hook__sliders">
                    <label className="wb-hook__slider-row">
                      <span>{t('文字大小')}</span>
                      <input
                        type="range"
                        aria-label={t('文字大小')}
                        min=".75"
                        max="1.2"
                        step=".05"
                        value={draft.title_scale ?? 1}
                        onChange={e => patch({ title_scale: Number(e.target.value) }, 'title_scale')}
                      />
                      <span className="ac-mono">{(draft.title_scale ?? 1).toFixed(2)}×</span>
                    </label>
                    <label className="wb-hook__slider-row">
                      <span>{t('文字位置')}</span>
                      <input
                        type="range"
                        aria-label={t('文字位置')}
                        min=".06"
                        max=".70"
                        step=".01"
                        value={draft.title_y ?? 0.12}
                        onChange={e => patch({ title_y: Number(e.target.value) }, 'title_y')}
                      />
                      <span className="ac-mono">{Math.round((draft.title_y ?? 0.12) * 100)}%</span>
                    </label>
                  </div>
                )}
              </>
            )}
          </div>
        )}
      </div>
    </div>
  )
}
