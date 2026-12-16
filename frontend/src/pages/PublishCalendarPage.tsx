import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useNavigate, useSearchParams } from 'react-router-dom'
import { Select } from 'antd'
import { LeftOutlined, RightOutlined } from '@ant-design/icons'
import { Icon } from '../ui'
import PublishDetailDrawer from '../features/publish/PublishDetailDrawer'
import BatchScheduleDrawer from '../features/publish/BatchScheduleDrawer'
import { publishRecordsApi, type UnifiedPublishRecord } from '../publish/publishRecordsApi'
import { platformLabel, readApiDetail } from '../publish/uploadPost'
import { acToast } from '../ui/toast'
import '../styles/publish-calendar.css'

type CalendarView = 'month' | 'week' | 'list'

const FILTERABLE_PLATFORMS = [
  'youtube',
  'tiktok',
  'instagram',
  'x',
  'linkedin',
  'threads',
  'bilibili',
  'bluesky',
] as const

const PLATFORM_ABBR: Record<string, string> = {
  youtube: 'YT',
  tiktok: 'TT',
  instagram: 'IG',
  x: 'X',
  linkedin: 'IN',
  threads: 'TH',
  bluesky: 'BS',
  bilibili: 'B站',
}

function recordLocalDateTimeLabel(rec: UnifiedPublishRecord): string {
  const dt = recordDate(rec)
  if (!dt) return (rec.scheduled_at || rec.created_at || '').slice(0, 16).replace('T', ' ')
  const pad = (n: number) => String(n).padStart(2, '0')
  return `${dt.getFullYear()}-${pad(dt.getMonth() + 1)}-${pad(dt.getDate())} ${pad(dt.getHours())}:${pad(dt.getMinutes())}`
}

function dayKey(dt: Date): string {
  const pad = (n: number) => String(n).padStart(2, '0')
  return `${dt.getFullYear()}-${pad(dt.getMonth() + 1)}-${pad(dt.getDate())}`
}

function recordDate(rec: UnifiedPublishRecord): Date | null {
  const raw = rec.scheduled_at || rec.created_at
  if (!raw) return null
  const dt = new Date(raw)
  return Number.isNaN(dt.getTime()) ? null : dt
}

function recordTimeLabel(rec: UnifiedPublishRecord): string {
  const dt = recordDate(rec)
  if (!dt) return '--:--'
  const pad = (n: number) => String(n).padStart(2, '0')
  return `${pad(dt.getHours())}:${pad(dt.getMinutes())}`
}

function buildMonthGrid(anchor: Date): Date[] {
  const first = new Date(anchor.getFullYear(), anchor.getMonth(), 1)
  const startDow = (first.getDay() + 6) % 7 // Monday = 0
  const gridStart = new Date(first)
  gridStart.setDate(first.getDate() - startDow)
  return Array.from({ length: 42 }, (_, idx) => {
    const d = new Date(gridStart)
    d.setDate(gridStart.getDate() + idx)
    return d
  })
}

function buildWeekGrid(anchor: Date): Date[] {
  const dow = (anchor.getDay() + 6) % 7
  const monday = new Date(anchor)
  monday.setDate(anchor.getDate() - dow)
  return Array.from({ length: 7 }, (_, idx) => {
    const d = new Date(monday)
    d.setDate(monday.getDate() + idx)
    return d
  })
}

export default function PublishCalendarPage() {
  const { t } = useTranslation()
  const navigate = useNavigate()
  const [searchParams, setSearchParams] = useSearchParams()

  const [view, setView] = useState<CalendarView>('month')
  const [anchor, setAnchor] = useState<Date>(() => new Date())
  const [records, setRecords] = useState<UnifiedPublishRecord[]>([])
  const [loading, setLoading] = useState(true)
  const [syncing, setSyncing] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const [projectFilter, setProjectFilter] = useState(() => searchParams.get('project_id') || '')
  const [platformFilter, setPlatformFilter] = useState('')
  const [statusFilter, setStatusFilter] = useState('')
  const [batchOpen, setBatchOpen] = useState(false)
  const [selectedId, setSelectedId] = useState<string | null>(() => searchParams.get('record'))
  const autoSyncedRef = useRef(false)

  useEffect(() => {
    const pid = searchParams.get('project_id') || ''
    if (pid) setProjectFilter(pid)
  }, [searchParams])

  const loadRecords = useCallback(async () => {
    setLoading(true)
    setError(null)
    try {
      const res = await publishRecordsApi.list({
        project_id: projectFilter || undefined,
        platform: platformFilter || undefined,
        status: statusFilter || undefined,
      })
      setRecords(res.records || [])
    } catch (err) {
      setError(readApiDetail(err, t('publish.calendar.load_failed')))
    } finally {
      setLoading(false)
    }
  }, [projectFilter, platformFilter, statusFilter, t])

  useEffect(() => {
    void loadRecords()
  }, [loadRecords])

  // Silent auto-sync once per visit when submitted or past-due scheduled records exist
  useEffect(() => {
    if (loading || autoSyncedRef.current || !records.length) return
    const nowMs = Date.now()
    const hasStale = records.some((rec) => {
      if (rec.status === 'submitted') return true
      if (rec.status === 'scheduled' && rec.scheduled_at) {
        const ms = Date.parse(rec.scheduled_at)
        return !Number.isNaN(ms) && ms <= nowMs
      }
      return false
    })
    if (!hasStale) return
    autoSyncedRef.current = true
    void publishRecordsApi.sync().then((res) => {
      if (res.synced_count > 0) void loadRecords()
    }).catch(() => {})
  }, [loading, records, loadRecords])

  const handleManualSync = async () => {
    setSyncing(true)
    try {
      const res = await publishRecordsApi.sync({ project_id: projectFilter || undefined })
      acToast.success(t('publish.calendar.sync_done', { count: res.synced_count }))
      await loadRecords()
    } catch (err) {
      acToast.error(readApiDetail(err, t('publish.calendar.sync_failed')))
    } finally {
      setSyncing(false)
    }
  }

  const handleRetryPlatforms = async (rec: UnifiedPublishRecord, platforms?: string[]) => {
    try {
      await publishRecordsApi.retry(rec.record_id, { platforms, project_id: rec.project_id })
      acToast.success(t('publish.calendar.retry_started'))
      await loadRecords()
    } catch (err) {
      acToast.error(readApiDetail(err, t('发布失败')))
    }
  }

  const handleCancelRecord = async (rec: UnifiedPublishRecord) => {
    try {
      await publishRecordsApi.cancel(rec.record_id, rec.project_id)
      acToast.success(t('publish.calendar.cancel_done'))
      await loadRecords()
    } catch (err) {
      acToast.error(readApiDetail(err, t('发布失败')))
    }
  }

  const selectRecord = (id: string | null) => {
    setSelectedId(id)
    const next = new URLSearchParams(searchParams)
    if (id) next.set('record', id)
    else next.delete('record')
    setSearchParams(next, { replace: true })
  }

  const projects = useMemo(() => {
    const map = new Map<string, string>()
    for (const r of records) {
      if (r.project_id && !map.has(r.project_id)) map.set(r.project_id, r.project_name || r.project_id)
    }
    return Array.from(map.entries())
  }, [records])

  const byDay = useMemo(() => {
    const map = new Map<string, UnifiedPublishRecord[]>()
    for (const r of records) {
      const dt = recordDate(r)
      if (!dt) continue
      const key = dayKey(dt)
      const arr = map.get(key) || []
      arr.push(r)
      map.set(key, arr)
    }
    return map
  }, [records])

  const selectedRecord = useMemo(
    () => records.find((r) => r.record_id === selectedId) || null,
    [records, selectedId],
  )

  const todayStr = dayKey(new Date())
  const days = useMemo(
    () => (view === 'week' ? buildWeekGrid(anchor) : buildMonthGrid(anchor)),
    [view, anchor],
  )

  const stepPeriod = (dir: -1 | 1) => {
    setAnchor((prev) => {
      const next = new Date(prev)
      if (view === 'week') next.setDate(prev.getDate() + dir * 7)
      else next.setMonth(prev.getMonth() + dir)
      return next
    })
  }

  const periodLabel = useMemo(() => {
    const pad = (n: number) => String(n).padStart(2, '0')
    if (view === 'week' && days.length >= 7) {
      const start = days[0]
      const end = days[6]
      const startStr = `${start.getFullYear()}-${pad(start.getMonth() + 1)}-${pad(start.getDate())}`
      const endStr = start.getFullYear() === end.getFullYear()
        ? `${pad(end.getMonth() + 1)}-${pad(end.getDate())}`
        : `${end.getFullYear()}-${pad(end.getMonth() + 1)}-${pad(end.getDate())}`
      return `${startStr} ~ ${endStr}`
    }
    return `${anchor.getFullYear()}-${pad(anchor.getMonth() + 1)}`
  }, [view, days, anchor])
  const weekdays = [
    t('publish.calendar.mon'),
    t('publish.calendar.tue'),
    t('publish.calendar.wed'),
    t('publish.calendar.thu'),
    t('publish.calendar.fri'),
    t('publish.calendar.sat'),
    t('publish.calendar.sun'),
  ]

  return (
    <div className="ac-cal-page">
      <div className="ac-cal-head">
        <div className="ac-cal-title-group">
          <h1 className="ac-cal-title">{t('publish.calendar.title')}</h1>
          <span className="ac-cal-count">{records.length}</span>
        </div>
        <div className="ac-cal-nav">
          <button
            type="button"
            className="ac-cal-btn"
            onClick={() => {
              selectRecord(null)
              setBatchOpen(true)
            }}
          >
            + {t('publish.batch.open_btn')}
          </button>
          <button
            type="button"
            className="ac-cal-btn"
            disabled={syncing}
            onClick={() => void handleManualSync()}
          >
            {syncing ? t('处理中') : t('publish.calendar.sync_btn')}
          </button>
        </div>
      </div>

      <div className="ac-cal-toolbar">
        <div className="ac-cal-filters">
          <Select
            className="ac-cal-select"
            popupClassName="ac-cal-select-popup"
            popupMatchSelectWidth={false}
            aria-label={t('publish.calendar.filter_project')}
            value={projectFilter}
            onChange={(val) => setProjectFilter(val ?? '')}
            suffixIcon={<Icon.ChevronDown size={14} />}
            options={[
              { value: '', label: t('publish.calendar.all_projects') },
              ...projects.map(([pid, name]) => ({ value: pid, label: name })),
            ]}
          />
          <Select
            className="ac-cal-select"
            popupClassName="ac-cal-select-popup"
            popupMatchSelectWidth={false}
            aria-label={t('publish.calendar.filter_platform')}
            value={platformFilter}
            onChange={(val) => setPlatformFilter(val ?? '')}
            suffixIcon={<Icon.ChevronDown size={14} />}
            options={[
              { value: '', label: t('publish.calendar.all_platforms') },
              ...FILTERABLE_PLATFORMS.map((plat) => ({ value: plat, label: platformLabel(plat) })),
            ]}
          />
          <Select
            className="ac-cal-select"
            popupClassName="ac-cal-select-popup"
            popupMatchSelectWidth={false}
            aria-label={t('publish.calendar.filter_status')}
            value={statusFilter}
            onChange={(val) => setStatusFilter(val ?? '')}
            suffixIcon={<Icon.ChevronDown size={14} />}
            options={[
              { value: '', label: t('publish.calendar.all_statuses') },
              { value: 'completed', label: t('publish.calendar.status_completed') },
              { value: 'scheduled', label: t('publish.calendar.status_scheduled') },
              { value: 'partial', label: t('publish.calendar.status_partial') },
              { value: 'failed', label: t('publish.calendar.status_failed') },
              { value: 'cancelled', label: t('publish.calendar.status_cancelled') },
            ]}
          />
        </div>

        <div className="ac-cal-nav">
          {view !== 'list' && (
            <>
              <button type="button" className="ac-cal-btn ac-cal-btn--icon" onClick={() => stepPeriod(-1)} aria-label="prev">
                <LeftOutlined />
              </button>
              <span className="ac-cal-month-label">{periodLabel}</span>
              <button type="button" className="ac-cal-btn ac-cal-btn--icon" onClick={() => stepPeriod(1)} aria-label="next">
                <RightOutlined />
              </button>
              <button type="button" className="ac-cal-btn" onClick={() => setAnchor(new Date())}>
                {t('publish.calendar.today')}
              </button>
            </>
          )}
          <div className="ac-cal-seg" role="tablist" aria-label={t('publish.calendar.view_mode')}>
            {(['month', 'week', 'list'] as CalendarView[]).map((mode) => (
              <button
                key={mode}
                type="button"
                role="tab"
                aria-selected={view === mode}
                className={view === mode ? 'active' : ''}
                onClick={() => setView(mode)}
              >
                {t(`publish.calendar.view_${mode}`)}
              </button>
            ))}
          </div>
        </div>
      </div>

      {error && (
        <p role="alert" style={{ color: 'var(--ac-error)', fontSize: 13, marginBottom: 12 }}>
          {error}
        </p>
      )}

      <div className={`ac-cal-layout${selectedRecord ? ' has-drawer' : ''}`}>
        <div className="ac-cal-surface">
          {loading ? (
            <div className="ac-cal-empty">{t('还在处理中')}</div>
          ) : view === 'list' ? (
            records.length === 0 ? (
              <div className="ac-cal-empty">{t('publish.calendar.empty')}</div>
            ) : (
              <div className="ac-cal-list">
                {records.map((rec) => (
                  <button
                    key={rec.record_id}
                    type="button"
                    className={`ac-cal-list-row${selectedId === rec.record_id ? ' selected' : ''}`}
                    onClick={() => selectRecord(rec.record_id)}
                  >
                    <span className="ac-ev-time">
                      <i className={`ac-sdot ${rec.status}`} aria-hidden />
                      {recordLocalDateTimeLabel(rec)}
                    </span>
                    <span className="ac-ev-title">{rec.title || rec.clip_id}</span>
                    <span className="ac-ev-plats">
                      {rec.platforms.map((p) => PLATFORM_ABBR[p] || p).join(' · ')}
                    </span>
                    <span className={`ac-status-pill ${rec.status}`}>
                      {t(`publish.calendar.status_${rec.status === 'submitted' ? 'submitted' : rec.status}`)}
                    </span>
                  </button>
                ))}
              </div>
            )
          ) : (
            <>
              <div className="ac-cal-weekdays">
                {weekdays.map((wd) => (
                  <div key={wd}>{wd}</div>
                ))}
              </div>
              <div className="ac-cal-grid">
                {days.map((d) => {
                  const k = dayKey(d)
                  const inMonth = d.getMonth() === anchor.getMonth()
                  const items = byDay.get(k) || []
                  return (
                    <div
                      key={k}
                      className={`ac-cal-cell${view === 'week' ? ' week-cell' : ''}${view === 'month' && !inMonth ? ' muted' : ''}`}
                    >
                      <div className="ac-cal-day-num">
                        <span>{d.getDate()}</span>
                        {k === todayStr && <span className="ac-cal-today-badge">{t('publish.calendar.today')}</span>}
                      </div>
                      {items.map((rec) => (
                        <button
                          key={rec.record_id}
                          type="button"
                          className={`ac-ev-chip${selectedId === rec.record_id ? ' selected' : ''}`}
                          onClick={() => selectRecord(rec.record_id)}
                        >
                          <div className="ac-ev-top">
                            <span className="ac-ev-time">
                              <i className={`ac-sdot ${rec.status}`} aria-hidden />
                              {recordTimeLabel(rec)}
                            </span>
                            <span className="ac-ev-plats">
                              {rec.platforms.map((p) => PLATFORM_ABBR[p] || p).join('·')}
                            </span>
                          </div>
                          <div className="ac-ev-title">{rec.title || rec.clip_id}</div>
                        </button>
                      ))}
                    </div>
                  )
                })}
              </div>
            </>
          )}
        </div>

        {selectedRecord && (
          <PublishDetailDrawer
            record={selectedRecord}
            onClose={() => selectRecord(null)}
            onRetryPlatforms={handleRetryPlatforms}
            onCancelRecord={handleCancelRecord}
            onOpenProject={(pid) => navigate(`/project/${pid}/studio`)}
            onOpenReauth={() => navigate('/settings?section=publish')}
          />
        )}
      </div>

      <div className="ac-cal-legend">
        <span><i className="ac-sdot completed" aria-hidden />{t('publish.calendar.status_completed')}</span>
        <span><i className="ac-sdot scheduled" aria-hidden />{t('publish.calendar.status_scheduled')}</span>
        <span><i className="ac-sdot partial" aria-hidden />{t('publish.calendar.status_partial')}</span>
      </div>
      {batchOpen && (
        <BatchScheduleDrawer
          open={batchOpen}
          onClose={() => setBatchOpen(false)}
          projectId={projectFilter || undefined}
          onScheduled={() => void loadRecords()}
        />
      )}
    </div>
  )
}
