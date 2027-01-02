import React, { useEffect, useRef, useState } from 'react'
import { acToast } from '../ui/toast'
import { t } from '../i18n'
import { Btn, Icon, Segmented, StatusDot } from '../ui'
import { openExternalLink } from '../utils/externalLinks'
import {
  connectorName,
  UPLOAD_POST_KEY_URL,
  UPLOAD_POST_USERS_URL,
  ZERNIO_KEYS_URL,
  ZERNIO_URL,
} from './connectorMeta'
import { connectorsApi, notifyConnectorsChanged, type ConnectorsOverview } from './connectorsApi'
import { readApiDetail } from './uploadPost'
import { uploadPostApi } from './uploadPostApi'

const GatewayConfiguredSummary: React.FC<{
  apiKeyMasked?: string
  source?: string
  envVarName: string
  connectedPlatforms?: string[]
  channelError?: string | null
  clearing: boolean
  onClear: () => void
}> = ({ apiKeyMasked, source, envVarName, connectedPlatforms = [], channelError, clearing, onClear }) => (
  <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
    <div className="ac-auth-actions ac-auth-actions--spread">
      <StatusDot
        tone="ok"
        label={apiKeyMasked ? t('当前密钥 {{key}}', { key: apiKeyMasked }) : t('已配置')}
      />
      {source === 'file' && (
        <Btn size="sm" variant="danger" loading={clearing} onClick={onClear}>
          {t('清除本机保存的密钥')}
        </Btn>
      )}
    </div>
    {source === 'env' && (
      <p className="ac-inline-warn" role="status" data-testid="gateway-env-override-notice" style={{ margin: 0 }}>
        {t('publish.connectors.env_override_notice', { envVar: envVarName })}
      </p>
    )}
    {connectedPlatforms.length > 0 && (
      <div className="ac-auth-linked-chips">
        {connectedPlatforms.map((p) => (
          <span key={p} className="ac-connector-pill ac-connector-pill--ok">
            <Icon.Check size={11} />{connectorName(p)}
          </span>
        ))}
      </div>
    )}
    {channelError && <p className="ac-auth-card-error">{channelError}</p>}
  </div>
)

export const OverseasGatewayPanel: React.FC<{
  open: boolean
  platform: string
  overview: ConnectorsOverview | null
  initialOverview?: ConnectorsOverview | null
  error: string | null
  setError: (msg: string | null) => void
  savingZernio: boolean
  setSavingZernio: (v: boolean) => void
  savingUp: boolean
  setSavingUp: (v: boolean) => void
  refreshOverview: () => Promise<ConnectorsOverview | null>
  onAuthorized?: (platform: string, overview?: ConnectorsOverview) => void
  onClose: () => void
}> = ({
  open,
  platform,
  overview,
  initialOverview,
  error,
  setError,
  savingZernio,
  setSavingZernio,
  savingUp,
  setSavingUp,
  refreshOverview,
  onAuthorized,
  onClose,
}) => {
  const [overseasTab, setOverseasTab] = useState<'zernio' | 'upload_post'>('zernio')
  const overseasTabTouchedRef = useRef(false)
  const activeGatewayRef = useRef<'zernio' | 'upload_post'>('zernio')
  const warningEpochRef = useRef(0)

  const [zernioKey, setZernioKey] = useState('')
  const [clearingZernio, setClearingZernio] = useState(false)

  const [upKey, setUpKey] = useState('')
  const [upUser, setUpUser] = useState(overview?.channels?.upload_post?.user || '')
  const [clearingUp, setClearingUp] = useState(false)
  const [saveWarning, setSaveWarning] = useState<{ gateway: 'zernio' | 'upload_post'; message: string } | null>(null)

  const zernioChannel = overview?.channels?.zernio
  const upChannel = overview?.channels?.upload_post

  useEffect(() => {
    if (upChannel?.user) setUpUser(upChannel.user)
  }, [upChannel?.user])

  useEffect(() => {
    warningEpochRef.current += 1
    setSaveWarning(null)
  }, [open, platform])

  useEffect(() => {
    if (!open) {
      overseasTabTouchedRef.current = false
      return
    }
    overseasTabTouchedRef.current = false
    const preferUploadPost = Boolean(
      initialOverview?.channels?.upload_post?.configured && !initialOverview?.channels?.zernio?.configured,
    )
    const nextTab: 'zernio' | 'upload_post' = preferUploadPost ? 'upload_post' : 'zernio'
    if (activeGatewayRef.current !== nextTab) {
      activeGatewayRef.current = nextTab
      warningEpochRef.current += 1
    }
    setOverseasTab(nextTab)
  }, [open, platform, initialOverview])

  useEffect(() => {
    if (!open || !overview || overseasTabTouchedRef.current) return
    if (overview.channels?.upload_post?.configured && !overview.channels?.zernio?.configured) {
      if (activeGatewayRef.current !== 'upload_post') {
        activeGatewayRef.current = 'upload_post'
        warningEpochRef.current += 1
      }
      setOverseasTab('upload_post')
    }
  }, [open, overview])

  const saveZernio = async () => {
    const key = zernioKey.trim()
    if (!key) {
      setError(t('publish.connectors.zernio_key_missing'))
      return
    }
    const requestEpoch = warningEpochRef.current
    setSavingZernio(true)
    setError(null)
    setSaveWarning(null)
    try {
      const saved = await connectorsApi.saveZernioConfig(key)
      setZernioKey('')
      const noteText = typeof saved.note === 'string' ? saved.note.trim() : ''
      const envOverridden = saved.source === 'env' || Boolean(noteText)
      notifyConnectorsChanged()
      const next = await refreshOverview()
      onAuthorized?.(platform, next ?? undefined)
      if (envOverridden) {
        const detectedEnvVar = noteText.match(/\b[A-Z0-9_]*API_KEY\b/)?.[0] || 'ZERNIO_API_KEY'
        const warnMsg = saved.source === 'env'
          ? t('publish.connectors.saved_env_override_warning', { envVar: detectedEnvVar })
          : noteText
        if (warningEpochRef.current === requestEpoch && activeGatewayRef.current === 'zernio') {
          setSaveWarning({ gateway: 'zernio', message: warnMsg })
        }
        acToast.warning(warnMsg)
        return
      }
      const count = saved.connected_platforms?.length || 0
      acToast.success(
        count > 0
          ? t('publish.connectors.zernio_connected_count', { count })
          : t('密钥已校验并保存'),
      )
      onClose()
    } catch (err) {
      setError(readApiDetail(err, t('发布失败')))
    } finally {
      setSavingZernio(false)
    }
  }

  const clearZernio = async () => {
    setClearingZernio(true)
    setError(null)
    try {
      await connectorsApi.clearZernioConfig()
      setZernioKey('')
      acToast.success(t('已清除本机保存的密钥'))
      notifyConnectorsChanged()
      await refreshOverview()
    } catch (err) {
      setError(readApiDetail(err, t('发布失败')))
    } finally {
      setClearingZernio(false)
    }
  }

  const saveUploadPost = async () => {
    const key = upKey.trim()
    const profile = upUser.trim()
    if ((!key && !profile) || (!upChannel?.configured && !key)) {
      setError(t('填写密钥，或选择一个默认账号'))
      return
    }
    const requestEpoch = warningEpochRef.current
    setSavingUp(true)
    setError(null)
    setSaveWarning(null)
    try {
      const saved = await uploadPostApi.saveConfig({
        ...(key ? { api_key: key } : {}),
        ...(profile ? { user: profile } : {}),
      })
      setUpKey('')
      const noteText = typeof saved.note === 'string' ? saved.note.trim() : ''
      const keyEnvOverridden = Boolean(key) && (saved.source === 'env' || Boolean(noteText))
      const savedUser = typeof saved.user === 'string' ? saved.user.trim() : ''
      const profileEnvOverridden = Boolean(profile) && Boolean(savedUser) && savedUser !== profile
      const envOverridden = keyEnvOverridden || profileEnvOverridden
      notifyConnectorsChanged()
      const next = await refreshOverview()
      onAuthorized?.(platform, next ?? undefined)
      if (envOverridden) {
        const detectedEnvVar = noteText.match(/\b[A-Z0-9_]*API_KEY\b/)?.[0] || 'UPLOAD_POST_API_KEY'
        let warnMsg: string
        if (keyEnvOverridden && profileEnvOverridden) {
          warnMsg = t('publish.connectors.saved_env_override_warning', {
            envVar: `${detectedEnvVar} / UPLOAD_POST_USER`,
          })
        } else if (profileEnvOverridden) {
          warnMsg = t('publish.connectors.saved_env_override_warning', { envVar: 'UPLOAD_POST_USER' })
        } else if (saved.source === 'env') {
          warnMsg = t('publish.connectors.saved_env_override_warning', { envVar: detectedEnvVar })
        } else {
          warnMsg = noteText
        }
        if (warningEpochRef.current === requestEpoch && activeGatewayRef.current === 'upload_post') {
          setSaveWarning({ gateway: 'upload_post', message: warnMsg })
        }
        acToast.warning(warnMsg)
        return
      }
      const who = key ? saved.account?.email : ''
      acToast.success(key ? (who ? `${t('密钥已校验并保存')} · ${who}` : t('密钥已校验并保存')) : t('已保存'))
      onClose()
    } catch (err) {
      setError(readApiDetail(err, t('发布失败')))
    } finally {
      setSavingUp(false)
    }
  }

  const clearUploadPost = async () => {
    setClearingUp(true)
    setError(null)
    try {
      await uploadPostApi.clearConfig()
      setUpKey('')
      acToast.success(t('已清除本机保存的密钥'))
      notifyConnectorsChanged()
      await refreshOverview()
    } catch (err) {
      setError(readApiDetail(err, t('发布失败')))
    } finally {
      setClearingUp(false)
    }
  }

  return (
    <div className="ac-auth-panel">
      <div className="ac-auth-gateway-tabs">
        <Segmented
          className="ac-segmented ac-auth-gateway-segmented"
          size="sm"
          ariaLabel={t('publish.connectors.gateway_switcher')}
          value={overseasTab}
          onChange={(next) => {
            const nextTab = next as 'zernio' | 'upload_post'
            overseasTabTouchedRef.current = true
            activeGatewayRef.current = nextTab
            warningEpochRef.current += 1
            setError(null)
            setSaveWarning(null)
            setOverseasTab(nextTab)
          }}
          options={[
            { value: 'zernio', label: zernioChannel?.configured ? 'Zernio ✓' : 'Zernio' },
            { value: 'upload_post', label: upChannel?.configured ? 'Upload-Post ✓' : 'Upload-Post' },
          ]}
        />
      </div>

      {overseasTab === 'zernio' ? (
        <>
          <div className="ac-auth-banner ac-auth-banner--neutral">
            <div>
              <b>Zernio (getlate.dev)</b>
              <div style={{ fontSize: 12, color: 'var(--ac-sub)', marginTop: 2 }}>
                {t('publish.connectors.zernio_rec_desc')}
              </div>
            </div>
          </div>

          {zernioChannel?.configured && (
            <GatewayConfiguredSummary
              apiKeyMasked={zernioChannel.api_key_masked}
              source={zernioChannel.source}
              envVarName="ZERNIO_API_KEY / LATE_API_KEY"
              connectedPlatforms={zernioChannel.connected_platforms}
              channelError={zernioChannel.error}
              clearing={clearingZernio}
              onClear={() => void clearZernio()}
            />
          )}
          {saveWarning?.gateway === 'zernio' && (
            <p className="ac-inline-warn" role="alert" data-testid="gateway-save-warning" style={{ margin: 0 }}>
              {saveWarning.message}
            </p>
          )}

          <div className="ac-auth-field">
            <label htmlFor="ac-zernio-key">
              <span>{t('publish.connectors.zernio_key_label')}</span>
              <span style={{ display: 'inline-flex', gap: 10 }}>
                <a
                  href={ZERNIO_URL}
                  onClick={(e) => { e.preventDefault(); void openExternalLink(ZERNIO_URL) }}
                  style={{ color: 'var(--ac-accent)', fontSize: 12 }}
                >
                  {t('publish.connectors.zernio_bind_accounts')}
                </a>
                <a
                  href={ZERNIO_KEYS_URL}
                  onClick={(e) => { e.preventDefault(); void openExternalLink(ZERNIO_KEYS_URL) }}
                  style={{ color: 'var(--ac-accent)', fontSize: 12 }}
                >
                  {t('获取密钥')}
                </a>
              </span>
            </label>
            <input
              id="ac-zernio-key"
              className="ac-input ac-input--mono"
              type="password"
              name="zernio-api-key"
              autoComplete="new-password"
              spellCheck={false}
              aria-label={t('publish.connectors.zernio_key_label')}
              placeholder={zernioChannel?.api_key_masked || 'sk_live_...'}
              value={zernioKey}
              onChange={(e) => setZernioKey(e.target.value)}
            />
            <small>{t('publish.connectors.zernio_sync_hint')}</small>
          </div>

          <div className="ac-auth-actions">
            <Btn size="sm" variant="cta" loading={savingZernio} onClick={() => void saveZernio()}>
              {t('保存并校验')}
            </Btn>
          </div>
        </>
      ) : (
        <>
          <div className="ac-auth-banner ac-auth-banner--neutral">
            <div>
              <b>Upload-Post (upload-post.com)</b>
              <div style={{ fontSize: 12, color: 'var(--ac-sub)', marginTop: 2 }}>
                {t('publish.connectors.upload_post_desc')}
              </div>
            </div>
          </div>

          {upChannel?.configured && (
            <GatewayConfiguredSummary
              apiKeyMasked={upChannel.api_key_masked}
              source={upChannel.source}
              envVarName="UPLOAD_POST_API_KEY"
              connectedPlatforms={upChannel.connected_platforms}
              channelError={upChannel.error}
              clearing={clearingUp}
              onClear={() => void clearUploadPost()}
            />
          )}
          {saveWarning?.gateway === 'upload_post' && (
            <p className="ac-inline-warn" role="alert" data-testid="gateway-save-warning" style={{ margin: 0 }}>
              {saveWarning.message}
            </p>
          )}

          <div className="ac-auth-field">
            <label htmlFor="ac-up-key">
              <span>{t('发布密钥')}</span>
              <span style={{ display: 'inline-flex', gap: 10 }}>
                <a
                  href={UPLOAD_POST_USERS_URL}
                  onClick={(e) => { e.preventDefault(); void openExternalLink(UPLOAD_POST_USERS_URL) }}
                  style={{ color: 'var(--ac-accent)', fontSize: 12 }}
                >
                  {t('管理账号')}
                </a>
                <a
                  href={UPLOAD_POST_KEY_URL}
                  onClick={(e) => { e.preventDefault(); void openExternalLink(UPLOAD_POST_KEY_URL) }}
                  style={{ color: 'var(--ac-accent)', fontSize: 12 }}
                >
                  {t('获取密钥')}
                </a>
              </span>
            </label>
            <input
              id="ac-up-key"
              className="ac-input ac-input--mono"
              type="password"
              name="upload-post-api-key"
              autoComplete="new-password"
              spellCheck={false}
              aria-label={t('发布密钥')}
              placeholder={upChannel?.api_key_masked || ''}
              value={upKey}
              onChange={(e) => setUpKey(e.target.value)}
            />
            <small>{t('publish.connectors.zernio_sync_hint')}</small>
          </div>

          {(upChannel?.profiles?.length || 0) > 0 && (
            <div className="ac-auth-field">
              <label>{t('默认账号')}</label>
              <Segmented
                className="ac-segmented"
                size="sm"
                ariaLabel={t('默认账号')}
                value={upUser}
                onChange={setUpUser}
                options={(upChannel?.profiles || []).map((p) => ({ value: p.username, label: p.username }))}
              />
            </div>
          )}

          <div className="ac-auth-actions">
            <Btn size="sm" variant="cta" loading={savingUp} onClick={() => void saveUploadPost()}>
              {t('保存并校验')}
            </Btn>
          </div>
        </>
      )}

      {error && <p className="ac-auth-card-error" role="alert">{error}</p>}
    </div>
  )
}
