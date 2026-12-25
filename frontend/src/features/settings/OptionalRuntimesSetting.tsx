import { useEffect, useRef, useState } from 'react'
import { t } from '../../i18n'
import { Btn, Row, Section, StatusDot } from '../../ui'
import { studioApi } from '../studio/api'
import type { FramingStatus } from '../studio/types'

type RuntimeKind = 'framing' | 'packaging'

export default function OptionalRuntimesSetting() {
  const [framing, setFraming] = useState<FramingStatus | null>(null)
  const [packaging, setPackaging] = useState<FramingStatus | null>(null)
  const [busy, setBusy] = useState<Record<RuntimeKind, boolean>>({ framing: false, packaging: false })
  const pollRef = useRef<number | null>(null)

  const refreshAll = () => {
    if (typeof studioApi.framingStatus === 'function') {
      void studioApi.framingStatus().then(setFraming).catch(() => undefined)
    }
    if (typeof studioApi.packagingStatus === 'function') {
      void studioApi.packagingStatus().then(setPackaging).catch(() => undefined)
    }
  }

  useEffect(() => {
    refreshAll()
  }, [])

  const anyInstalling = framing?.status === 'installing' || packaging?.status === 'installing'
  useEffect(() => {
    if (!anyInstalling) {
      if (pollRef.current !== null) {
        window.clearInterval(pollRef.current)
        pollRef.current = null
      }
      return
    }
    pollRef.current = window.setInterval(refreshAll, 1500)
    return () => {
      if (pollRef.current !== null) {
        window.clearInterval(pollRef.current)
        pollRef.current = null
      }
    }
  }, [anyInstalling])

  const triggerInstall = async (kind: RuntimeKind) => {
    if (busy[kind]) return
    setBusy(prev => ({ ...prev, [kind]: true }))
    try {
      const fn = kind === 'framing' ? studioApi.framingInstall : studioApi.packagingInstall
      if (typeof fn !== 'function') return
      const res = await fn()
      if (kind === 'framing') setFraming(res)
      else setPackaging(res)
    } catch {
      const failedState: FramingStatus = { status: 'error', progress: 0, message: '', size_mb: 0 }
      if (kind === 'framing') setFraming(failedState)
      else setPackaging(failedState)
    } finally {
      setBusy(prev => ({ ...prev, [kind]: false }))
    }
  }

  const renderControl = (kind: RuntimeKind, state: FramingStatus | null) => {
    const installed = state?.status === 'installed'
    const installing = busy[kind] || state?.status === 'installing'
    const failed = state?.status === 'error'
    if (installed) {
      return <StatusDot tone="ok" label={t('settings.runtimes.installed')} />
    }
    return (
      <Btn
        size="sm"
        loading={installing}
        disabled={installing}
        data-testid={`settings-install-${kind}-btn`}
        onClick={() => void triggerInstall(kind)}
      >
        {installing
          ? t('automotion.beta.installing_runtime', { percent: typeof state?.progress === 'number' ? Math.round(state.progress) : 0 })
          : failed
            ? t('automotion.beta.install_retry')
            : t('settings.runtimes.install_btn')}
      </Btn>
    )
  }

  return (
    <div id="optional-runtimes-settings" style={{ marginTop: 'var(--ac-space-xl)' }}>
      <Section
        title={t('settings.runtimes.section_title')}
        description={t('settings.runtimes.section_desc')}
      >
        <div className="ac-rows">
          <Row label={t('settings.runtimes.framing_title')} hint={t('settings.runtimes.framing_hint')}>
            {renderControl('framing', framing)}
          </Row>
          <Row label={t('settings.runtimes.packaging_title')} hint={t('settings.runtimes.packaging_hint')}>
            {renderControl('packaging', packaging)}
          </Row>
        </div>
      </Section>
    </div>
  )
}
