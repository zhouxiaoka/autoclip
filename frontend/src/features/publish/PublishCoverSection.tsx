import { t } from '../../i18n'
import type { CoverView } from '../../publish/coverApi'
import { Btn, Row } from '../../ui'
import { coverPlatform } from './publishHelpers'

interface PublishCoverSectionProps {
  selected: string[]
  cover: CoverView | null
  coverImage?: string | null
  coverTitle: string
  coverSubtitle: string
  coverBadge: string
  coverBusy: boolean
  coverHint: string | null
  targetConfirmed: boolean
  busy: boolean
  onCoverTitleChange: (value: string) => void
  onCoverSubtitleChange: (value: string) => void
  onCoverBadgeChange: (value: string) => void
  onGenerateCover: () => void
  onOpenSettings: () => void
}

export default function PublishCoverSection({
  selected,
  cover,
  coverImage,
  coverTitle,
  coverSubtitle,
  coverBadge,
  coverBusy,
  coverHint,
  targetConfirmed,
  busy,
  onCoverTitleChange,
  onCoverSubtitleChange,
  onCoverBadgeChange,
  onGenerateCover,
  onOpenSettings,
}: PublishCoverSectionProps) {
  return (
    <Row stack label={t('封面')} hint={t('生图失败或未生成时，投稿会自动截帧，不会卡住发布。')}>
      <div style={{ display: 'flex', flexDirection: 'column', gap: 12, width: '100%' }}>
        <div style={{
          width: '100%',
          maxWidth: 360,
          aspectRatio: coverPlatform(selected) === 'douyin' ? '9 / 16' : '16 / 9',
          background: 'var(--ac-thumb)',
          borderRadius: 12,
          overflow: 'hidden',
          border: '1px solid var(--ac-line)',
        }}>
          {cover?.url ? (
            <img src={coverImage || undefined} alt={t('封面')} style={{ width: '100%', height: '100%', objectFit: 'cover', display: 'block' }} />
          ) : (
            <div style={{ height: '100%', display: 'grid', placeItems: 'center', color: 'var(--ac-muted)', fontSize: 13 }}>
              {coverBusy ? t('正在生成封面') : t('还没有封面')}
            </div>
          )}
        </div>
        <input className="ac-input" aria-label={t('封面标题')} placeholder={t('封面标题')} value={coverTitle} onChange={(e) => onCoverTitleChange(e.target.value)} />
        <input className="ac-input" aria-label={t('封面副标题')} placeholder={t('封面副标题')} value={coverSubtitle} onChange={(e) => onCoverSubtitleChange(e.target.value)} />
        <input className="ac-input" aria-label={t('封面角标')} placeholder={t('封面角标')} value={coverBadge} onChange={(e) => onCoverBadgeChange(e.target.value)} />
        <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
          <Btn size="sm" loading={coverBusy} disabled={!targetConfirmed || busy} onClick={onGenerateCover}>
            {cover?.url ? t('重新生成封面') : t('生成封面')}
          </Btn>
          <Btn size="sm" onClick={onOpenSettings}>{t('封面设置')}</Btn>
        </div>
        {coverHint && <p style={{ margin: 0, color: 'var(--ac-sub)', fontSize: 12.5 }}>{coverHint}</p>}
        {cover?.method === 'frame' && !coverHint && (
          <p style={{ margin: 0, color: 'var(--ac-sub)', fontSize: 12.5 }}>{t('当前是截帧封面')}</p>
        )}
      </div>
    </Row>
  )
}
