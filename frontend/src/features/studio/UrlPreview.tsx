import { t } from '../../i18n'
import { Btn, Skeleton } from '../../ui'
import { estimate } from './etaModel'
import {
  transcriptionEtaMinutes,
  type PreviewRouteKind,
} from './importReadiness'
import { VISUAL_SOURCE_TOO_LONG_MESSAGE } from './planningCopy'
import { FIRST_WINDOW_END_SEC } from './types'
import type { VideoChapter } from './smartRange'

export type UrlInspectPreview = {
  title?: string | null
  duration?: number | null
  duration_sec?: number | null
  chapters?: VideoChapter[]
  thumbnail?: string | null
  has_manual_subtitle?: boolean
  has_auto_subtitle?: boolean
  has_audio?: boolean | null
  preview_route: PreviewRouteKind
  recommended_analysis?: 'subtitle' | 'visual'
  warn_visual_too_long?: boolean
  language?: string | null
  max_height?: number | null
}

function fmtDuration(sec: number | null | undefined): string {
  if (sec == null || !(sec > 0)) return '—'
  const total = Math.round(sec)
  const h = Math.floor(total / 3600)
  const m = Math.floor((total % 3600) / 60)
  const s = total % 60
  if (h > 0) return `${h}:${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')}`
  return `${m}:${String(s).padStart(2, '0')}`
}

function routeCompactCopy(preview: UrlInspectPreview, etaMin: number | null): string {
  const route = preview.preview_route
  if (route === 'platform_subtitle') {
    return etaMin != null
      ? `${t('有平台字幕')} · ${t('约 {{minutes}} 分钟', { minutes: etaMin })}`
      : t('有平台字幕，不需要本地转写')
  }
  if (route === 'visual') {
    return etaMin != null
      ? `${t('无音轨，只能按画面制作（需视觉模型）')} · ${t('约 {{minutes}} 分钟', { minutes: etaMin })}`
      : t('无音轨，只能按画面制作（需视觉模型）')
  }
  const n = transcriptionEtaMinutes(preview.duration)
  if (etaMin != null) {
    return n != null
      ? `${t('无字幕，本地转写约 {{minutes}} 分钟', { minutes: n })} · ${t('预计总耗时约 {{minutes}} 分钟', { minutes: etaMin })}`
      : t('预计总耗时约 {{minutes}} 分钟', { minutes: etaMin })
  }
  return n != null
    ? t('无字幕，本地转写约 {{minutes}} 分钟', { minutes: n })
    : t('无字幕，需要本地转写')
}

/** Total preview ETA minutes. local_transcription includes ASR + generation. */
export function totalPreviewEtaMinutes(
  durationSec: number | null | undefined,
  route: PreviewRouteKind,
): number | null {
  if (durationSec == null || !(durationSec > 0)) return null
  const gen = estimate('dashscope', durationSec / 60, 1, 0).etaMin
  if (route !== 'local_transcription') return gen ?? null
  const asr = transcriptionEtaMinutes(durationSec)
  if (asr == null && gen == null) return null
  // Never show a total shorter than the transcription line when ASR ETA is known.
  if (asr == null) return gen
  if (gen == null) return asr
  return asr + gen
}

/** T2: gate the first-30-min tip on no success history and source longer than 30 min. */
export function shouldSuggestFirstWindow(
  hasSuccessHistory: boolean,
  durationSec: number | null | undefined,
  endSec: number = FIRST_WINDOW_END_SEC,
): boolean {
  if (hasSuccessHistory) return false
  return typeof durationSec === 'number' && durationSec > endSec
}

export default function UrlPreview({
  preview,
  loading,
  busy = false,
  settled = true,
  needsTranscriptionInstall,
  installing,
  onInstallTranscription,
  onConfirm,
  onConfirmFirstWindow,
  onConfirmFull,
  onDismiss,
  confirmLabel,
  suggestFirstWindow,
  rangeManaged = false,
}: {
  preview: UrlInspectPreview | null
  loading?: boolean
  busy?: boolean
  settled?: boolean
  needsTranscriptionInstall?: boolean
  installing?: boolean
  onInstallTranscription?: () => void
  onConfirm?: () => void
  onConfirmFirstWindow?: () => void
  onConfirmFull?: () => void
  onDismiss?: () => void
  confirmLabel?: string
  suggestFirstWindow?: boolean
  /** True when SmartRangePicker already manages range selection for this URL; hides duplicate first-30m / full-video controls. */
  rangeManaged?: boolean
}) {
  if (loading) {
    return (
      <div className="studio-url-preview ac-launcher-preview is-loading" data-testid="url-preview-loading" role="status" aria-busy="true" aria-label={t('正在读取视频信息…')}>
        <div style={{ display: 'flex', alignItems: 'center', gap: 12, width: '100%' }}>
          <Skeleton width={76} height={44} radius={8} />
          <div style={{ flex: 1, minWidth: 0, display: 'flex', flexDirection: 'column', gap: 6 }}>
            <Skeleton variant="text" width="64%" height={14} />
            <Skeleton variant="text" width="38%" height={12} />
          </div>
          <span className="studio-muted" style={{ fontSize: 12, flex: 'none' }}>{t('正在读取视频信息…')}</span>
        </div>
      </div>
    )
  }
  if (!preview) return null
  const etaMinutes = totalPreviewEtaMinutes(preview.duration ?? null, preview.preview_route)
  const showFirstWindow = Boolean(!rangeManaged && suggestFirstWindow && onConfirmFirstWindow && onConfirmFull)
  const showLongLocalAsrTip = Boolean(
    !rangeManaged
    && !showFirstWindow
    && preview.preview_route === 'local_transcription'
    && typeof preview.duration === 'number'
    && preview.duration > FIRST_WINDOW_END_SEC
    && onConfirmFirstWindow,
  )
  const hasSecondaryActions = Boolean(needsTranscriptionInstall || showFirstWindow || onConfirm || showLongLocalAsrTip)
  const titleText = preview.title || t('未命名视频')
  return (
    <div className="studio-url-preview ac-launcher-preview" data-testid="url-preview" role="region" aria-label={t('视频预览')}>
      <div className="studio-url-preview-main ac-launcher-preview-row">
        {preview.thumbnail ? (
          <img className="studio-url-preview-thumb" src={preview.thumbnail} alt="" referrerPolicy="no-referrer" />
        ) : (
          <div className="studio-url-preview-thumb is-empty" aria-hidden />
        )}
        <div className="studio-url-preview-meta ac-launcher-preview-info">
          <b className="studio-url-preview-title" title={titleText}>{titleText}</b>
          <div className="ac-launcher-preview-pills">
            {preview.duration != null && preview.duration > 0 && (
              <span className="ac-launcher-preview-pill ac-launcher-preview-pill--mono">{fmtDuration(preview.duration)}</span>
            )}
            <span className={`ac-launcher-preview-pill${preview.preview_route === 'platform_subtitle' ? ' is-fast' : ''}`}>
              {routeCompactCopy(preview, etaMinutes)}
            </span>
          </div>
        </div>
        {onDismiss && (
          <div className="ac-launcher-preview-dismiss">
            <Btn size="sm" variant="text" onClick={onDismiss}>{t('换一个链接')}</Btn>
          </div>
        )}
      </div>
      {(preview.warn_visual_too_long || showLongLocalAsrTip) && (
        <div className="ac-launcher-preview-notes">
          {preview.warn_visual_too_long && (
            <p className="studio-url-preview-warn" role="note">{t(VISUAL_SOURCE_TOO_LONG_MESSAGE)}</p>
          )}
          {showLongLocalAsrTip && (
            <p className="studio-url-preview-warn" role="note" data-testid="long-local-asr-tip">{t('视频超过 30 分钟且需要本地转写，低配电脑耗时较长；可先处理前 30 分钟，或在设置中改用 base 模型 / 云端转写。')}</p>
          )}
        </div>
      )}
      {showFirstWindow && (
        <div className="studio-first-window" role="status" data-testid="t2-first-window-prompt">
          <p className="studio-muted">{t('第一次建议先试 30 分钟以内，确认模型配置没问题')}</p>
        </div>
      )}
      {hasSecondaryActions && (
        <div className="studio-actions studio-url-preview-actions">
          {needsTranscriptionInstall && (
            <Btn size="sm" variant="cta" loading={installing} disabled={installing} onClick={onInstallTranscription}>
              {t('安装转写')}
            </Btn>
          )}
          {showFirstWindow ? (
            <>
              <Btn size="sm" variant={needsTranscriptionInstall ? 'default' : 'cta'} loading={busy} disabled={needsTranscriptionInstall || busy || !settled} onClick={onConfirmFirstWindow} data-testid="t2-window-partial">
                {t('只处理前 30 分钟')}
              </Btn>
              <Btn size="sm" variant="default" disabled={needsTranscriptionInstall || busy || !settled} onClick={onConfirmFull} data-testid="t2-window-full">
                {t('处理全片')}
              </Btn>
            </>
          ) : onConfirm ? (
            <>
              <Btn size="sm" variant={needsTranscriptionInstall ? 'default' : 'cta'} loading={busy} disabled={needsTranscriptionInstall || busy || !settled} onClick={onConfirm}>
                {confirmLabel || t('确认并开始下载')}
              </Btn>
              {showLongLocalAsrTip && (
                <Btn size="sm" variant="default" disabled={needsTranscriptionInstall || busy || !settled} onClick={onConfirmFirstWindow} data-testid="long-local-window-partial">
                  {t('只处理前 30 分钟')}
                </Btn>
              )}
            </>
          ) : showLongLocalAsrTip ? (
            <Btn size="sm" variant="default" disabled={needsTranscriptionInstall || busy || !settled} onClick={onConfirmFirstWindow} data-testid="long-local-window-partial">
              {t('只处理前 30 分钟')}
            </Btn>
          ) : null}
        </div>
      )}
    </div>
  )
}
