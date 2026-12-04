import React from 'react'
import { t } from '../i18n'
import { useTranslation } from 'react-i18next'
import { Section } from '../ui'
import { PlatformConnectors } from '../publish/PlatformConnectors'

const PublishSettings: React.FC = () => {
  useTranslation()
  return (
    <Section
      title={t('publish.connectors.dialog_title')}
      description={t('publish.connectors.dialog_desc')}
    >
      <PlatformConnectors variant="settings" />
    </Section>
  )
}

export default PublishSettings
