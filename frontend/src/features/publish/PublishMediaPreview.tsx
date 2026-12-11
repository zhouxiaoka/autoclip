import { t } from '../../i18n'
import { projectApi } from '../../services/api'
import { Btn } from '../../ui'

interface PublishMediaPreviewProps {
  projectId: string
  clipId: string
  clipTitle: string
  coverImage?: string | null
  savingFile: boolean
  busy: boolean
  onDownload: () => void
}

export default function PublishMediaPreview({
  projectId,
  clipId,
  clipTitle,
  coverImage,
  savingFile,
  busy,
  onDownload,
}: PublishMediaPreviewProps) {
  return (
    <section className="publish-media" aria-label={t('视频预览')}>
      <video
        key={clipId}
        controls
        playsInline
        preload="metadata"
        aria-label={clipTitle || t('视频预览')}
        src={projectApi.getClipVideoUrl(projectId, clipId)}
        poster={coverImage || undefined}
      />
      <div className="publish-media-info">
        <h2>{clipTitle || t('切片')}</h2>
        <Btn size="sm" loading={savingFile} disabled={busy} onClick={onDownload}>
          {t('下载成片')}
        </Btn>
      </div>
    </section>
  )
}
