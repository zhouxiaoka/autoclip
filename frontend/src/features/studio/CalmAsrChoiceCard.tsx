import { useState } from 'react'
import { t } from '../../i18n'
import { Btn } from '../../ui'
import { CLOUD_TRANSCRIPTION_DESTINATION, type CloudAsrCandidate } from './importReadiness'

export interface CalmAsrChoiceCardProps {
  busy: boolean
  cloudCandidate?: CloudAsrCandidate | null
  visionAvailable?: boolean
  hasWhisperInstall?: boolean
  hasSubtitle?: boolean
  onEnableCloud?: (candidate: CloudAsrCandidate) => Promise<void>
  onInstallLocal: () => void
  onAttachSrt: () => void
  onOpenCloudSettings: (destination: string) => void
  onSkipTranscription?: () => void
}

/**
 * On-demand Calm Premium ASR choice card shown ONLY when a user attaches a subtitle-less
 * local video or resolves a subtitle-less URL and no ready ASR is configured.
 *
 * Uses soft, warm hairline borders (no heavy solid black borders) and always offers a
 * non-blocking visual-first escape hatch when a vision-capable model is available.
 */
export default function CalmAsrChoiceCard({
  busy,
  cloudCandidate,
  visionAvailable = false,
  hasWhisperInstall = true,
  hasSubtitle = false,
  onEnableCloud,
  onInstallLocal,
  onAttachSrt,
  onOpenCloudSettings,
  onSkipTranscription,
}: CalmAsrChoiceCardProps) {
  const [enablingCloud, setEnablingCloud] = useState(false)

  const handleEnableCloud = async () => {
    if (busy || enablingCloud) return
    if (cloudCandidate && onEnableCloud) {
      setEnablingCloud(true)
      try {
        await onEnableCloud(cloudCandidate)
      } finally {
        setEnablingCloud(false)
      }
      return
    }
    onOpenCloudSettings(CLOUD_TRANSCRIPTION_DESTINATION)
  }

  return (
    <div
      className="ac-calm-asr-card"
      data-testid="calm-asr-choice-card"
      role="region"
      aria-label={t('选择字幕转写方式')}
      style={{
        border: '1px solid var(--ac-line, rgba(24, 24, 27, 0.10))',
        borderRadius: 12,
        background: 'var(--ac-surface-soft, rgba(250, 248, 245, 0.92))',
        padding: '14px 16px',
        marginTop: 10,
        boxShadow: '0 1px 3px rgba(24, 24, 27, 0.04)',
      }}
    >
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'baseline', gap: 8, marginBottom: 10, flexWrap: 'wrap' }}>
        <strong style={{ fontSize: 13.5, fontWeight: 600, color: 'var(--ac-ink, #1f1f24)' }}>
          {t('选择字幕转写方式')}
        </strong>
        <span style={{ fontSize: 12, color: 'var(--ac-muted, #6b6b76)' }}>
          {t('当前素材不含字幕，选一种转写方式即可继续')}
        </span>
      </div>

      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(210px, 1fr))', gap: 10 }}>
        {/* Option 1: Cloud ASR (Recommended) — soft warm hairline + subtle tonal elevation, NO black border */}
        <div
          data-testid="calm-asr-option-cloud"
          style={{
            border: '1px solid var(--ac-line-strong, rgba(161, 130, 92, 0.28))',
            borderRadius: 10,
            background: 'var(--ac-panel, rgba(255, 253, 250, 0.96))',
            padding: '11px 13px',
            display: 'flex',
            flexDirection: 'column',
            justifyContent: 'space-between',
            gap: 8,
          }}
        >
          <div>
            <div style={{ fontSize: 13, fontWeight: 600, color: 'var(--ac-ink, #1f1f24)' }}>
              {t('云端转写（免安装 · 推荐）')}
            </div>
            <div style={{ fontSize: 12, color: 'var(--ac-muted, #6b6b76)', marginTop: 3 }}>
              {cloudCandidate
                ? `${cloudCandidate.provider_name} · ${cloudCandidate.model}`
                : t('免下载大模型，连接支持语音转写的服务商即可直用')}
            </div>
          </div>
          <div>
            <Btn
              size="sm"
              variant="cta"
              disabled={busy || enablingCloud}
              loading={enablingCloud}
              data-testid="calm-asr-cloud-btn"
              onClick={() => void handleEnableCloud()}
            >
              {cloudCandidate ? t('立即启用') : t('改用云端转写')}
            </Btn>
          </div>
        </div>

        {/* Option 2: Local Whisper (Free · Offline) */}
        {hasWhisperInstall && (
          <div
            data-testid="calm-asr-option-local"
            style={{
              border: '1px solid var(--ac-line, rgba(24, 24, 27, 0.09))',
              borderRadius: 10,
              background: 'var(--ac-panel, rgba(255, 255, 255, 0.85))',
              padding: '11px 13px',
              display: 'flex',
              flexDirection: 'column',
              justifyContent: 'space-between',
              gap: 8,
            }}
          >
            <div>
              <div style={{ fontSize: 13, fontWeight: 600, color: 'var(--ac-ink, #1f1f24)' }}>
                {t('本机转写（免费 · 离线）')}
              </div>
              <div style={{ fontSize: 12, color: 'var(--ac-muted, #6b6b76)', marginTop: 3 }}>
                {t('一键安装本地 Whisper（base 约 145 MB），音频不上传')}
              </div>
            </div>
            <div>
              <Btn
                size="sm"
                disabled={busy || enablingCloud}
                data-testid="calm-asr-local-btn"
                onClick={onInstallLocal}
              >
                {t('一键安装')}
              </Btn>
            </div>
          </div>
        )}
      </div>

      {/* Subtle inline footer actions: upload SRT + visual-first non-blocking escape hatch */}
      <div style={{ display: 'flex', alignItems: 'center', gap: 16, marginTop: 10, flexWrap: 'wrap', fontSize: 12.5 }}>
        <button
          type="button"
          className="studio-link"
          data-testid="calm-asr-upload-srt-btn"
          disabled={busy || enablingCloud}
          onClick={onAttachSrt}
        >
          {t(hasSubtitle ? '更换字幕' : '已有 SRT？直接上传')}
        </button>

        {visionAvailable && onSkipTranscription && (
          <button
            type="button"
            className="studio-link"
            style={{ color: 'var(--ac-muted, #6b6b76)', fontSize: 12 }}
            data-testid="calm-asr-skip-visual-btn"
            disabled={busy || enablingCloud}
            onClick={onSkipTranscription}
          >
            {t('无语音 / 游戏纯画面？跳过转写（不含字幕）')}
          </button>
        )}
      </div>
    </div>
  )
}
