import { t } from '../../i18n'
import { platformLabel } from '../../publish/uploadPost'
import type { PlatformResult } from '../../publish/uploadPostApi'
import { Btn, ProgressLine, StatusDot } from '../../ui'
import { openExternalLink } from '../../utils/externalLinks'
import type { PublishPhase } from './publishHelpers'

interface PublishStatusSectionProps {
  ready: boolean
  busy: boolean
  savingFile: boolean
  targetConfirmed: boolean
  selectedCount: number
  submitBlocked?: boolean
  preflightBlocked?: boolean
  when: 'now' | 'later'
  phase: PublishPhase
  percent: number
  summary: string | null
  results: PlatformResult[]
  error: string | null
  pendingRecovery: boolean
  hasActiveTracks: boolean
  onPublish: () => void
  onRetryPending: () => void
  onViewHistory: () => void
  onViewCalendar?: () => void
}

export default function PublishStatusSection({
  ready,
  busy,
  savingFile,
  targetConfirmed,
  selectedCount,
  submitBlocked = false,
  preflightBlocked = false,
  when,
  phase,
  percent,
  summary,
  results,
  error,
  pendingRecovery,
  hasActiveTracks,
  onPublish,
  onRetryPending,
  onViewHistory,
  onViewCalendar,
}: PublishStatusSectionProps) {
  return (
    <>
      {busy && <div style={{ marginTop: 16 }}><ProgressLine percent={percent} /></div>}
      {summary && <p style={{ marginTop: 12, color: 'var(--ac-sub)', fontSize: 13 }}>{summary}</p>}
      {results.length > 0 && (
        <div style={{ marginTop: 8 }}>
          {results.map((r) => {
            const tone = r.skipped ? 'muted' : r.success ? 'ok' : 'error'
            const note = r.skipped
              ? t('该平台未连接，已跳过')
              : r.fallback_to_inbox
                ? t('进了 TikTok 收件箱，需要在 App 里再发一次')
                : (r.error || r.message || '')
            return (
              <div key={r.platform} style={{ display: 'flex', justifyContent: 'space-between', gap: 12, alignItems: 'center', padding: '10px 0', borderTop: '1px solid var(--ac-line)' }}>
                <StatusDot tone={tone} label={<>{platformLabel(r.platform || '')}{note ? <span style={{ color: 'var(--ac-muted)' }}> · {note}</span> : null}</>} />
                {r.url && (
                  <a href={r.url} onClick={(e) => { e.preventDefault(); void openExternalLink(r.url!) }} style={{ color: 'var(--ac-accent)', fontSize: 13 }}>{t('打开链接')}</a>
                )}
              </div>
            )
          })}
        </div>
      )}
      {error && <p role="alert" style={{ marginTop: 12, color: 'var(--ac-error)', fontSize: 13 }}>{error}</p>}

      {(ready || (pendingRecovery && hasActiveTracks) || phase === 'done' || phase === 'partial' || phase === 'scheduled') && (
        <div className="publish-submit">
          {pendingRecovery && hasActiveTracks ? (
            <Btn variant="cta" loading={phase === 'running' || phase === 'waiting'} disabled={savingFile} onClick={onRetryPending}>
              {t('重试')}
            </Btn>
          ) : ready && phase !== 'done' && phase !== 'partial' && phase !== 'scheduled' ? (
            <Btn variant="cta" loading={phase === 'running' || phase === 'waiting'} disabled={!targetConfirmed || !selectedCount || savingFile || submitBlocked || preflightBlocked} onClick={onPublish}>
              {when === 'later' ? t('排期发布') : t('开始发布')}
            </Btn>
          ) : null}
          {(phase === 'done' || phase === 'partial' || phase === 'scheduled') && (
            <>
              {onViewCalendar && <Btn variant="cta" onClick={onViewCalendar}>{t('publish.composer.view_calendar')}</Btn>}
              <Btn onClick={onViewHistory}>{t('查看发布记录')}</Btn>
            </>
          )}
        </div>
      )}
    </>
  )
}
