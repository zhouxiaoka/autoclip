import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { getLocale, t } from '../../i18n'
import { Btn, ProgressLine, Row, Segmented } from '../../ui'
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
import { platformLabel as strategyLabel } from '../studio/platformLabel'
import type { Draft, OutputVariant, RenderJob } from '../studio/types'
import '../../styles/publish-calendar.css'

interface BatchScheduleDrawerProps {
  open: boolean
  onClose: () => void
  projectId: string
  variants: OutputVariant[]
  drafts: Draft[]
  jobs: RenderJob[]
}

const CADENCE_HOURS = [
  { value: '12', labelKey: 'publish.batch.cadence_12h' },
  { value: '24', labelKey: 'publish.batch.cadence_24h' },
  { value: '48', labelKey: 'publish.batch.cadence_48h' },
] as const

function formatSlot(iso: string): string {
  const date = new Date(iso)
  if (Number.isNaN(date.getTime())) return iso
  return new Intl.DateTimeFormat(getLocale(), {
    month: 'short',
    day: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  }).format(date)
}

export default function BatchScheduleDrawer({
  open,
  onClose,
  projectId,
  variants,
  drafts,
  jobs,
}: BatchScheduleDrawerProps) {
  const navigate = useNavigate()
  const runId = useRef(0)
  const completedVariants = useMemo(
    () => variants.filter((v) => v.status === 'completed' && v.render_job_id),
    [variants],
  )

  const [checkedIds, setCheckedIds] = useState<string[]>([])
  const [visibility, setVisibility] = useState<PublishVisibility>('private')
  const [startAt, setStartAt] = useState(defaultWhen)
  const [cadenceHours, setCadenceHours] = useState<'12' | '24' | '48'>('24')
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
    const baseMs = Date.parse(startAt)
    const stepMs = Number(cadenceHours) * 3600 * 1000
    return selectedVariants.map((variant, idx) => {
      const slotMs = Number.isFinite(baseMs) ? baseMs + idx * stepMs : Date.now() + (idx + 1) * stepMs
      return {
        variant,
        scheduledIso: new Date(slotMs).toISOString(),
      }
    })
  }, [selectedVariants, startAt, cadenceHours])

  const lastSlotIso = scheduleSlots[scheduleSlots.length - 1]?.scheduledIso || startAt
  const firstSlotIso = scheduleSlots[0]?.scheduledIso || startAt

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

  const handleSubmit = async () => {
    if (submitting || !selectedVariants.length || !connectors.selected.length || !preflight.ok) return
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

      // Poll briefly until finished or backgrounded
      let latest = started
      for (let i = 0; i < 20; i += 1) {
        if (latest.status === 'completed' || latest.status === 'partial' || latest.status === 'failed') break
        await new Promise((resolve) => window.setTimeout(resolve, 1000))
        latest = await publishRecordsApi.batchScheduleStatus(started.batch_id)
        setBatchState(latest)
      }
    } catch (err) {
      setError(readApiDetail(err, t('publish.batch.submit_failed')))
    } finally {
      setSubmitting(false)
    }
  }

  if (!open) return null

  const doneCount = (batchState?.completed || 0) + (batchState?.failed || 0)
  const percent = batchState?.total ? Math.round((doneCount / batchState.total) * 100) : 0

  return (
    <div className="pc-drawer-backdrop" role="presentation" onClick={onClose}>
      <aside
        className="pc-drawer"
        role="dialog"
        aria-modal="true"
        aria-label={t('publish.batch.title')}
        onClick={(e) => e.stopPropagation()}
      >
        <div className="pc-drawer-head">
          <div>
            <h2>{t('publish.batch.title')}</h2>
            <p className="pc-muted" style={{ margin: '4px 0 0', fontSize: 13 }}>
              {t('publish.batch.subtitle', { count: selectedVariants.length })}
            </p>
          </div>
          <Btn size="sm" variant="text" onClick={onClose} aria-label={t('关闭')}>
            ✕
          </Btn>
        </div>

        <div className="pc-drawer-body">
          <div className="pc-section">
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 8 }}>
              <h3 className="pc-section-title" style={{ margin: 0 }}>{t('publish.batch.select_variants')}</h3>
              <Btn size="sm" variant="text" onClick={() => setConnectorsOpen(true)}>
                {t('publish.connectors.manage_accounts')}
              </Btn>
            </div>
            <div style={{ display: 'grid', gap: 8 }}>
              {completedVariants.map((v) => {
                const draft = drafts.find((d) => d.id === v.draft_id)
                const checked = checkedIds.includes(v.id)
                const slot = scheduleSlots.find((s) => s.variant.id === v.id)
                return (
                  <label
                    key={v.id}
                    style={{
                      display: 'flex',
                      alignItems: 'center',
                      justifyContent: 'space-between',
                      gap: 10,
                      padding: '10px 12px',
                      borderRadius: 10,
                      border: '1px solid var(--ac-line)',
                      background: checked ? 'var(--ac-surface-2, rgba(0,0,0,0.02))' : 'transparent',
                      cursor: 'pointer',
                    }}
                  >
                    <span style={{ display: 'flex', alignItems: 'center', gap: 8, minWidth: 0 }}>
                      <input
                        type="checkbox"
                        checked={checked}
                        disabled={submitting}
                        onChange={() => toggleVariant(v.id)}
                      />
                      <span style={{ fontSize: 13, fontWeight: 500, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                        {v.post?.title || draft?.title || strategyLabel(v.strategy_id)}
                      </span>
                    </span>
                    <span className="pc-muted" style={{ fontSize: 12, flexShrink: 0 }}>
                      {slot ? formatSlot(slot.scheduledIso) : strategyLabel(v.strategy_id)}
                    </span>
                  </label>
                )
              })}
            </div>
          </div>

          <div className="pc-section">
            <Row label={t('选择要发布的平台')} stack>
              <div className="ac-dest-pills" role="group" aria-label={t('选择要发布的平台')}>
                {connectors.allCatalogPlatforms.map((p) => {
                  const isConnected = connectors.destinationSet.has(p)
                  const isSelected = connectors.selected.includes(p)
                  return (
                    <button
                      key={p}
                      type="button"
                      className={`ac-dest-pill${isConnected ? '' : ' ac-dest-pill--unconnected'}`}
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
            </Row>

            <Row label={t('publish.batch.start_time')}>
              <input
                className="ac-input"
                type="datetime-local"
                aria-label={t('publish.batch.start_time')}
                value={startAt}
                disabled={submitting}
                onChange={(e) => setStartAt(e.target.value)}
              />
            </Row>

            <Row label={t('publish.batch.cadence')}>
              <Segmented
                size="sm"
                ariaLabel={t('publish.batch.cadence')}
                value={cadenceHours}
                onChange={(v) => setCadenceHours(v as '12' | '24' | '48')}
                options={CADENCE_HOURS.map((c) => ({ value: c.value, label: t(c.labelKey) }))}
              />
            </Row>

            <Row label={t('可见范围')}>
              <Segmented
                size="sm"
                ariaLabel={t('可见范围')}
                value={visibility}
                onChange={setVisibility}
                options={[{ value: 'private', label: t('仅自己') }, { value: 'public', label: t('公开') }]}
              />
            </Row>

            {preflight.needsTiktokConsent && (
              <label className="studio-branding-option" style={{ marginTop: 8 }}>
                <input
                  type="checkbox"
                  checked={tiktokConsent}
                  disabled={submitting}
                  onChange={(e) => setTiktokConsent(e.target.checked)}
                />
                <span>{t('publish.connectors.tiktok_consent_label')}</span>
              </label>
            )}
          </div>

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

          {batchState && (
            <div className="pc-section" role="status">
              <ProgressLine percent={percent} />
              <p className="pc-muted" style={{ fontSize: 13, marginTop: 8 }}>
                {t('publish.batch.progress', { done: doneCount, total: batchState.total })}
              </p>
            </div>
          )}

          {error && <p role="alert" style={{ color: 'var(--ac-error)', fontSize: 13 }}>{error}</p>}
        </div>

        <div className="pc-drawer-foot">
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
              disabled={!selectedVariants.length || !connectors.selected.length || !preflight.ok}
              onClick={() => void handleSubmit()}
            >
              {t('publish.batch.submit', { count: selectedVariants.length })}
            </Btn>
          )}
          <Btn onClick={onClose}>{t('关闭')}</Btn>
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
      </aside>
    </div>
  )
}
