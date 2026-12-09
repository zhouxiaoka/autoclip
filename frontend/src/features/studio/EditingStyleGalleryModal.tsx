import { Modal } from 'antd'
import { t } from '../../i18n'
import { categoryLabel } from './editingStyleCatalogUtils'
import { posterForTemplate } from './editingStyleMedia'
import EditingStyleRemoteCard from './EditingStyleRemoteCard'
import type { TemplateCatalogItem } from './templateCatalogClient'
import type { EditingStyle } from './editingStyle'

interface EditingStyleGalleryModalProps {
  open: boolean
  onClose: () => void
  categories: string[]
  activeCategory: string
  onCategoryChange: (cat: string) => void
  visibleAll: TemplateCatalogItem[]
  locale: string
  reducedMotion: boolean
  installingId: string | null
  selected: EditingStyle
  recommendedTemplate?: EditingStyle
  styleName: (id: EditingStyle) => string
  styleDesc: (id: EditingStyle) => string
  onInstallRemote: (id: string) => Promise<void>
  onChooseFromGallery: (id: EditingStyle) => void
}

export default function EditingStyleGalleryModal({
  open,
  onClose,
  categories,
  activeCategory,
  onCategoryChange,
  visibleAll,
  locale,
  reducedMotion,
  installingId,
  selected,
  recommendedTemplate,
  styleName,
  styleDesc,
  onInstallRemote,
  onChooseFromGallery,
}: EditingStyleGalleryModalProps) {
  return (
    <Modal
      open={open}
      onCancel={onClose}
      footer={null}
      centered
      width={880}
      title={t('editing_style.gallery_title')}
      className="studio-style-gallery-modal"
    >
      {categories.length > 0 ? (
        <div className="studio-style-cats studio-style-cats--modal" role="tablist">
          {categories.map(cat => (
            <button
              key={cat}
              type="button"
              role="tab"
              aria-selected={activeCategory === cat}
              className={`studio-style-cat-pill${activeCategory === cat ? ' is-active' : ''}`}
              onClick={() => onCategoryChange(cat)}
            >
              {categoryLabel(cat)}
            </button>
          ))}
        </div>
      ) : null}
      <div className="studio-style-modal-grid">
        {visibleAll.map(item => {
          const id = item.id
          if (!item.installed) {
            return (
              <EditingStyleRemoteCard
                key={id}
                item={item}
                locale={locale}
                reducedMotion={reducedMotion}
                installingId={installingId}
                onInstall={remoteId => void onInstallRemote(remoteId).then(() => onClose())}
              />
            )
          }
          const on = id === selected
          const recommendedCard = recommendedTemplate === id
          const name = styleName(id)
          const desc = styleDesc(id)
          const poster = posterForTemplate(id, item)
          return (
            <div
              key={id}
              className={`studio-style-card${on ? ' is-selected' : ''}`}
              role="button"
              tabIndex={0}
              onClick={() => onChooseFromGallery(id)}
              onKeyDown={e => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); onChooseFromGallery(id) } }}
            >
              <div className="studio-style-thumb">
                <img src={poster} alt="" />
                {recommendedCard ? (
                  <span className="studio-style-badge">{t('editing_style.badge')}</span>
                ) : item.badge ? (
                  <span className="studio-style-badge">{item.badge.toUpperCase()}</span>
                ) : null}
                <span className={`studio-style-radio${on ? ' is-on' : ''}`} aria-hidden="true">{on ? '✓' : ''}</span>
              </div>
              <div className="studio-style-name">{name}</div>
              <div className="studio-style-desc">{desc}</div>
            </div>
          )
        })}
      </div>
    </Modal>
  )
}
