import { useCallback, useEffect, useRef, useState } from 'react'
import { acToast } from '../../ui/toast'
import { t } from '../../i18n'
import { coverApi, type CoverDesign } from '../../publish/coverApi'
import api from '../../services/api'
import { Btn, Dialog, Segmented, fmtDuration } from '../../ui'
import { exportCoverSlot, studioApi } from './api'
import { isDesktopDownload, saveLocalFile } from './nativeDownload'
import type { OutputVariant, RenderJob } from './types'

const ZoomSvg = () => (
  <svg width="13" height="13" viewBox="0 0 16 16" fill="none" aria-hidden="true">
    <circle cx="7.2" cy="7.2" r="4.7" stroke="currentColor" strokeWidth="1.4" />
    <path d="M10.8 10.8L14 14M7.2 5.2v4M5.2 7.2h4" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" />
  </svg>
)

const DownloadSvg = () => (
  <svg width="13" height="13" viewBox="0 0 16 16" fill="none" aria-hidden="true">
    <path d="M8 2.5v7.5m0 0L5.2 7.2M8 10l2.8-2.8M3 12.8h10" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" strokeLinejoin="round" />
  </svg>
)

const COVER_RECIPES: readonly [CoverDesign['recipe'], string][] = [
  ['auto', '自动'],
  ['photo_focus', '原帧排版'],
  ['culture_editorial', '文化访谈'],
  ['tech_question', '观点提问'],
  ['bold_statement', '鲜明态度'],
]

type Props = {
  projectId: string; job: RenderJob; variant?: OutputVariant
  coverStamp?: number; currentTime?: number; onCoverChanged?: () => void
}

export function coverWarningMessage(
  warning?: string | null,
  cfg?: { enabled?: boolean; configured?: boolean; allow_send_frame?: boolean } | null,
): string {
  if (!warning) {
    return cfg?.enabled && cfg?.configured && cfg.allow_send_frame === false
      ? t('已关闭上传参考帧，当前使用本地排版封面')
      : ''
  }
  if (warning === 'frame_sending_disabled') return t('已关闭上传参考帧，当前使用本地排版封面')
  if (warning === 'needs_source_validation') return t('当前是截帧封面')
  if (warning === 'text_unavailable' || warning === 'text_mismatch') return t('生图标题校对未通过，已改成本地排版')
  if (
    warning === 'cover_photo_degraded' ||
    warning === 'cover_layout_changed' ||
    warning === 'subject_changed' ||
    warning === 'fidelity_unavailable'
  ) {
    return t(warning)
  }
  return t('生图失败，已改成本地排版或截帧')
}

export function coverStatusMessages(
  warning?: string | null,
  cfg?: { enabled?: boolean; configured?: boolean; allow_send_frame?: boolean } | null,
): string[] {
  const primary = coverWarningMessage(warning, cfg)
  const messages = primary ? [primary] : []
  const optOut = cfg?.enabled && cfg?.configured && cfg.allow_send_frame === false
    ? t('已关闭上传参考帧，当前使用本地排版封面')
    : ''
  if (optOut && warning === 'needs_source_validation' && !messages.includes(optOut)) {
    messages.push(optOut)
  }
  return messages
}

export function resolvedCoverTitle(headline: string | null, savedTitle: string, jobTitle?: string): string | undefined {
  const raw = headline === null ? (savedTitle || jobTitle || '') : headline
  return raw.trim() || undefined
}

/** Visual Cover Image Generator: preview + lightbox, mode (排版 / AI 生成), visual frame thumbnails, title, and style. */
export default function ExportCover({ projectId, job, variant, coverStamp = 0, currentTime, onCoverChanged }: Props) {
  const clip = `studio-${job.job_id}`
  const platform = exportCoverSlot(job)
  const [version, setVersion] = useState(coverStamp)
  const [failedUrl, setFailedUrl] = useState('')
  const [loadedUrl, setLoadedUrl] = useState('')
  const [task, setTask] = useState<{ id: string; variantId?: string } | null>(null)
  const [missingVariantFile, setMissingVariantFile] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [headline, setHeadline] = useState<string | null>(null)
  const [savedTitle, setSavedTitle] = useState('')
  const [askReference, setAskReference] = useState(false)
  const [referenceOnce, setReferenceOnce] = useState(false)
  const [design, setDesign] = useState<CoverDesign>({ mode: 'crop_grade_text_only', recipe: 'auto' })
  const [times, setTimes] = useState<number[]>([])
  const [frameLocked, setFrameLocked] = useState(false)
  const [warning, setWarning] = useState('')
  const [statusNotices, setStatusNotices] = useState<string[]>([])
  const [lightboxOpen, setLightboxOpen] = useState(false)
  const variantId = variant?.id
  useEffect(() => {
    let active = true
    const current = variantId ? studioApi.variantCoverDesign(projectId, variantId) : coverApi.get(projectId, clip, platform)
    void Promise.all([current.catch(() => null), coverApi.getConfig().catch(() => null)]).then(([view, cfg]) => {
      if (!active) return
      setSavedTitle(view?.headline || view?.title || '')
      setDesign(view?.options || { mode: cfg?.design_mode || 'crop_grade_text_only', recipe: 'auto' })
      setTimes(view?.candidate_times || [])
      setFrameLocked(!!view?.frame_locked)
      setWarning(coverWarningMessage(view?.warning, cfg))
      setStatusNotices(coverStatusMessages(view?.warning, cfg))
      setAskReference(!!cfg?.enabled && cfg.configured && !cfg.allow_send_frame)
      setReferenceOnce(false)
    })
    return () => { active = false }
  }, [projectId, clip, platform, variantId, version])
  const mounted = useRef(false)
  useEffect(() => {
    mounted.current = true
    return () => { mounted.current = false }
  }, [])
  const variantPath = variant && !missingVariantFile
    ? `/studio/${projectId}/output-variants/${variant.id}/cover` : ''
  const path = variantPath || `/publish/covers/${projectId}/clips/${clip}/file?platform=${platform}`
  const url = `${api.defaults.baseURL}${path}${path.includes('?') ? '&' : '?'}v=${variant?.cover || ''}-${version}`
  const pending = job.cover_pending || busy || !!task || ['queued', 'running'].includes(variant?.cover_job?.status || '')
  const missing = failedUrl === url

  useEffect(() => {
    if (!task) return
    let closed = false
    let timer: number
    const check = async () => {
      try {
        const state = task.variantId ? await studioApi.variantCoverJob(projectId, task.variantId) : await coverApi.job(task.id)
        if (closed) return
        if (state.status === 'queued' || state.status === 'running') {
          timer = window.setTimeout(check, 1200)
          return
        }
        if (state.status === 'completed') {
          if (task.variantId) {
            setMissingVariantFile(false)
          }
          onCoverChanged?.()
          setVersion(v => v + 1)
        }
        else setError(state.error || t('封面生成失败，请重试'))
      } catch {
        if (closed) return
        setError(t('封面生成失败，请重试'))
      }
      setTask(null)
    }
    void check()
    return () => { closed = true; window.clearTimeout(timer) }
  }, [projectId, task, onCoverChanged])

  const generate = async () => {
    setBusy(true)
    setError('')
    const title = resolvedCoverTitle(headline, savedTitle, job.title)
    try {
      if (variant) {
        const result = await studioApi.redesignVariantCover(projectId, variant.id, { design, title, allow_reference_once: referenceOnce })
        if (!mounted.current) return
        setReferenceOnce(false)
        setTask({ id: result.job_id, variantId: variant.id })
        return
      }
      const result = await coverApi.start(projectId, clip, { platform, design, title, allow_reference_once: referenceOnce })
      if (!mounted.current) return
      setReferenceOnce(false)
      if ('job_id' in result) setTask({ id: result.job_id })
      else if (result.ok) { setVersion(v => v + 1); onCoverChanged?.() }
      else setError(t('封面生成失败，请重试'))
    } catch {
      if (mounted.current) setError(t('封面生成失败，请重试'))
    } finally { if (mounted.current) setBusy(false) }
  }
  const notices = statusNotices.length > 0 ? statusNotices : (warning ? [warning] : [])
  const hasImage = !pending && !missing && loadedUrl === url
  const handleDownloadClick = (event: React.MouseEvent<HTMLAnchorElement>) => {
    if (!isDesktopDownload()) return
    event.preventDefault()
    void saveLocalFile(path).then(() => acToast.success(t('封面已保存')), () => acToast.error(t('下载失败，请稍后重试')))
  }
  const roundedCurrent = typeof currentTime === 'number' && Number.isFinite(currentTime) && currentTime >= 0
    ? Math.round(currentTime * 10) / 10
    : null
  const frameOptions: { at: number; label: string; isCurrent?: boolean }[] = []
  const seenAt = new Set<string>()
  if (roundedCurrent !== null) {
    seenAt.add(roundedCurrent.toFixed(1))
    frameOptions.push({ at: roundedCurrent, label: t('当前画面'), isCurrent: true })
  }
  for (const at of times) {
    const key = (Math.round(at * 10) / 10).toFixed(1)
    if (seenAt.has(key)) continue
    seenAt.add(key)
    frameOptions.push({ at, label: fmtDuration(at) })
  }

  return <section className="studio-cover-panel" aria-label={t('封面')}>
    <div className="studio-cover-stage">
      {pending ? (
        <div className="studio-cover-placeholder" role="status">
          <span className="spin" />
          <span>{t('正在生成封面')}</span>
        </div>
      ) : missing ? (
        <div className="studio-cover-placeholder">
          <span>{t('封面')}</span>
        </div>
      ) : (
        <button
          type="button"
          className="studio-cover-stage-btn"
          aria-label={t('查看大图')}
          title={t('查看大图')}
          onClick={() => { if (hasImage) setLightboxOpen(true) }}
        >
          <img
            src={url}
            alt={t('封面')}
            onLoad={() => setLoadedUrl(url)}
            onError={() => { if (variantPath) setMissingVariantFile(true); else setFailedUrl(url) }}
          />
          {hasImage && (
            <span className="studio-cover-zoom-pill">
              <ZoomSvg />
              <span>{t('查看大图')}</span>
            </span>
          )}
        </button>
      )}
    </div>

    {!pending && notices.length > 0 && (
      <div className="studio-cover-notices">
        {notices.map(note => (
          <p key={note} role="status" className="studio-cover-notice">{note}</p>
        ))}
      </div>
    )}

    {!pending && (
      <div className="studio-cover-form">
        <div className="studio-cover-field studio-cover-field--row">
          <span className="studio-cover-field-label">{t('生成模式')}</span>
          <Segmented
            size="sm"
            ariaLabel={t('生成模式')}
            value={design.mode}
            options={[
              { value: 'crop_grade_text_only', label: t('排版') },
              { value: 'editorial_edit', label: t('AI 生成') },
            ]}
            onChange={value => setDesign({ ...design, mode: value as CoverDesign['mode'] })}
          />
        </div>

        {askReference && design.mode === 'editorial_edit' && (
          <label className="studio-cover-check">
            <input type="checkbox" checked={referenceOnce} onChange={e => setReferenceOnce(e.target.checked)} />
            <span>{t('仅本次将所选视频帧发送给封面模型')}</span>
          </label>
        )}

        <div className="studio-cover-field">
          <span className="studio-cover-field-label">{t('封面标题')}</span>
          <input
            className="ac-input"
            aria-label={t('封面标题')}
            value={headline ?? savedTitle}
            placeholder={job.title}
            maxLength={100}
            onChange={e => setHeadline(e.target.value)}
          />
        </div>

        {!frameLocked && frameOptions.length > 0 && (
          <div className="studio-cover-field">
            <span className="studio-cover-field-label">{t('选择参考画面')}</span>
            <div className="studio-cover-frame-grid" role="radiogroup" aria-label={t('选择参考画面')}>
              {frameOptions.map(opt => {
                const selected = design.frame_time !== undefined && Math.abs(design.frame_time - opt.at) < 0.06
                return (
                  <button
                    key={`${opt.isCurrent ? 'cur' : 'cand'}-${opt.at.toFixed(1)}`}
                    type="button"
                    role="radio"
                    aria-checked={selected}
                    className={`studio-cover-frame-card${selected ? ' is-on' : ''}`}
                    title={opt.label}
                    onClick={() => setDesign({
                      ...design,
                      change_frame: false,
                      frame_time: selected ? undefined : opt.at,
                    })}
                  >
                    <img src={studioApi.frame(projectId, opt.at)} alt={opt.label} loading="lazy" />
                    <span className="studio-cover-frame-tag ac-mono">{opt.label}</span>
                  </button>
                )
              })}
            </div>
          </div>
        )}

        <div className="studio-cover-field">
          <span className="studio-cover-field-label">{t('封面风格')}</span>
          <div className="studio-cover-chips" role="radiogroup" aria-label={t('封面风格')}>
            {COVER_RECIPES.map(([value, label]) => (
              <button
                key={value}
                type="button"
                role="radio"
                aria-checked={design.recipe === value}
                className={`studio-cover-chip${design.recipe === value ? ' is-on' : ''}`}
                onClick={() => setDesign({ ...design, recipe: value })}
              >
                {t(label)}
              </button>
            ))}
          </div>
        </div>
      </div>
    )}

    <div className="studio-cover-actions">
      <Btn size="sm" variant="cta" loading={pending} disabled={pending} onClick={() => void generate()}>
        {t(missing ? '生成封面' : '重新生成封面')}
      </Btn>
      {hasImage && (
        <a className="ac-btn ac-btn--sm studio-cover-dl-btn" href={url} download={`${clip}.jpg`} onClick={handleDownloadClick}>
          <DownloadSvg />
          <span>{t('下载封面')}</span>
        </a>
      )}
    </div>

    {error && <p className="studio-error" role="alert">{error}</p>}

    {lightboxOpen && hasImage && (
      <Dialog
        open
        onClose={() => setLightboxOpen(false)}
        closable
        closeLabel={t('关闭')}
        title={t('封面')}
        className="studio-cover-lightbox"
        footer={
          <div className="studio-cover-lightbox-foot">
            <a className="ac-btn ac-btn--cta ac-btn--sm studio-cover-dl-btn" href={url} download={`${clip}.jpg`} onClick={handleDownloadClick}>
              <DownloadSvg />
              <span>{t('下载封面')}</span>
            </a>
            <Btn size="sm" onClick={() => setLightboxOpen(false)}>{t('关闭')}</Btn>
          </div>
        }
      >
        <div className="studio-cover-lightbox-body">
          <img src={url} alt={t('封面')} />
        </div>
      </Dialog>
    )}
  </section>
}

export function ExportCoverButton(props: Props) {
  const { projectId, job, variant, coverStamp = 0 } = props
  const [open, setOpen] = useState(false)
  const [failedVariant, setFailedVariant] = useState('')
  const [failedFile, setFailedFile] = useState('')
  const [updated, setUpdated] = useState(0)
  const { onCoverChanged } = props
  const refresh = useCallback(() => { setUpdated(Date.now()); onCoverChanged?.() }, [onCoverChanged])
  const stamp = Math.max(coverStamp, updated)
  const version = stamp || job.cover_revision || ''
  const variantUrl = variant && studioApi.variantCover(projectId, variant.id, stamp)
  const fallback = studioApi.kitUrl(`/publish/covers/${projectId}/clips/studio-${job.job_id}/file?platform=${exportCoverSlot(job)}&v=${encodeURIComponent(version)}`)
  const src = variantUrl && variantUrl !== failedVariant ? variantUrl : fallback
  const hasCover = failedFile !== src
  return <>
    <div className="studio-cover-row">
      <button
        type="button"
        className="studio-cover-thumb-btn"
        aria-haspopup="dialog"
        aria-label={hasCover ? t('publish.cover.change') : t('publish.cover.customize')}
        onClick={() => setOpen(true)}
      >
        {hasCover ? (
          <img src={src} alt="" onError={() => {
            if (src === variantUrl) setFailedVariant(src)
            else setFailedFile(src)
          }} />
        ) : (
          <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
            <rect x="3" y="5" width="18" height="14" rx="2" />
            <circle cx="8.5" cy="10" r="1.5" />
            <path d="M21 15l-5-5L5 19" />
          </svg>
        )}
      </button>
      <div className="studio-cover-row-meta">
        <Btn size="sm" aria-haspopup="dialog" onClick={() => setOpen(true)}>
          {hasCover ? t('publish.cover.change') : t('publish.cover.customize')}
        </Btn>
        {!hasCover && <p className="studio-cover-row-hint">{t('publish.cover.auto_frame_hint')}</p>}
      </div>
    </div>
    {open && <Dialog open onClose={() => setOpen(false)} closable closeLabel={t('关闭')} title={t('封面')} footer={<div className="right"><Btn size="sm" onClick={(e) => { e.stopPropagation(); setOpen(false) }}>{t('关闭')}</Btn></div>}>
      <ExportCover key={job.job_id} {...props} coverStamp={stamp} onCoverChanged={refresh} />
    </Dialog>}
  </>
}
