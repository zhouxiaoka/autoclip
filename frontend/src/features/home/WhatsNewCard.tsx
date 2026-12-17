import { useTranslation } from 'react-i18next'
import { t } from '../../i18n'
import { Btn, Icon } from '../../ui'
import './WhatsNewCard.css'

export default function WhatsNewCard({
  version,
  onTryStyleClone,
  onDismiss,
}: {
  version: string
  onTryStyleClone: () => void
  onDismiss: () => void
}) {
  useTranslation()
  return (
    <aside
      className="ac-whats-new"
      role="region"
      aria-label={t('whats_new.title')}
      data-testid="whats-new-card"
    >
      <div className="ac-whats-new__head">
        <div className="ac-whats-new__title-row">
          <span className="ac-whats-new__badge">v{version}</span>
          <strong className="ac-whats-new__title">{t('whats_new.title')}</strong>
        </div>
        <button
          type="button"
          className="ac-whats-new__close"
          aria-label={t('关闭')}
          onClick={onDismiss}
          data-testid="whats-new-dismiss"
        >
          <Icon.Close size={14} />
        </button>
      </div>
      <p className="ac-whats-new__highlights">
        <span>{t('whats_new.highlight_style_clone')}</span>
        <span className="ac-whats-new__dot" aria-hidden="true">·</span>
        <span>{t('whats_new.highlight_zero_config')}</span>
        <span className="ac-whats-new__dot" aria-hidden="true">·</span>
        <span>{t('whats_new.highlight_text_edit')}</span>
      </p>
      <div className="ac-whats-new__actions">
        <Btn
          size="sm"
          variant="cta"
          onClick={onTryStyleClone}
          data-testid="whats-new-try-clone"
        >
          {t('whats_new.cta_style_clone')}
        </Btn>
        <button
          type="button"
          className="ac-whats-new__dismiss-link"
          onClick={onDismiss}
        >
          {t('知道了')}
        </button>
      </div>
    </aside>
  )
}
