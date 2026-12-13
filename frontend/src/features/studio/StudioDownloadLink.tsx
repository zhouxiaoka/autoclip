import { useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { acToast } from '../../ui/toast'
import { studioDownloadRequested, observeStudioDownload, type VariantProperties } from '../../analytics/studio'
import { captureStudioException, classifyNativeDownloadError } from '../../desktop/sentry'
import { Icon } from '../../ui'
import { studioApi } from './api'
import { isDesktopDownload, revealInFolder, saveLocalFile, saveStudioExport } from './nativeDownload'
import { markOutputTaken } from './overrides'

export default function StudioDownloadLink({ projectId, jobId, draftId, className = 'studio-link', onSaved, variant }: {
  projectId: string; jobId: string; draftId?: string; className?: string; onSaved?: () => void
  /** Enum summary of the output variant being downloaded, for delivery analytics. */
  variant?: VariantProperties
}) {
  const { t } = useTranslation()
  const pending = useRef(false)
  const [busy, setBusy] = useState(false)
  const [savedPath, setSavedPath] = useState('')
  const [menuOpen, setMenuOpen] = useState(false)

  const triggerPackagedDownload = async (event?: React.MouseEvent) => {
    setMenuOpen(false)
    if (!isDesktopDownload()) {
      markOutputTaken(projectId)
      studioDownloadRequested(projectId, jobId, variant)
      onSaved?.()
      if (!event) {
        const a = document.createElement('a')
        a.href = studioApi.video(projectId, jobId, true)
        a.download = ''
        document.body.appendChild(a)
        a.click()
        a.remove()
      }
      return
    }
    event?.preventDefault()
    if (pending.current) return
    pending.current = true
    setBusy(true)
    try {
      const localPath = await observeStudioDownload(() => saveStudioExport(projectId, jobId), projectId, jobId, variant)
      if (localPath) setSavedPath(localPath)
      markOutputTaken(projectId)
      acToast.success(t('已保存到下载文件夹'))
      onSaved?.()
    } catch (error) {
      const code = classifyNativeDownloadError(error)
      if (code === 'http_404' || code === 'empty_media') {
        acToast.error(t('成片尚未完成或不存在，请返回项目重新导出'))
      } else {
        captureStudioException(error, 'native_download', code)
        acToast.error(t('下载失败，请稍后重试'))
      }
    } finally {
      pending.current = false
      setBusy(false)
    }
  }

  const triggerDirectDownload = async (apiPath: string, browserUrl: string) => {
    setMenuOpen(false)
    if (!isDesktopDownload()) {
      markOutputTaken(projectId)
      const a = document.createElement('a')
      a.href = browserUrl
      a.download = ''
      document.body.appendChild(a)
      a.click()
      a.remove()
      onSaved?.()
      return
    }
    if (pending.current) return
    pending.current = true
    setBusy(true)
    try {
      const localPath = await saveLocalFile(apiPath)
      if (localPath) setSavedPath(localPath)
      markOutputTaken(projectId)
      acToast.success(t('已保存到下载文件夹'))
      onSaved?.()
    } catch (error) {
      const code = classifyNativeDownloadError(error)
      if (code === 'http_404' || code === 'empty_media') {
        acToast.error(t('成片尚未完成或不存在，请返回项目重新导出'))
      } else {
        captureStudioException(error, 'native_download', code)
        acToast.error(t('下载失败，请稍后重试'))
      }
    } finally {
      pending.current = false
      setBusy(false)
    }
  }

  const mainLink = (
    <a
      className={className}
      href={studioApi.video(projectId, jobId, true)}
      download
      aria-busy={busy}
      aria-disabled={busy}
      onClick={event => triggerPackagedDownload(event)}
    >
      {t('下载成片')}
    </a>
  )

  return <>
    {draftId ? (
      <div
        className="studio-download-split has-menu"
        onBlur={event => {
          if (!event.currentTarget.contains(event.relatedTarget)) setMenuOpen(false)
        }}
        onKeyDown={event => {
          if (event.key === 'Escape') setMenuOpen(false)
        }}
      >
        {mainLink}
        <button
          type="button"
          className="studio-download-caret"
          aria-label={t('studio.clean_export.more_downloads')}
          aria-expanded={menuOpen}
          data-testid="download-split-caret"
          disabled={busy}
          onClick={() => setMenuOpen(v => !v)}
        >
          <Icon.ChevronDown size={13} />
        </button>
        {menuOpen && (
          <div className="studio-download-menu" role="menu" data-testid="download-split-menu">
            <button
              type="button"
              role="menuitem"
              className="studio-download-menu-item"
              onClick={() => { void triggerPackagedDownload() }}
            >
              {t('studio.clean_export.download_packaged')}
            </button>
            <button
              type="button"
              role="menuitem"
              className="studio-download-menu-item"
              data-testid="download-clean-source-item"
              onClick={() => {
                void triggerDirectDownload(
                  `/studio/${encodeURIComponent(projectId)}/drafts/${encodeURIComponent(draftId)}/clean-video?download=true`,
                  studioApi.cleanVideo(projectId, draftId, true),
                )
              }}
            >
              {t('studio.clean_export.download_clean_source')}
            </button>
            <button
              type="button"
              role="menuitem"
              className="studio-download-menu-item"
              data-testid="download-srt-item"
              onClick={() => {
                void triggerDirectDownload(
                  `/studio/${encodeURIComponent(projectId)}/drafts/${encodeURIComponent(draftId)}/subtitles.srt`,
                  studioApi.draftSrt(projectId, draftId),
                )
              }}
            >
              {t('studio.clean_export.download_srt')}
            </button>
          </div>
        )}
      </div>
    ) : mainLink}
    {savedPath && (
      <button
        type="button"
        className="studio-link studio-reveal-link"
        data-testid="reveal-in-folder-btn"
        onClick={() => void revealInFolder(savedPath).catch(() => acToast.error(t('无法打开所在文件夹')))}
      >
        {t('打开所在文件夹')}
      </button>
    )}
  </>
}
