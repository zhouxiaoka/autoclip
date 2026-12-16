import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { platformLabel } from '../../publish/uploadPost'
import type { UnifiedPublishRecord } from '../../publish/publishRecordsApi'
import { studioApi } from '../studio/api'
import { openExternalLink } from '../../utils/externalLinks'

interface PublishDetailDrawerProps {
  record: UnifiedPublishRecord
  onClose: () => void
  onRetryPlatforms: (record: UnifiedPublishRecord, platforms?: string[]) => Promise<void>
  onCancelRecord: (record: UnifiedPublishRecord) => Promise<void>
  onOpenProject: (projectId: string) => void
  onOpenReauth?: () => void
}

function statusLabelKey(status: string): string {
  if (status === 'completed') return 'publish.calendar.status_completed'
  if (status === 'scheduled') return 'publish.calendar.status_scheduled'
  if (status === 'partial') return 'publish.calendar.status_partial'
  if (status === 'failed') return 'publish.calendar.status_failed'
  if (status === 'cancelled') return 'publish.calendar.status_cancelled'
  if (status === 'interrupted') return 'publish.calendar.status_interrupted'
  return 'publish.calendar.status_submitted'
}

export function formatDateTime(raw?: unknown): string {
  if (raw == null || raw === '') return '—'
  const text = typeof raw === 'string' ? raw : String(raw)
  const dt = new Date(typeof raw === 'number' ? raw : text)
  if (Number.isNaN(dt.getTime())) return text.slice(0, 16).replace('T', ' ')
  const pad = (n: number) => String(n).padStart(2, '0')
  return `${dt.getFullYear()}-${pad(dt.getMonth() + 1)}-${pad(dt.getDate())} ${pad(dt.getHours())}:${pad(dt.getMinutes())}`
}

export default function PublishDetailDrawer({
  record,
  onClose,
  onRetryPlatforms,
  onCancelRecord,
  onOpenProject,
  onOpenReauth,
}: PublishDetailDrawerProps) {
  const { t } = useTranslation()
  const [busyKey, setBusyKey] = useState<string | null>(null)

  const failedPlatforms = record.results
    .filter((r) => r.status === 'failed')
    .map((r) => r.platform)
  const needsReauth = record.results.some((r) =>
    r.status === 'failed'
    && /token|expired|unauthoriz|auth|reconnect|授权|过期|重新连接|失效/i.test(String(r.error || '')),
  )
  const canRetryAllFailed =
    failedPlatforms.length > 0 || record.status === 'failed' || record.status === 'interrupted'
  const canCancel = record.status === 'scheduled'
  const canDelete =
    record.status === 'failed'
    || record.status === 'partial'
    || record.status === 'partial_failed'
    || record.status === 'interrupted'
    || record.status === 'cancelled'

  const runAction = async (key: string, fn: () => Promise<void>) => {
    setBusyKey(key)
    try {
      await fn()
    } finally {
      setBusyKey(null)
    }
  }

  return (
    <aside className="ac-cal-drawer" aria-label={t('publish.calendar.detail_drawer')}>
      <div className="ac-drawer-top">
        <span className={`ac-status-pill ${record.status}`}>
          <i className={`ac-sdot ${record.status}`} aria-hidden />
          {t(statusLabelKey(record.status))}
        </span>
        <button
          type="button"
          className="ac-pr-btn"
          onClick={onClose}
          aria-label={t('publish.calendar.close')}
        >
          {t('publish.calendar.close')}
        </button>
      </div>

      {record.output_variant_id && (
        <div className="ac-drawer-thumb">
          <img
            src={studioApi.variantCover(record.project_id, record.output_variant_id)}
            alt=""
            onError={(e) => {
              const box = e.currentTarget.parentElement
              if (box) box.style.display = 'none'
            }}
          />
        </div>
      )}

      <h2 className="ac-drawer-title">{record.title || record.clip_id}</h2>

      <div className="ac-drawer-meta">
        <div>
          <span>{t('publish.calendar.project')}</span>
          {record.project_name || record.project_id}
        </div>
        <div>
          <span>{t('可见范围')}</span>
          {record.visibility === 'public' ? t('公开') : t('仅自己')}
        </div>
        <div>
          <span>{record.mode === 'scheduled' ? t('publish.calendar.scheduled_time') : t('publish.calendar.submitted_time')}</span>
          {formatDateTime(record.scheduled_at || record.created_at)}
        </div>
        <div>
          <span>{t('publish.calendar.last_synced')}</span>
          {formatDateTime(record.last_synced_at)}
        </div>
      </div>

      <div>
        <div style={{ fontSize: 12, fontWeight: 600, color: 'var(--ac-sub)', marginBottom: 8 }}>
          {t('publish.calendar.platform_breakdown')}
        </div>
        <div className="ac-plat-rows">
          {record.results.map((item) => {
            const isFail = item.status === 'failed'
            return (
              <div key={item.platform} className={`ac-plat-row${isFail ? ' fail' : ''}`}>
                <div style={{ minWidth: 0 }}>
                  <div className="ac-pr-name">
                    <i className={`ac-sdot ${item.status}`} aria-hidden />
                    {platformLabel(item.platform)}
                  </div>
                  <div className="ac-pr-sub">
                    {item.error || t(statusLabelKey(item.status))}
                  </div>
                </div>
                {item.url ? (
                  <button
                    type="button"
                    className="ac-pr-btn"
                    onClick={() => void openExternalLink(item.url!)}
                  >
                    {t('打开链接')} ↗
                  </button>
                ) : isFail ? (
                  <button
                    type="button"
                    className="ac-pr-btn retry"
                    disabled={busyKey !== null}
                    onClick={() => void runAction(`retry:${item.platform}`, () => onRetryPlatforms(record, [item.platform]))}
                  >
                    {busyKey === `retry:${item.platform}` ? t('处理中') : t('publish.calendar.retry_one')}
                  </button>
                ) : null}
              </div>
            )
          })}
        </div>
      </div>

      <div className="ac-drawer-foot">
        {needsReauth && onOpenReauth && (
          <button
            type="button"
            className="ac-pr-btn"
            disabled={busyKey !== null}
            onClick={onOpenReauth}
          >
            {t('publish.calendar.reauth_btn')}
          </button>
        )}
        {canRetryAllFailed && (
          <button
            type="button"
            className="ac-pr-btn retry"
            disabled={busyKey !== null}
            onClick={() =>
              void runAction('retry:failed', () =>
                onRetryPlatforms(record, failedPlatforms.length ? failedPlatforms : undefined),
              )
            }
          >
            {busyKey === 'retry:failed' ? t('处理中') : t('publish.calendar.retry_failed')}
          </button>
        )}
        {(canCancel || canDelete) && (
          <button
            type="button"
            className="ac-btn-danger-ghost"
            disabled={busyKey !== null}
            onClick={() => void runAction('cancel', () => onCancelRecord(record))}
          >
            {busyKey === 'cancel'
              ? t('处理中')
              : canCancel
                ? t('publish.calendar.cancel_schedule')
                : t('publish.calendar.delete_record')}
          </button>
        )}
        <button
          type="button"
          className="ac-btn-neutral"
          onClick={() => onOpenProject(record.project_id)}
        >
          {t('publish.calendar.open_studio')}
        </button>
      </div>
    </aside>
  )
}
