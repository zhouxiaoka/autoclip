import { useEffect, useRef, useState } from 'react'
import { Dialog } from '../../ui'
import { getLocale, t } from '../../i18n'
import {
  trackTemplateCloneCompleted,
  trackTemplateCloneRefined,
  trackTemplateCloneSaved,
  trackTemplateCloneStarted,
} from '../../analytics/studio'
import {
  editTemplateCopy,
  resolveLocalizedCopy,
  useTemplateCatalog,
  fetchCloneReadiness,
  getTemplateCloneJob,
  refineTemplateClone,
  resolveTemplateAssetUrl,
  revertTemplateClone,
  saveTemplateClone,
  startTemplateClone,
  type CloneJobState,
} from './templateCatalogClient'
import './TemplateCloneModal.css'

const SWATCHES = ['#FFE548', '#34D399', '#2D6BFF', '#FF4D4F'] as const

type Props = {
  open: boolean
  previewFile?: File | null
  onClose: () => void
  onSaved: (templateId: string) => void
}

export default function TemplateCloneModal({ open, previewFile, onClose, onSaved }: Props) {
  const editable = useTemplateCatalog().installed.filter(item => item.editable)
  const [sourceId, setSourceId] = useState('')
  const copyId = editable.some(item => item.id === sourceId) ? sourceId : editable[0]?.id
  const copying = useRef(false)
  const request = useRef(0)
  const [referenceUrl, setReferenceUrl] = useState('')
  const [file, setFile] = useState<File | null>(null)
  const [useOwnPreview, setUseOwnPreview] = useState(true)
  const [promptHint, setPromptHint] = useState('')
  const [depthMode, setDepthMode] = useState<'auto' | 'on' | 'off'>('auto')
  const [readiness, setReadiness] = useState<{ vision_capable: boolean; model: string }>({ vision_capable: false, model: '' })

  const [job, setJob] = useState<CloneJobState | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [previewLang, setPreviewLang] = useState<'zh' | 'en'>('zh')
  const [comparingRef, setComparingRef] = useState(false)
  const [instruction, setInstruction] = useState('')
  const [nameZh, setNameZh] = useState('')
  const [nameEn, setNameEn] = useState('')
  const fileInputRef = useRef<HTMLInputElement | null>(null)
  const recoveryFileInputRef = useRef<HTMLInputElement | null>(null)
  const startedAtRef = useRef<number>(0)
  const sourceKindRef = useRef<'file' | 'link' | 'none'>('none')

  const cloneFailureStage = (step?: string) => (
    step === 'extract' ? 'ingest' : step === 'analyze' ? 'vision' : step === 'render' ? 'render' : 'other'
  )

  useEffect(() => {
    if (!open) return
    void fetchCloneReadiness().then(setReadiness)
  }, [open])

  useEffect(() => {
    if (!open || !job || job.status !== 'running') return
    const epoch = request.current
    let polling = false
    const timer = window.setInterval(async () => {
      if (polling) return
      polling = true
      try {
        const next = await getTemplateCloneJob(job.job_id)
        if (epoch !== request.current) return
        setJob(next)
        if (next.status === 'ready' && next.blueprint) {
          setNameZh(next.blueprint.name_zh || '')
          setNameEn(next.blueprint.name_en || '')
          if (!copying.current) trackTemplateCloneCompleted({
            outcome: 'success',
            source_kind: next.source_kind || sourceKindRef.current,
            step: next.step,
            duration_ms: startedAtRef.current ? Math.max(0, Date.now() - startedAtRef.current) : undefined,
          })
        } else if (next.status === 'failed') {
          setError(next.error || t('editing_style.clone.failed'))
          if (!copying.current) trackTemplateCloneCompleted({
            outcome: 'error',
            source_kind: next.source_kind || sourceKindRef.current,
            step: next.step,
            failure_stage: cloneFailureStage(next.step),
            error_code: next.error_code || undefined,
            clone_error_code: next.clone_error_code || undefined,
            duration_ms: startedAtRef.current ? Math.max(0, Date.now() - startedAtRef.current) : undefined,
          })
        }
      } catch (err) {
        if (epoch === request.current) setError(err instanceof Error ? err.message : t('editing_style.clone.failed'))
      } finally {
        polling = false
      }
    }, 1200)
    return () => window.clearInterval(timer)
  }, [open, job])

  const resetAll = () => {
    request.current++
    copying.current = false
    setJob(null)
    setError(null)
    setBusy(false)
    setInstruction('')
    setComparingRef(false)
  }

  const handleClose = () => {
    resetAll()
    onClose()
  }

  const handleEditCopy = async () => {
    if (!copyId) return
    const epoch = ++request.current
    copying.current = true
    setBusy(true)
    setError(null)
    try {
      const copy = await editTemplateCopy(copyId)
      if (epoch !== request.current) return
      setJob(copy)
      setNameZh(copy.blueprint?.name_zh || '')
      setNameEn(copy.blueprint?.name_en || '')
      if (copy.status === 'failed') setError(copy.error || t('editing_style.clone.failed'))
    } catch (err) {
      if (epoch === request.current) setError(err instanceof Error ? err.message : t('editing_style.clone.failed'))
    } finally {
      if (epoch === request.current) setBusy(false)
    }
  }

  const handleStart = async (overrideFile?: File | null) => {
    const activeFile = overrideFile !== undefined ? overrideFile : file
    const activeUrl = overrideFile ? '' : referenceUrl.trim()
    copying.current = false
    if (!activeUrl && !activeFile && !promptHint.trim()) {
      setError(t('editing_style.clone.input_required'))
      return
    }
    if (overrideFile) {
      setFile(overrideFile)
      setReferenceUrl('')
    }
    setBusy(true)
    setError(null)
    const epoch = ++request.current
    startedAtRef.current = Date.now()
    const sourceKind = activeFile ? 'file' : activeUrl ? 'link' : 'none'
    sourceKindRef.current = sourceKind
    trackTemplateCloneStarted({ source_kind: sourceKind })
    try {
      const started = await startTemplateClone({
        referenceUrl: activeUrl,
        file: activeFile,
        previewFile: useOwnPreview ? previewFile : null,
        promptHint: promptHint.trim(),
        depthMode,
      })
      if (request.current !== epoch) return
      setJob(started)
      if (started.status === 'ready' && started.blueprint) {
        setNameZh(started.blueprint.name_zh || '')
        setNameEn(started.blueprint.name_en || '')
        trackTemplateCloneCompleted({
          outcome: 'success',
          source_kind: started.source_kind || sourceKind,
          step: started.step,
          duration_ms: Math.max(0, Date.now() - startedAtRef.current),
        })
      } else if (started.status === 'failed') {
        setError(started.error || t('editing_style.clone.failed'))
        trackTemplateCloneCompleted({
          outcome: 'error',
          source_kind: started.source_kind || sourceKind,
          step: started.step,
          failure_stage: cloneFailureStage(started.step),
          error_code: started.error_code || undefined,
          clone_error_code: started.clone_error_code || undefined,
          duration_ms: Math.max(0, Date.now() - startedAtRef.current),
        })
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : t('editing_style.clone.failed'))
      trackTemplateCloneCompleted({
        outcome: 'error',
        source_kind: sourceKind,
        step: 'extract',
        failure_stage: 'ingest',
        error_code: 'unexpected',
        clone_error_code: 'unexpected',
        duration_ms: Math.max(0, Date.now() - startedAtRef.current),
      })
    } finally {
      setBusy(false)
    }
  }

  const handleRefine = async (opts: { variableOverrides?: Record<string, unknown>; instruction?: string }) => {
    if (!job) return
    setBusy(true)
    setError(null)
    try {
      const updated = await refineTemplateClone(job.job_id, opts)
      setJob(updated)
      if (!copying.current) trackTemplateCloneRefined({ trigger: opts.instruction ? 'manual' : 'select' })
      if (updated.blueprint) {
        setNameZh(updated.blueprint.name_zh || nameZh)
        setNameEn(updated.blueprint.name_en || nameEn)
      }
      if (opts.instruction) setInstruction('')
    } catch (err) {
      setError(err instanceof Error ? err.message : t('editing_style.clone.failed'))
    } finally {
      setBusy(false)
    }
  }

  const handleRevert = async () => {
    if (!job || !job.can_undo) return
    setBusy(true)
    setError(null)
    try {
      const prev = await revertTemplateClone(job.job_id)
      setJob(prev)
    } catch (err) {
      setError(err instanceof Error ? err.message : t('editing_style.clone.failed'))
    } finally {
      setBusy(false)
    }
  }

  const handleSave = async () => {
    if (!job) return
    setBusy(true)
    setError(null)
    try {
      const saved = await saveTemplateClone(job.job_id, { nameZh: nameZh.trim(), nameEn: nameEn.trim() })
      if (!copying.current) trackTemplateCloneSaved({ template: saved.installed })
      resetAll()
      onSaved(saved.installed)
    } catch (err) {
      setError(err instanceof Error ? err.message : t('editing_style.clone.failed'))
      setBusy(false)
    }
  }

  const stepNum = !job ? 1 : job.status === 'ready' ? 3 : 2
  const bp = job?.blueprint
  const activeVideoUrl = resolveTemplateAssetUrl(previewLang === 'en' ? (job?.preview_en_url || job?.preview_zh_url) : job?.preview_zh_url)
  const refFrameUrl = job?.frames?.[0] ? resolveTemplateAssetUrl(job.frames[0]) : null
  const isLinkDownloadFailure = Boolean(
    error && (
      job?.clone_error_code === 'download_failed'
      || job?.error_code === 'source_blocked'
      || ((job?.source_kind || sourceKindRef.current) === 'link' && job?.step === 'extract')
    ),
  )
  const isDiskFullFailure = Boolean(
    error && (job?.error_code === 'disk' || job?.clone_error_code === 'disk_full'),
  )

  const handleRecoveryFilePicked = (picked: File | null | undefined) => {
    if (!picked) return
    void handleStart(picked)
  }

  const renderErrorCard = (marginTop = 0) => {
    if (!error) return null
    if (isLinkDownloadFailure) {
      return (
        <div
          className="ac-clone-recovery-card"
          style={marginTop ? { marginTop } : undefined}
          onDragOver={e => {
            e.preventDefault()
          }}
          onDrop={e => {
            e.preventDefault()
            const dropped = e.dataTransfer?.files?.[0]
            if (dropped) handleRecoveryFilePicked(dropped)
          }}
        >
          <div className="ac-clone-recovery-msg">{error}</div>
          <div className="ac-clone-recovery-hint">{t('editing_style.clone.link_fallback_hint')}</div>
          <div className="ac-clone-recovery-actions">
            <input
              ref={recoveryFileInputRef}
              type="file"
              accept="video/mp4,video/quicktime,video/webm"
              style={{ display: 'none' }}
              onChange={e => {
                const picked = e.target.files?.[0]
                e.target.value = ''
                handleRecoveryFilePicked(picked)
              }}
            />
            <button
              type="button"
              className="ac-clone-recovery-cta"
              disabled={busy}
              onClick={() => recoveryFileInputRef.current?.click()}
            >
              {t('editing_style.clone.pick_local_fallback')}
            </button>
          </div>
        </div>
      )
    }
    return (
      <div className="ac-clone-err" style={marginTop ? { marginTop } : undefined}>
        <div>{error}</div>
        {isDiskFullFailure ? (
          <div className="ac-clone-recovery-hint" style={{ marginTop: 6 }}>
            {t('editing_style.clone.disk_full_hint')}
          </div>
        ) : null}
      </div>
    )
  }

  const stepTitle = stepNum === 1
    ? t('editing_style.clone.title')
    : stepNum === 2
      ? t('editing_style.clone.generating')
      : t('editing_style.clone.preview_title')

  return (
    <Dialog
      open={open}
      onClose={handleClose}
      title={(
        <span className="ac-clone-title-row">
          {stepTitle}
          <span className="ac-beta-pill">Beta</span>
        </span>
      )}
      className="ac-clone-modal"
    >
      <div className="ac-clone-head">
        <div className="ac-clone-head-l">
          <span className="ac-clone-step">{stepNum} / 3</span>
        </div>
        <button type="button" className="ac-clone-close" aria-label="Close" onClick={handleClose}>×</button>
      </div>

      <div key={`clone-step-${stepNum}`} className="ac-clone-step-stage">
      {stepNum === 1 ? (
        <>
          <div className="ac-clone-body">
            {copyId && (
              <div className="ac-clone-url-row">
                <select className="ac-clone-input" value={copyId} disabled={busy}
                  aria-label={t('editing_style.clone.edit_copy')} onChange={event => setSourceId(event.target.value)}>
                  {editable.map(item => (
                    <option value={item.id} key={item.id}>{resolveLocalizedCopy(item.name, getLocale(), item.id)}</option>
                  ))}
                </select>
                <button type="button" className="ac-clone-pill" disabled={busy} onClick={() => void handleEditCopy()}>
                  {t('editing_style.clone.edit_copy')}
                </button>
              </div>
            )}
            <div className="ac-clone-drop">
              <h4>{t('editing_style.clone.drop_title')}</h4>
              <div className="ac-clone-url-row">
                <input
                  className="ac-clone-input"
                  value={referenceUrl}
                  onChange={e => setReferenceUrl(e.target.value)}
                  placeholder="https://..."
                />
                <input
                  ref={fileInputRef}
                  type="file"
                  accept="video/mp4,video/quicktime,video/webm"
                  style={{ display: 'none' }}
                  onChange={e => setFile(e.target.files?.[0] || null)}
                />
                <button type="button" className="ac-clone-pill" onClick={() => fileInputRef.current?.click()}>
                  {file ? file.name.slice(0, 14) : t('editing_style.clone.pick_file')}
                </button>
              </div>
              <div className="ac-clone-sub">{t('editing_style.clone.platforms')}</div>
            </div>

            <div className="ac-clone-opts">
              <div className="ac-clone-inline">
                <span>{t('editing_style.clone.depth')}</span>
                <div className="ac-clone-seg">
                  {(['auto', 'on', 'off'] as const).map(mode => (
                    <button key={mode} type="button" className={depthMode === mode ? 'is-on' : ''} onClick={() => setDepthMode(mode)}>
                      {t(`editing_style.clone.depth_${mode}`)}
                    </button>
                  ))}
                </div>
              </div>
              {previewFile ? (
                <div className="ac-clone-inline">
                  <span>{t('editing_style.clone.use_own_video')}</span>
                  <button
                    type="button"
                    className={`ac-clone-toggle${useOwnPreview ? ' is-on' : ''}`}
                    onClick={() => setUseOwnPreview(v => !v)}
                  />
                </div>
              ) : null}
              <input
                className="ac-clone-input"
                value={promptHint}
                onChange={e => setPromptHint(e.target.value)}
                placeholder={t('editing_style.clone.hint_placeholder')}
              />
            </div>

            {renderErrorCard()}
          </div>

          <div className="ac-clone-foot">
            <span className={`ac-clone-status${readiness.vision_capable ? '' : ' is-warn'}`}>
              <i aria-hidden="true" />
              {readiness.vision_capable
                ? `${readiness.model || 'Vision'} · ${t('editing_style.clone.ready')}`
                : t('editing_style.clone.text_only_hint')}
            </span>
            <div style={{ display: 'flex', gap: 8 }}>
              <button type="button" className="ac-clone-pill" onClick={handleClose}>{t('editing_style.clone.cancel')}</button>
              <button type="button" className="ac-clone-pill is-primary" disabled={busy} onClick={() => void handleStart()}>
                {t('editing_style.clone.start')}
              </button>
            </div>
          </div>
        </>
      ) : null}

      {stepNum === 2 && job ? (
        <div className="ac-clone-split">
          <div className="ac-clone-stage">
            <div className="ac-clone-frames">
              {(job.frames.length ? job.frames : Array.from({ length: 6 }, () => '')).map((src, i) => (
                <div key={i} className="ac-clone-frame">
                  {src ? <img src={resolveTemplateAssetUrl(src) || ''} alt="" /> : null}
                </div>
              ))}
            </div>
          </div>
          <div className="ac-clone-right">
            <div>
              <ol className="ac-clone-prog">
                <li>
                  <span className={`ac-clone-dot ${job.step === 'extract' ? 'is-active' : 'is-done'}`}>
                    {job.step === 'extract' ? '1' : '✓'}
                  </span>
                  <span>{t('editing_style.clone.step_extract')}</span>
                </li>
                <li>
                  <span className={`ac-clone-dot ${job.step === 'analyze' ? 'is-active' : job.step === 'render' ? 'is-done' : ''}`}>
                    {job.step === 'render' ? '✓' : '2'}
                  </span>
                  <span>{t('editing_style.clone.step_analyze')}</span>
                </li>
                <li>
                  <span className={`ac-clone-dot ${job.step === 'render' ? 'is-active' : ''}`}>3</span>
                  <span>{t('editing_style.clone.step_render')}</span>
                </li>
              </ol>
              {renderErrorCard(14)}
            </div>
            <div className="ac-clone-save-bar">
              <span />
              <button type="button" className="ac-clone-pill" onClick={resetAll}>{t('editing_style.clone.cancel')}</button>
            </div>
          </div>
        </div>
      ) : null}

      {stepNum === 3 && job && bp ? (
        <div className="ac-clone-split">
          <div className="ac-clone-stage">
            <div className="ac-clone-phone">
              {comparingRef && refFrameUrl ? (
                <img src={refFrameUrl} alt="" />
              ) : activeVideoUrl ? (
                <video key={activeVideoUrl} src={activeVideoUrl} autoPlay loop muted playsInline />
              ) : null}
            </div>
            <div className="ac-clone-stage-bar">
              <div className="ac-clone-stage-seg">
                <button type="button" className={previewLang === 'zh' ? 'is-on' : ''} onClick={() => setPreviewLang('zh')}>{t('editing_style.clone.lang_zh')}</button>
                <button type="button" className={previewLang === 'en' ? 'is-on' : ''} onClick={() => setPreviewLang('en')}>EN</button>
              </div>
              {refFrameUrl ? (
                <button
                  type="button"
                  className="ac-clone-stage-btn"
                  onMouseDown={() => setComparingRef(true)}
                  onMouseUp={() => setComparingRef(false)}
                  onMouseLeave={() => setComparingRef(false)}
                >
                  {t('editing_style.clone.compare')}
                </button>
              ) : null}
            </div>
          </div>

          <div className="ac-clone-right">
            <div style={{ display: 'flex', flexDirection: 'column', gap: 18 }}>
              {job.extraction_mode === 'visual_rule_fallback' ? (
                <div className="ac-clone-fallback-note" role="status">
                  {t('editing_style.clone.visual_rule_fallback_note')}
                </div>
              ) : null}
              <div>
                <div className="ac-clone-sec-row"><span className="ac-clone-sec-lbl">{t('editing_style.clone.style_vars')}</span></div>
                <div className="ac-clone-vars">
                  {bp.emoji_position && bp.emoji_position !== 'none' && (
                    <div className="ac-clone-var-cell">
                      <span>{t('editing_style.clone.auto_emoji')}</span>
                      <button type="button" role="switch" aria-label={t('editing_style.clone.auto_emoji')}
                        aria-checked={bp.emoji_policy === 'auto'}
                        className={`ac-clone-toggle${bp.emoji_policy === 'auto' ? ' is-on' : ''}`}
                        disabled={busy} onClick={() => void handleRefine({
                          variableOverrides: { emoji_policy: bp.emoji_policy === 'auto' ? 'explicit' : 'auto' },
                        })} />
                    </div>
                  )}
                  <div className="ac-clone-var-cell">
                    <span>{t('editing_style.clone.accent')}</span>
                    <div className="ac-clone-swatches">
                      {SWATCHES.map(hex => (
                        <button
                          key={hex}
                          type="button"
                          className={`ac-clone-sw${bp.accent_color.toUpperCase() === hex ? ' is-on' : ''}`}
                          style={{ background: hex }}
                          disabled={busy}
                          onClick={() => void handleRefine({ variableOverrides: { accent_color: hex } })}
                        />
                      ))}
                    </div>
                  </div>
                  <div className="ac-clone-var-cell">
                    <span>{t('editing_style.clone.font_size')}</span>
                    <div className="ac-clone-seg">
                      {(['S', 'M', 'L'] as const).map(sz => (
                        <button
                          key={sz}
                          type="button"
                          className={bp.font_scale === sz ? 'is-on' : ''}
                          disabled={busy}
                          onClick={() => void handleRefine({ variableOverrides: { font_scale: sz } })}
                        >
                          {sz}
                        </button>
                      ))}
                    </div>
                  </div>
                  <div className="ac-clone-var-cell">
                    <span>{t('editing_style.clone.depth')}</span>
                    <button
                      type="button"
                      className={`ac-clone-toggle${bp.depth_enabled ? ' is-on' : ''}`}
                      disabled={busy}
                      onClick={() => void handleRefine({ variableOverrides: { depth_enabled: !bp.depth_enabled } })}
                    />
                  </div>
                  <div className="ac-clone-var-cell">
                    <span>{t('editing_style.clone.grain')}</span>
                    <button
                      type="button"
                      className={`ac-clone-toggle${bp.grain_enabled ? ' is-on' : ''}`}
                      disabled={busy}
                      onClick={() => void handleRefine({ variableOverrides: { grain_enabled: !bp.grain_enabled } })}
                    />
                  </div>
                </div>
              </div>

              <div>
                <div className="ac-clone-sec-row">
                  <span className="ac-clone-sec-lbl">{t('editing_style.clone.refine')}</span>
                  {job.can_undo ? (
                    <button type="button" className="ac-clone-pill" style={{ height: 24, padding: '0 10px', fontSize: 11.5 }} disabled={busy} onClick={() => void handleRevert()}>
                      ↩ {t('editing_style.clone.undo')}
                    </button>
                  ) : null}
                </div>
                <div style={{ display: 'flex', gap: 8 }}>
                  <input
                    className="ac-clone-input"
                    value={instruction}
                    onChange={e => setInstruction(e.target.value)}
                    placeholder={t('editing_style.clone.refine_placeholder')}
                    onKeyDown={e => { if (e.key === 'Enter' && instruction.trim()) void handleRefine({ instruction }) }}
                  />
                  <button type="button" className="ac-clone-pill" disabled={busy || !instruction.trim()} onClick={() => void handleRefine({ instruction })}>
                    {t('editing_style.clone.apply')}
                  </button>
                </div>
              </div>

              <div>
                <div className="ac-clone-sec-row"><span className="ac-clone-sec-lbl">{t('editing_style.clone.name')}</span></div>
                <div className="ac-clone-row2">
                  <input className="ac-clone-input" value={nameZh} onChange={e => setNameZh(e.target.value)} placeholder={t('editing_style.clone.name_zh_ph')} />
                  <input className="ac-clone-input" value={nameEn} onChange={e => setNameEn(e.target.value)} placeholder="English Name" />
                </div>
              </div>

              {renderErrorCard()}
            </div>

            <div className="ac-clone-save-bar">
              <button type="button" className="ac-clone-pill" disabled={busy} onClick={resetAll}>{t('editing_style.clone.redo')}</button>
              <button type="button" className="ac-clone-pill is-primary" disabled={busy} onClick={() => void handleSave()}>
                {t('editing_style.clone.save_use')}
              </button>
            </div>
          </div>
        </div>
      ) : null}
      </div>
    </Dialog>
  )
}
