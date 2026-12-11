import React, { useEffect, useRef, useState } from 'react'
import { acToast } from '../ui/toast'
import { t } from '../i18n'
import { Btn, StatusDot } from '../ui'
import { openExternalLink } from '../utils/externalLinks'
import { BLUESKY_APP_PASSWORD_URL } from './connectorMeta'
import { connectorsApi, notifyConnectorsChanged, type ConnectorsOverview } from './connectorsApi'
import { readApiDetail } from './uploadPost'

export const BlueskyAuthPanel: React.FC<{
  channel?: ConnectorsOverview['channels']['bluesky']
  error: string | null
  setError: (msg: string | null) => void
  refreshOverview: () => Promise<ConnectorsOverview | null>
  onAuthorized?: (platform: string, overview?: ConnectorsOverview) => void
  onClose: () => void
}> = ({ channel, error, setError, refreshOverview, onAuthorized, onClose }) => {
  const [bskyHandle, setBskyHandle] = useState(channel?.handle || '')
  const [bskyPass, setBskyPass] = useState('')
  const [bskyPds, setBskyPds] = useState(channel?.pds_url || '')
  const [savingBsky, setSavingBsky] = useState(false)
  const [clearingBsky, setClearingBsky] = useState(false)
  const handleTouchedRef = useRef(false)
  const pdsTouchedRef = useRef(false)

  useEffect(() => {
    if (channel?.handle && !handleTouchedRef.current) setBskyHandle(channel.handle)
  }, [channel?.handle])

  useEffect(() => {
    if (channel?.pds_url && !pdsTouchedRef.current) setBskyPds(channel.pds_url)
  }, [channel?.pds_url])

  const saveBluesky = async () => {
    const handle = bskyHandle.trim()
    const pass = bskyPass.trim()
    if (!handle || !pass) {
      setError(t('publish.connectors.bsky_missing'))
      return
    }
    setSavingBsky(true)
    setError(null)
    try {
      const saved = await connectorsApi.saveBlueskyConfig({
        handle,
        app_password: pass,
        ...(bskyPds.trim() ? { pds_url: bskyPds.trim() } : {}),
      })
      setBskyPass('')
      acToast.success(t('publish.connectors.bsky_connected', { handle: saved.handle }))
      notifyConnectorsChanged()
      const next = await refreshOverview()
      onAuthorized?.('bluesky', next ?? undefined)
      onClose()
    } catch (err) {
      setError(readApiDetail(err, t('发布失败')))
    } finally {
      setSavingBsky(false)
    }
  }

  const clearBluesky = async () => {
    setClearingBsky(true)
    setError(null)
    try {
      await connectorsApi.clearBlueskyConfig()
      setBskyPass('')
      acToast.success(t('publish.connectors.disconnected'))
      notifyConnectorsChanged()
      await refreshOverview()
    } catch (err) {
      setError(readApiDetail(err, t('发布失败')))
    } finally {
      setClearingBsky(false)
    }
  }

  return (
    <div className="ac-auth-panel">
      {channel?.configured && (
        <div className="ac-auth-actions ac-auth-actions--spread">
          <StatusDot tone="ok" label={t('已连接 {{name}}', { name: `@${channel.handle}` })} />
          {channel.source === 'file' && (
            <Btn size="sm" variant="danger" loading={clearingBsky} onClick={() => void clearBluesky()}>
              {t('publish.connectors.disconnect')}
            </Btn>
          )}
        </div>
      )}
      <div className="ac-auth-field">
        <label htmlFor="ac-bsky-handle">
          <span>{t('publish.connectors.bsky_handle_label')}</span>
        </label>
        <input
          id="ac-bsky-handle"
          className="ac-input"
          placeholder="yourname.bsky.social"
          autoComplete="username"
          spellCheck={false}
          aria-label={t('publish.connectors.bsky_handle_label')}
          value={bskyHandle}
          onChange={(e) => {
            handleTouchedRef.current = true
            setBskyHandle(e.target.value)
          }}
        />
      </div>
      <div className="ac-auth-field">
        <label htmlFor="ac-bsky-pass">
          <span>{t('publish.connectors.bsky_pass_label')}</span>
          <a
            href={BLUESKY_APP_PASSWORD_URL}
            onClick={(e) => { e.preventDefault(); void openExternalLink(BLUESKY_APP_PASSWORD_URL) }}
            style={{ color: 'var(--ac-accent)', fontSize: 12 }}
          >
            {t('publish.connectors.bsky_get_pass')}
          </a>
        </label>
        <input
          id="ac-bsky-pass"
          className="ac-input ac-input--mono"
          type="password"
          autoComplete="new-password"
          spellCheck={false}
          placeholder="xxxx-xxxx-xxxx-xxxx"
          aria-label={t('publish.connectors.bsky_pass_label')}
          value={bskyPass}
          onChange={(e) => setBskyPass(e.target.value)}
        />
        <small>{t('publish.connectors.bsky_local_note')}</small>
      </div>
      <details className="ac-disclosure" style={{ marginTop: 0 }}>
        <summary>{t('publish.connectors.bsky_advanced_pds')}</summary>
        <div className="ac-auth-field" style={{ marginTop: 8 }}>
          <input
            className="ac-input ac-input--mono"
            placeholder="https://bsky.social"
            aria-label={t('publish.connectors.bsky_advanced_pds')}
            value={bskyPds}
            onChange={(e) => {
              pdsTouchedRef.current = true
              setBskyPds(e.target.value)
            }}
          />
        </div>
      </details>
      {error && <p className="ac-auth-card-error" role="alert">{error}</p>}
      <div className="ac-auth-actions">
        <Btn size="sm" variant="cta" loading={savingBsky} onClick={() => void saveBluesky()}>
          {t('保存并校验')}
        </Btn>
      </div>
    </div>
  )
}
