import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { Select } from 'antd'
import { getLocale, t } from '../../i18n'
import { Btn, Icon, ProgressLine, Segmented, fmtDuration } from '../../ui'
import { projectApi } from '../../services/api'
import { platformLabel, readApiDetail, type PublishVisibility } from '../../publish/uploadPost'
import {
  PlatformAuthDialog,
  PlatformConnectorsDialog,
  type AuthDialogTarget,
} from '../../publish/PlatformConnectors'
import {
  publishRecordsApi,
  type BatchScheduleItemInput,
  type BatchScheduleResponse,
} from '../../publish/publishRecordsApi'
import { resolveChannelForPlatform, validatePublishDraft } from '../../publish/publishCapabilities'
import { defaultWhen } from './publishHelpers'
import { usePublishConnectors } from './usePublishConnectors'
import { exportPoster, studioApi } from '../studio/api'
import { platformLabel as strategyLabel } from '../studio/platformLabel'
import type { Draft, OutputVariant, RenderJob } from '../studio/types'
import '../../styles/publish-calendar.css'

interface BatchScheduleDrawerProps {
  open: boolean
  onClose: () => void
  projectId?: string
  variants?: OutputVariant[]
  drafts?: Draft[]
  jobs?: RenderJob[]
  onScheduled?: () => void
}

const WEEKDAY_OPTIONS = [
  { day: 1, key: 'publish.calendar.mon' },
  { day: 2, key: 'publish.calendar.tue' },
  { day: 3, key: 'publish.calendar.wed' },
  { day: 4, key: 'publish.calendar.thu' },
  { day: 5, key: 'publish.calendar.fri' },
  { day: 6, key: 'publish.calendar.sat' },
  { day: 0, key: 'publish.calendar.sun' },
] as const

function formatSlot(iso: string): string {
  const date = new Date(iso)
  if (Number.isNaN(date.getTime())) return iso
  return new Intl.DateTimeFormat(getLocale(), {
    weekday: 'short',
    month: 'numeric',
    day: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  }).format(date)
}

function nextMatchingSlots(startRaw: string, weekdays: number[], count: number): string[] {
  const results: string[] = []
  const base = new Date(startRaw)
  const start = Number.isNaN(base.getTime()) ? new Date(Date.now() + 3 * 3600 * 1000) : base
  const allowed = new Set(weekdays.length ? weekdays : [1, 3, 5])
  const cursor = new Date(start)
  const maxDays = Math.max(365, count * 8)
  for (let dayOffset = 0; dayOffset < maxDays && results.length < count; dayOffset += 1) {
    if (allowed.has(cursor.getDay())) {
      results.push(cursor.toISOString())
    }
    cursor.setDate(cursor.getDate() + 1)
  }
  return results
}

export default function BatchScheduleDrawer({
  open,
  onClose,
  projectId: initialProjectId,
  variants: providedVariants,
  drafts: providedDrafts,
  jobs: providedJobs,
  onScheduled,
}: BatchScheduleDrawerProps) {
  const navigate = useNavigate()
  const runId = useRef(0)
  const selfManaged = providedVariants === undefined

  const [projectsList, setProjectsList] = useState<Array<{ id: string; name: string }>>([])
  const [activeProjectId, setActiveProjectId] = useState<string>(initialProjectId || '')
  const [loadedVariants, setLoadedVariants] = useState<OutputVariant[]>([])
  const [loadedDrafts, setLoadedDrafts] = useState<Draft[]>([])
  const [loadedJobs, setLoadedJobs] = useState<RenderJob[]>([])
  const [loadingWorkspace, setLoadingWorkspace] = useState(false)

  useEffect(() => {
    if (!open) return
    if (initialProjectId) setActiveProjectId(initialProjectId)
  }, [open, initialProjectId])

  useEffect(() => {
    if (!open || !selfManaged) return
    let cancelled = false
    projectApi.getProjects()
      .then((list) => {
        if (cancelled) return
        const raw = list || []
        const items = raw.map((p) => ({ id: p.id, name: p.name || p.id }))
        setProjectsList(items)
        const best =
          raw.find((p) => p.status === 'completed' && ((p.total_clips || 0) > 0 || (p.settings?.studio_draft_count || 0) > 0 || (p.processing_config?.studio_draft_count || 0) > 0))
          || raw.find((p) => p.status === 'completed')
          || raw[0]
        setActiveProjectId((cur) => cur || initialProjectId || best?.id || '')
      })
      .catch(() => { /* ignore transient list load failure */ })
    return () => { cancelled = true }
  }, [open, selfManaged, initialProjectId])

  useEffect(() => {
    if (!open || !selfManaged || !activeProjectId) return
    let cancelled = false
    setLoadingWorkspace(true)
    studioApi.get(activeProjectId)
      .then((ws) => {
        if (cancelled) return
        setLoadedVariants(ws.output_variants || [])
        setLoadedDrafts(ws.drafts || [])
        setLoadedJobs(ws.jobs || [])
      })
      .catch(() => {
        if (!cancelled) {
          setLoadedVariants([])
          setLoadedDrafts([])
          setLoadedJobs([])
        }
      })
      .finally(() => {
        if (!cancelled) setLoadingWorkspace(false)
      })
    return () => { cancelled = true }
  }, [open, selfManaged, activeProjectId])

  const projectId = activeProjectId || initialProjectId || ''
  const variants = selfManaged ? loadedVariants : providedVariants
  const drafts = selfManaged ? loadedDrafts : (providedDrafts || [])
  const jobs = selfManaged ? loadedJobs : (providedJobs || [])

  const completedVariants = useMemo(
    () => variants.filter((v) => v.status === 'completed' && v.render_job_id),
    [variants],
  )

  const [checkedIds, setCheckedIds] = useState<string[]>([])
  const [visibility, setVisibility] = useState<PublishVisibility>('private')
  const [startAt, setStartAt] = useState(defaultWhen)
  const [selectedWeekdays, setSelectedWeekdays] = useState<number[]>([1, 3, 5])
  const [tiktokConsent, setTiktokConsent] = useState(false)
  const [authDialogTarget, setAuthDialogTarget] = useState<AuthDialogTarget | null>(null)
  const [connectorsOpen, setConnectorsOpen] = useState(false)
  const [submitting, setSubmitting] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [batchState, setBatchState] = useState<BatchScheduleResponse | null>(null)

  useEffect(() => {
    if (!open) return
    setCheckedIds(completedVariants.map((v) => v.id))
    setError(null)
    setBatchState(null)
  }, [open, completedVariants])

  useEffect(() => {
    if (!open) return
    const onKey = (e: KeyboardEvent) => {
      if (
        e.key === 'Escape'
        && !submitting
        && !authDialogTarget
        && !connectorsOpen
        && !document.querySelector('.ac-dialog[aria-modal="true"]')
      ) {
        onClose()
      }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [open, submitting, authDialogTarget, connectorsOpen, onClose])

  const handleLoadError = useCallback((msg: string) => setError(msg), [])
  const handleClearError = useCallback(() => setError(null), [])

  const connectors = usePublishConnectors({
    projectId,
    clipId: completedVariants[0]?.render_job_id ? `studio-${completedVariants[0].render_job_id}` : '',
    embedded: true,
    runId,
    onLoadError: handleLoadError,
    onClearError: handleClearError,
    onOpenAuthDialog: setAuthDialogTarget,
  })

  const selectedVariants = useMemo(
    () => completedVariants.filter((v) => checkedIds.includes(v.id)),
    [completedVariants, checkedIds],
  )

  const scheduleSlots = useMemo(() => {
    const isos = nextMatchingSlots(startAt, selectedWeekdays, selectedVariants.length)
    return selectedVariants.map((variant, idx) => ({
      variant,
      scheduledIso: isos[idx],
    }))
  }, [selectedVariants, startAt, selectedWeekdays])

  const firstSlotIso = scheduleSlots[0]?.scheduledIso || startAt
  const lastSlotIso = scheduleSlots[scheduleSlots.length - 1]?.scheduledIso || startAt

  const preflight = useMemo(() => {
    const firstCheck = validatePublishDraft({
      platforms: connectors.selected,
      visibility,
      when: 'later',
      scheduledAt: firstSlotIso,
      tiktokConsent,
      bskyConfigured: connectors.bskyConfigured,
      zernioPlatforms: connectors.zernioPlatforms,
      capabilities: connectors.capabilities,
    })
    const lastCheck = validatePublishDraft({
      platforms: connectors.selected,
      visibility,
      when: 'later',
      scheduledAt: lastSlotIso,
      tiktokConsent,
      bskyConfigured: connectors.bskyConfigured,
      zernioPlatforms: connectors.zernioPlatforms,
      capabilities: connectors.capabilities,
    })
    const tooFarMap = new Map<string, number>()
    for (const item of [...firstCheck.scheduleTooFarPlatforms, ...lastCheck.scheduleTooFarPlatforms]) {
      tooFarMap.set(item.platform, item.maxWindowSec)
    }
    const scheduleTooFarPlatforms = Array.from(tooFarMap.entries()).map(([platform, maxWindowSec]) => ({
      platform,
      maxWindowSec,
    }))
    return {
      ...firstCheck,
      scheduleTooFarPlatforms,
      ok: firstCheck.ok && scheduleTooFarPlatforms.length === 0,
    }
  }, [connectors.selected, connectors.bskyConfigured, connectors.zernioPlatforms, connectors.capabilities, visibility, firstSlotIso, lastSlotIso, tiktokConsent])

  const toggleVariant = (id: string) => {
    setCheckedIds((cur) => (cur.includes(id) ? cur.filter((x) => x !== id) : [...cur, id]))
  }

  const toggleWeekday = (day: number) => {
    setSelectedWeekdays((cur) => {
      if (cur.includes(day)) {
        return cur.length > 1 ? cur.filter((d) => d !== day) : cur
      }
      return [...cur, day]
    })
  }

  const handleSubmit = async () => {
    if (submitting || !projectId || !selectedVariants.length || !connectors.selected.length || !preflight.ok) return
    setSubmitting(true)
    setError(null)
    try {
      const tz = Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC'
      const items: BatchScheduleItemInput[] = []
      const byChannel = new Map<string, string[]>()
      for (const plat of connectors.selected) {
        const ch = resolveChannelForPlatform(plat, {
          bskyConfigured: connectors.bskyConfigured,
          zernioPlatforms: connectors.zernioPlatforms,
        })
        byChannel.set(ch, [...(byChannel.get(ch) || []), plat])
      }

      for (const { variant, scheduledIso } of scheduleSlots) {
        const draft = drafts.find((d) => d.id === variant.draft_id)
        const job = jobs.find((j) => j.job_id === variant.render_job_id)
        const title = variant.post?.title || draft?.title || job?.title || ''
        const descParts = [
          variant.post?.description || '',
          (variant.post?.tags || []).map((tag) => `#${tag}`).join(' '),
        ].filter(Boolean)
        const aspect = job?.result?.width && job?.result?.height
          ? (job.result.width > job.result.height ? '16:9' : job.result.width < job.result.height ? '9:16' : '1:1')
          : undefined

        for (const [channel, platforms] of byChannel.entries()) {
          items.push({
            project_id: projectId,
            clip_id: `studio-${variant.render_job_id}`,
            output_variant_id: variant.id,
            channel,
            platforms,
            visibility,
            scheduled_date: scheduledIso,
            timezone: tz,
            title,
            description: descParts.join('\n\n'),
            user: channel === 'upload_post' ? connectors.user : undefined,
            aspect,
            tiktok_consent: tiktokConsent,
            tid: channel === 'bilibili' ? connectors.biliTid : undefined,
          })
        }
      }

      const started = await publishRecordsApi.batchSchedule(items)
      setBatchState(started)
      onScheduled?.()

      let latest = started
      for (let i = 0; i < 20; i += 1) {
        if (latest.status === 'completed' || latest.status === 'partial' || latest.status === 'failed') break
        await new Promise((resolve) => window.setTimeout(resolve, 1000))
        latest = await publishRecordsApi.batchScheduleStatus(started.batch_id)
        setBatchState(latest)
      }
      onScheduled?.()
    } catch (err) {
      setError(readApiDetail(err, t('publish.batch.submit_failed')))
    } finally {
      setSubmitting(false)
    }
  }

  if (!open) return null

  const doneCount = (batchState?.completed || 0) + (batchState?.failed || 0)
  const percent = batchState?.total ? Math.round((doneCount / batchState.total) * 100) : 0
  const localTz = Intl.DateTimeFormat().resolvedOptions().timeZone || 'Local'

  return (
    <>
      <div className="ac-batch-backdrop" role="presentation" onClick={() => { if (!submitting) onClose() }}>
        <aside
          className="ac-batch-modal"
          role="dialog"
          aria-modal="true"
          aria-label={t('publish.batch.title')}
          onClick={(e) => e.stopPropagation()}
        >
          <div className="ac-batch-head">
            <div className="ac-batch-head-left">
              <h2>{t('publish.batch.title')}</h2>
              <span className="ac-batch-meta-pill">
                {t('publish.batch.subtitle', { count: selectedVariants.length })}
              </span>
            </div>
            <button
              type="button"
              className="ac-cal-btn ac-cal-btn--icon"
              disabled={submitting}
              onClick={onClose}
              aria-label={t('关闭')}
            >
              ✕
            </button>
          </div>

          <div className="ac-batch-body">
            <div className="ac-batch-grid">
              <section className="ac-batch-col">
              {selfManaged && projectsList.length > 0 && (
                <div className="ac-batch-field">
                  <div className="ac-batch-sec-head">
                    <span className="ac-batch-sec-title">{t('publish.calendar.project')}</span>
                  </div>
                  <Select
                    className="ac-cal-select"
                    popupClassName="ac-cal-select-popup"
                    popupMatchSelectWidth={false}
                    style={{ width: '100%' }}
                    aria-label={t('publish.calendar.project')}
                    value={activeProjectId}
                    disabled={submitting}
                    suffixIcon={<Icon.ChevronDown size={14} />}
                    onChange={(val) => setActiveProjectId(val)}
                    options={projectsList.map((p) => ({ value: p.id, label: p.name }))}
                  />
                </div>
              )}

              <div className="ac-batch-sec-head">
                <span className="ac-batch-sec-title">{t('publish.batch.select_variants')}</span>
                <span className="ac-batch-sec-hint">{selectedVariants.length} / {completedVariants.length}</span>
              </div>
              {loadingWorkspace ? (
                <p className="ac-batch-sec-hint" style={{ margin: '12px 0' }}>{t('还在处理中')}</p>
              ) : completedVariants.length === 0 ? (
                <p className="ac-batch-sec-hint" style={{ margin: '12px 0' }}>{t('暂时没有可用成片')}</p>
              ) : (
                <div className="ac-batch-var-list">
                  {completedVariants.map((v) => {
                    const draft = drafts.find((d) => d.id === v.draft_id)
                    const job = jobs.find((j) => j.job_id === v.render_job_id)
                    const checked = checkedIds.includes(v.id)
                    const slot = scheduleSlots.find((s) => s.variant.id === v.id)
                    const thumbUrl = v.cover ? studioApi.variantCover(projectId, v.id) : (job ? exportPoster(projectId, job) : '')
                    const dur = job?.result?.duration ? fmtDuration(job.result.duration) : ''
                    const aspectTag = job?.result?.width && job?.result?.height
                      ? (job.result.width > job.result.height ? '16:9' : job.result.width < job.result.height ? '9:16' : '1:1')
                      : ''
                    const rawLabel = (!v.strategy_id || v.strategy_id === 'original') ? '' : strategyLabel(v.strategy_id)
                    const variantLabel = (!rawLabel || rawLabel === t('所选平台')) ? aspectTag : rawLabel
                    return (
                      <button
                        key={v.id}
                        type="button"
                        className={`ac-batch-var-item${checked ? ' is-checked' : ''}`}
                        disabled={submitting}
                        onClick={() => toggleVariant(v.id)}
                      >
                        <span className={`ac-batch-chk${checked ? ' is-checked' : ''}`} aria-hidden="true">
                          {checked ? '✓' : ''}
                        </span>
                        <span className="ac-batch-thumb">
                          {thumbUrl ? <img src={thumbUrl} alt="" onError={(e) => { e.currentTarget.style.display = 'none' }} /> : null}
                        </span>
                        <span className="ac-batch-var-info">
                          <span className="ac-batch-var-name">
                            {v.post?.title || draft?.title || variantLabel || t('成片')}
                          </span>
                          <span className="ac-batch-var-meta">
                            {[variantLabel, dur].filter(Boolean).join(' · ')}
                          </span>
                        </span>
                        <span className="ac-batch-slot-pill">
                          {slot ? formatSlot(slot.scheduledIso) : '—'}
                        </span>
                      </button>
                    )
                  })}
                </div>
              )}
            </section>

            <section className="ac-batch-col ac-batch-cfg">
              <div className="ac-batch-field">
                <div className="ac-batch-sec-head">
                  <span className="ac-batch-sec-title">{t('publish.batch.weekdays_label')}</span>
                  <span className="ac-batch-sec-hint">{localTz}</span>
                </div>
                <div className="ac-batch-days">
                  {WEEKDAY_OPTIONS.map((item) => {
                    const active = selectedWeekdays.includes(item.day)
                    return (
                      <button
                        key={item.day}
                        type="button"
                        className={`ac-batch-day-pill${active ? ' is-on' : ''}`}
                        disabled={submitting}
                        onClick={() => toggleWeekday(item.day)}
                      >
                        {t(item.key)}
                      </button>
                    )
                  })}
                </div>
              </div>

              <div className="ac-batch-field">
                <div className="ac-batch-sec-head">
                  <span className="ac-batch-sec-title">{t('publish.batch.start_time')}</span>
                </div>
                <input
                  className="ac-input ac-batch-datetime"
                  type="datetime-local"
                  aria-label={t('publish.batch.start_time')}
                  value={startAt}
                  disabled={submitting}
                  onChange={(e) => setStartAt(e.target.value)}
                />
              </div>

              <div className="ac-batch-field">
                <div className="ac-batch-seg-row">
                  <span className="ac-batch-sec-title">{t('可见范围')}</span>
                  <Segmented
                    size="sm"
                    ariaLabel={t('可见范围')}
                    value={visibility}
                    onChange={setVisibility}
                    options={[{ value: 'private', label: t('仅自己') }, { value: 'public', label: t('公开') }]}
                  />
                </div>
              </div>

              <div className="ac-batch-field">
                <div className="ac-batch-sec-head">
                  <span className="ac-batch-sec-title">{t('选择要发布的平台')}</span>
                  <Btn size="sm" variant="text" onClick={() => setConnectorsOpen(true)}>
                    {t('publish.connectors.manage_accounts')}
                  </Btn>
                </div>
                <div className="ac-dest-pills" role="group" aria-label={t('选择要发布的平台')}>
                  {connectors.allCatalogPlatforms.map((p) => {
                    const isConnected = connectors.destinationSet.has(p)
                    const isSelected = connectors.selected.includes(p)
                    const isConflict = isSelected && preflight.privacyBlockedPlatforms.includes(p)
                    return (
                      <button
                        key={p}
                        type="button"
                        className={`ac-dest-pill${isConnected ? '' : ' ac-dest-pill--unconnected'}${isConflict ? ' ac-dest-pill--conflict' : ''}`}
                        aria-pressed={isConnected ? isSelected : undefined}
                        onClick={() => connectors.toggle(p)}
                        disabled={submitting}
                      >
                        {isConnected ? <i className="ac-dot ac-dot--ok" aria-hidden /> : <span aria-hidden>+</span>}
                        <span>{platformLabel(p)}</span>
                      </button>
                    )
                  })}
                </div>
              </div>

              {preflight.needsTiktokConsent && (
                <label className="studio-branding-option">
                  <input
                    type="checkbox"
                    checked={tiktokConsent}
                    disabled={submitting}
                    onChange={(e) => setTiktokConsent(e.target.checked)}
                  />
                  <span>{t('publish.connectors.tiktok_consent_label')}</span>
                </label>
              )}

              {!preflight.ok && (
                <div className="publish-preflight-alert" role="alert">
                  {preflight.privacyBlockedPlatforms.length > 0 && (
                    <div className="publish-preflight-item">
                      <p>
                        {t('publish.composer.private_blocked', {
                          platforms: preflight.privacyBlockedPlatforms.map(platformLabel).join(' · '),
                        })}
                      </p>
                      <div className="publish-preflight-actions">
                        <Btn size="sm" onClick={() => connectors.removePlatforms(preflight.privacyBlockedPlatforms)}>
                          {t('publish.composer.remove_unsupported')}
                        </Btn>
                        <Btn size="sm" variant="cta" onClick={() => setVisibility('public')}>
                          {t('publish.composer.switch_public')}
                        </Btn>
                      </div>
                    </div>
                  )}
                  {preflight.scheduleUnsupportedPlatforms.length > 0 && (
                    <div className="publish-preflight-item">
                      <p>
                        {t('publish.composer.schedule_unsupported', {
                          platforms: preflight.scheduleUnsupportedPlatforms.map(platformLabel).join(' · '),
                        })}
                      </p>
                    </div>
                  )}
                  {preflight.scheduleTooSoonPlatforms.length > 0 && (
                    <div className="publish-preflight-item">
                      <p>
                        {t('publish.composer.schedule_too_soon', {
                          platforms: preflight.scheduleTooSoonPlatforms.map((i) => platformLabel(i.platform)).join(' · '),
                        })}
                      </p>
                    </div>
                  )}
                  {preflight.scheduleTooFarPlatforms.length > 0 && (
                    <div className="publish-preflight-item">
                      <p>
                        {t('publish.composer.schedule_too_far', {
                          platforms: preflight.scheduleTooFarPlatforms.map((i) => platformLabel(i.platform)).join(' · '),
                        })}
                      </p>
                    </div>
                  )}
                </div>
              )}

              {batchState ? (
                <div className="ac-batch-queue-note" role="status">
                  <ProgressLine percent={percent} />
                  <p style={{ margin: '8px 0 0' }}>
                    {t('publish.batch.progress', { done: doneCount, total: batchState.total })}
                  </p>
                </div>
              ) : connectors.selected.length === 0 ? (
                <div className="ac-batch-warn-note" role="status">
                  {t('publish.batch.select_platform_hint')}
                </div>
              ) : (
                <div className="ac-batch-queue-note">
                  {t('publish.batch.persistent_note')}
                </div>
              )}

              {error && <p role="alert" style={{ color: 'var(--ac-error)', fontSize: 13, margin: 0 }}>{error}</p>}
            </section>
          </div>
          </div>

          <div className="ac-batch-foot">
            <span className="ac-batch-foot-summary">
              {t('publish.batch.subtitle', { count: selectedVariants.length })}
            </span>
            <div className="ac-batch-foot-actions">
              <Btn size="sm" disabled={submitting} onClick={onClose}>{t('关闭')}</Btn>
              {batchState ? (
                <Btn
                  variant="cta"
                  onClick={() => {
                    onClose()
                    navigate(`/calendar?project_id=${encodeURIComponent(projectId)}`)
                  }}
                >
                  {t('publish.composer.view_calendar')}
                </Btn>
              ) : (
                <Btn
                  variant="cta"
                  loading={submitting}
                  disabled={!projectId || !selectedVariants.length || !connectors.selected.length || !preflight.ok}
                  onClick={() => void handleSubmit()}
                >
                  {t('publish.batch.submit', { count: selectedVariants.length })}
                </Btn>
              )}
            </div>
          </div>
        </aside>
      </div>

      <PlatformAuthDialog
        open={authDialogTarget !== null}
        platform={authDialogTarget}
        overview={connectors.overview}
        onClose={() => setAuthDialogTarget(null)}
        onAuthorized={connectors.handleAuthorized}
      />
      <PlatformConnectorsDialog
        open={connectorsOpen}
        onClose={() => setConnectorsOpen(false)}
        onAuthorized={connectors.handleAuthorized}
      />
    </>
  )
}
