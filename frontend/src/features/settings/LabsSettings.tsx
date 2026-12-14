import { useCallback, useEffect, useRef, useState } from 'react'
import { Switch } from 'antd'
import { acToast } from '../../ui/toast'
import { useTranslation } from 'react-i18next'
import { flagEnabled, setFlagOverride } from '../../analytics/flags'
import { t } from '../../i18n'
import { type LabsSettings as LabsSettingsState, settingsApi } from '../../services/api'
import { Btn, Row, Section } from '../../ui'

const DEFAULT_LABS: LabsSettingsState = {
  automotion_enabled: false,
  style_clone_enabled: false,
}

export default function LabsSettings() {
  useTranslation()
  const [settings, setSettings] = useState<LabsSettingsState>(DEFAULT_LABS)
  const [loaded, setLoaded] = useState(false)
  const [failed, setFailed] = useState(false)
  const [savingKey, setSavingKey] = useState<'automotion_enabled' | 'style_clone_enabled' | null>(null)
  const mounted = useRef(false)
  const persistedClone = useRef(false)
  const settingsRef = useRef<LabsSettingsState>(DEFAULT_LABS)
  settingsRef.current = settings

  const load = useCallback(async () => {
    setFailed(false)
    try {
      const data = await settingsApi.getLabs()
      if (!mounted.current) return
      // Studio reads the effective feature flag. Opening Labs must not turn
      // its legacy default into a persistent override of a rollout.
      persistedClone.current = Boolean(data?.style_clone_enabled)
      const next: LabsSettingsState = {
        automotion_enabled: Boolean(data?.automotion_enabled),
        style_clone_enabled: flagEnabled('studio_template_cloner_v1'),
      }
      setSettings(next)
      setLoaded(true)
    } catch {
      if (mounted.current) setFailed(true)
    }
  }, [])

  useEffect(() => {
    mounted.current = true
    void load()
    return () => {
      mounted.current = false
    }
  }, [load])

  const updateField = async (key: keyof LabsSettingsState, enabled: boolean) => {
    if (savingKey !== null) return
    const prev = settingsRef.current
    const next: LabsSettingsState = { ...prev, [key]: enabled }
    setSettings(next)
    setSavingKey(key)
    try {
      const saved = await settingsApi.setLabs({
        ...next,
        style_clone_enabled: key === 'style_clone_enabled' ? enabled : persistedClone.current,
      })
      persistedClone.current = Boolean(saved?.style_clone_enabled)
      if (key === 'style_clone_enabled') {
        setFlagOverride('studio_template_cloner_v1', persistedClone.current)
      }
      if (!mounted.current) return
      setSettings({
        automotion_enabled: Boolean(saved?.automotion_enabled),
        style_clone_enabled: flagEnabled('studio_template_cloner_v1'),
      })
    } catch {
      if (mounted.current) {
        setSettings(prev)
        acToast.error(t('保存失败，请稍后重试'))
      }
    } finally {
      if (mounted.current) setSavingKey(null)
    }
  }

  const automotionLabel = t('settings.labs.automotion.title')
  const styleCloneLabel = t('settings.labs.style_clone.title')

  return (
    <Section title={t('settings.labs.title')} description={t('settings.labs.description')}>
      <div className="ac-rows">
        <Row label={automotionLabel} hint={t('settings.labs.automotion.hint')}>
          {failed ? (
            <Btn size="sm" onClick={() => void load()}>{t('重试')}</Btn>
          ) : loaded && (
            <Switch
              aria-label={automotionLabel}
              checked={settings.automotion_enabled}
              loading={savingKey === 'automotion_enabled'}
              disabled={savingKey !== null && savingKey !== 'automotion_enabled'}
              onChange={(checked) => void updateField('automotion_enabled', checked)}
            />
          )}
        </Row>
        <Row label={styleCloneLabel} hint={t('settings.labs.style_clone.hint')}>
          {failed ? (
            <Btn size="sm" onClick={() => void load()}>{t('重试')}</Btn>
          ) : loaded && (
            <Switch
              aria-label={styleCloneLabel}
              checked={settings.style_clone_enabled}
              loading={savingKey === 'style_clone_enabled'}
              disabled={flagEnabled('autoclip_safe_mode') || savingKey !== null}
              onChange={(checked) => void updateField('style_clone_enabled', checked)}
            />
          )}
        </Row>
      </div>
    </Section>
  )
}
