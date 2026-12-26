import { t } from '../../i18n'
import { posterForTemplate } from './editingStyleMedia'
import { resolveLocalizedCopy, type TemplateCatalogItem } from './templateCatalogClient'

interface EditingStyleRemoteCardProps {
  item: TemplateCatalogItem
  locale: string
  reducedMotion: boolean
  disabled?: boolean
  installingId: string | null
  onInstall: (id: string) => void
}

export default function EditingStyleRemoteCard({
  item,
  locale,
  reducedMotion,
  disabled,
  installingId,
  onInstall,
}: EditingStyleRemoteCardProps) {
  const id = item.id
  const name = resolveLocalizedCopy(item.name, locale, id)
  const desc = resolveLocalizedCopy(item.desc, locale, '')
  const poster = posterForTemplate(id, item)
  const remoteVideo = item.preview_mp4_url || item.preview_webm_url || ''
  const busy = installingId === id
  const triggerInstall = () => {
    if (disabled || Boolean(installingId)) return
    onInstall(id)
  }
  return (
    <div
      data-style={id}
      className="studio-style-card studio-style-card--remote"
      onClick={triggerInstall}
      onMouseEnter={e => {
        if (reducedMotion || !remoteVideo) return
        const v = e.currentTarget.querySelector('video')
        if (v) { v.currentTime = 0; v.classList.add('is-playing'); void v.play().catch(() => {}) }
      }}
      onMouseLeave={e => {
        const v = e.currentTarget.querySelector('video')
        if (v) { v.pause(); v.classList.remove('is-playing') }
      }}
    >
      <div className="studio-style-thumb">
        <img src={poster} alt="" />
        {remoteVideo ? (
          <video muted loop playsInline preload="metadata" poster={poster} src={remoteVideo} aria-hidden="true" />
        ) : null}
        <span className="studio-style-badge">{item.badge ? item.badge.toUpperCase() : t('editing_style.remote_badge')}</span>
        {remoteVideo ? <span className="studio-style-mark" aria-hidden="true">{t('editing_style.preview_mark')}</span> : null}
        <button
          type="button"
          className="studio-style-preview-btn studio-style-install-btn"
          data-testid="remote-style-install-btn"
          disabled={disabled || Boolean(installingId)}
          onClick={event => {
            event.stopPropagation()
            triggerInstall()
          }}
        >
          {busy ? t('editing_style.installing') : `↓ ${t('styles_lib.action_get')}`}
        </button>
      </div>
      <div className="studio-style-name">{name}</div>
      <div className="studio-style-desc">{desc}</div>
    </div>
  )
}
