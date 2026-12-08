import i18n, { t } from '../i18n'
import { useTranslation } from 'react-i18next'
import React, { useCallback, useEffect, useRef, useState } from 'react'
import { message } from 'antd'
import { Btn, Dialog, Icon, Segmented, StatusDot } from '../ui'
import { openExternalLink } from '../utils/externalLinks'
import { publishGuideHref } from './guide'
import { bilibiliApi } from './bilibiliApi'
import {
  connectorsApi,
  notifyConnectorsChanged,
  onConnectorsChanged,
  type ConnectorsOverview,
  type PlatformConnectorCard,
} from './connectorsApi'
import { platformLabel, readApiDetail } from './uploadPost'
import { uploadPostApi } from './uploadPostApi'
import { PlatformLogo } from './PlatformLogo'
import './connectors.css'

const ZERNIO_URL = 'https://zernio.com'
const ZERNIO_KEYS_URL = 'https://zernio.com/dashboard/api-keys'
const UPLOAD_POST_KEY_URL = 'https://app.upload-post.com/api-keys'
const UPLOAD_POST_USERS_URL = 'https://app.upload-post.com/manage-users'
const BLUESKY_APP_PASSWORD_URL = 'https://bsky.app/settings/app-passwords'

export type AuthDialogTarget =
  | 'bilibili'
  | 'bluesky'
  | 'overseas'
  | 'youtube'
  | 'tiktok'
  | 'instagram'
  | 'x'
  | 'linkedin'
  | 'threads'

const FALLBACK_CARDS: PlatformConnectorCard[] = [
  { platform: 'bilibili', strategy_ids: ['bilibili'], mode: 'direct', connected: false, gateway: null, account_label: '', needs_reconnect: false, creator_upload_url: null },
  { platform: 'bluesky', strategy_ids: ['bluesky'], mode: 'direct', connected: false, gateway: null, account_label: '', needs_reconnect: false, creator_upload_url: null },
  { platform: 'youtube', strategy_ids: ['youtube_shorts', 'youtube_long'], mode: 'overseas_gateway', connected: false, gateway: null, account_label: '', needs_reconnect: false, creator_upload_url: null },
  { platform: 'tiktok', strategy_ids: ['tiktok'], mode: 'overseas_gateway', connected: false, gateway: null, account_label: '', needs_reconnect: false, creator_upload_url: null },
  { platform: 'instagram', strategy_ids: ['instagram_reels'], mode: 'overseas_gateway', connected: false, gateway: null, account_label: '', needs_reconnect: false, creator_upload_url: null },
  { platform: 'x', strategy_ids: ['x'], mode: 'overseas_gateway', connected: false, gateway: null, account_label: '', needs_reconnect: false, creator_upload_url: null },
  { platform: 'linkedin', strategy_ids: ['linkedin'], mode: 'overseas_gateway', connected: false, gateway: null, account_label: '', needs_reconnect: false, creator_upload_url: null },
  { platform: 'threads', strategy_ids: ['threads'], mode: 'overseas_gateway', connected: false, gateway: null, account_label: '', needs_reconnect: false, creator_upload_url: null },
  { platform: 'douyin', strategy_ids: ['douyin'], mode: 'local_launcher', connected: true, gateway: 'local_launcher', account_label: '', needs_reconnect: false, creator_upload_url: 'https://creator.douyin.com/creator-micro/content/upload' },
  { platform: 'xiaohongshu', strategy_ids: ['xiaohongshu'], mode: 'local_launcher', connected: true, gateway: 'local_launcher', account_label: '', needs_reconnect: false, creator_upload_url: 'https://creator.xiaohongshu.com/publish/publish' },
  { platform: 'wechat_channels', strategy_ids: ['wechat_channels'], mode: 'local_launcher', connected: true, gateway: 'local_launcher', account_label: '', needs_reconnect: false, creator_upload_url: 'https://channels.weixin.qq.com/platform/post/create' },
  { platform: 'kuaishou', strategy_ids: ['kuaishou'], mode: 'local_launcher', connected: true, gateway: 'local_launcher', account_label: '', needs_reconnect: false, creator_upload_url: 'https://cp.kuaishou.com/article/publish/video' },
]

function connectorName(platform: string): string {
  if (platform === 'douyin') return t('抖音')
  if (platform === 'xiaohongshu') return t('小红书')
  if (platform === 'wechat_channels') return t('微信视频号')
  if (platform === 'kuaishou') return t('快手')
  if (platform === 'bilibili') return t('B站')
  return platformLabel(platform)
}

function connectorSubtitle(card: PlatformConnectorCard): string {
  if (card.platform === 'bilibili') return t('publish.connectors.bili_sub')
  if (card.platform === 'bluesky') return t('publish.connectors.bsky_sub')
  if (card.platform === 'youtube') return t('publish.connectors.youtube_sub')
  if (card.mode === 'overseas_gateway') return t('publish.connectors.overseas_card_sub')
  return t('publish.connectors.local_card_sub')
}

function gatewayBadge(gw: PlatformConnectorCard['gateway']): string {
  if (gw === 'zernio') return 'Zernio'
  if (gw === 'upload_post') return 'Upload-Post'
  if (gw === 'bluesky') return 'ATProto'
  if (gw === 'bilibili') return t('publish.connectors.mode_direct')
  return ''
}

/* ==========================================================================
   Focused single-platform / overseas-channel in-place authorization dialog
   ========================================================================== */
export const PlatformAuthDialog: React.FC<{
  open: boolean
  platform: AuthDialogTarget | null
  overview?: ConnectorsOverview | null
  onClose: () => void
  onAuthorized?: (platform: string, overview?: ConnectorsOverview) => void
}> = ({ open, platform, overview: initialOverview, onClose, onAuthorized }) => {
  useTranslation()
  const [overview, setOverview] = useState<ConnectorsOverview | null>(initialOverview ?? null)
  const [error, setError] = useState<string | null>(null)

  // Bilibili QR & Cookie state
  const [qrLoading, setQrLoading] = useState(false)
  const [qrSessionId, setQrSessionId] = useState<string | null>(null)
  const [qrImage, setQrImage] = useState<string | null>(null)
  const [qrStatus, setQrStatus] = useState<'idle' | 'pending' | 'scanned' | 'expired'>('idle')
  const [biliCookie, setBiliCookie] = useState('')
  const [savingBili, setSavingBili] = useState(false)
  const [clearingBili, setClearingBili] = useState(false)
  const qrPollRef = useRef(0)
  const qrStartRef = useRef(0)

  // Bluesky direct state
  const [bskyHandle, setBskyHandle] = useState('')
  const [bskyPass, setBskyPass] = useState('')
  const [bskyPds, setBskyPds] = useState('')
  const [savingBsky, setSavingBsky] = useState(false)
  const [clearingBsky, setClearingBsky] = useState(false)

  // Overseas gateway tab (peer tabs: Zernio | Upload-Post)
  const [overseasTab, setOverseasTab] = useState<'zernio' | 'upload_post'>('zernio')
  const overseasTabTouchedRef = useRef(false)

  // Zernio state
  const [zernioKey, setZernioKey] = useState('')
  const [savingZernio, setSavingZernio] = useState(false)
  const [clearingZernio, setClearingZernio] = useState(false)

  // Upload-Post state
  const [upKey, setUpKey] = useState('')
  const [upUser, setUpUser] = useState('')
  const [savingUp, setSavingUp] = useState(false)
  const [clearingUp, setClearingUp] = useState(false)

  const refreshOverview = useCallback(async (): Promise<ConnectorsOverview | null> => {
    try {
      const next = await connectorsApi.getOverview(true)
      setOverview(next)
      if (next?.channels?.upload_post?.user) setUpUser(next.channels.upload_post.user)
      if (next?.channels?.bluesky?.handle && !bskyHandle) setBskyHandle(next.channels.bluesky.handle)
      return next
    } catch {
      return null
    }
  }, [bskyHandle])

  useEffect(() => {
    if (initialOverview) {
      setOverview(initialOverview)
      if (initialOverview.channels?.upload_post?.user) setUpUser(initialOverview.channels.upload_post.user)
      if (initialOverview.channels?.bluesky?.handle) setBskyHandle(initialOverview.channels.bluesky.handle)
    }
  }, [initialOverview])

  const stopQr = useCallback(() => {
    qrStartRef.current += 1
    qrPollRef.current += 1
    setQrLoading(false)
    setQrSessionId(null)
    setQrImage(null)
    setQrStatus('idle')
  }, [])

  const startQr = useCallback(async () => {
    const startGen = ++qrStartRef.current
    qrPollRef.current += 1
    setQrSessionId(null)
    setQrImage(null)
    setQrStatus('idle')
    setQrLoading(true)
    setError(null)
    try {
      const started = await bilibiliApi.startQrLogin()
      if (qrStartRef.current !== startGen) return
      setQrImage(started.qr_image)
      setQrSessionId(started.session_id)
      setQrStatus('pending')
    } catch (err) {
      if (qrStartRef.current !== startGen) return
      setError(readApiDetail(err, t('发布失败')))
    } finally {
      if (qrStartRef.current === startGen) setQrLoading(false)
    }
  }, [])

  // Reset & initialize when dialog opens
  useEffect(() => {
    if (!open || !platform) {
      stopQr()
      setError(null)
      overseasTabTouchedRef.current = false
      return
    }
    setError(null)
    overseasTabTouchedRef.current = false
    const preferUploadPost = Boolean(
      initialOverview?.channels?.upload_post?.configured && !initialOverview?.channels?.zernio?.configured,
    )
    setOverseasTab(preferUploadPost ? 'upload_post' : 'zernio')
    if (!initialOverview) void refreshOverview()
    if (platform === 'bilibili') {
      void startQr()
    }
    return () => {
      qrStartRef.current += 1
      qrPollRef.current += 1
    }
  }, [open, platform, initialOverview, refreshOverview, startQr, stopQr])

  // Sync default overseas tab once overview finishes loading (without overriding manual tab selection)
  useEffect(() => {
    if (!open || !overview || overseasTabTouchedRef.current) return
    if (overview.channels?.upload_post?.configured && !overview.channels?.zernio?.configured) {
      setOverseasTab('upload_post')
    }
  }, [open, overview])

  const qrPolling = open && platform === 'bilibili' && Boolean(qrSessionId) && qrStatus !== 'expired'

  useEffect(() => {
    if (!qrPolling || !qrSessionId) return
    const run = ++qrPollRef.current
    let timer: ReturnType<typeof setTimeout> | undefined
    const tick = async () => {
      try {
        const res = await bilibiliApi.pollQrLogin(qrSessionId)
        if (qrPollRef.current !== run) return
        if (res.status === 'confirmed') {
          setQrSessionId(null)
          setQrImage(null)
          setQrStatus('idle')
          message.success(t('publish.bili.qr_success', { name: res.nickname || t('B站') }))
          notifyConnectorsChanged()
          const next = await refreshOverview()
          onAuthorized?.('bilibili', next ?? undefined)
          onClose()
          return
        }
        if (res.status === 'expired') {
          setQrStatus('expired')
          return
        }
        setQrStatus(res.status === 'scanned' ? 'scanned' : 'pending')
        timer = setTimeout(() => { void tick() }, 2000)
      } catch (err) {
        if (qrPollRef.current !== run) return
        setError(readApiDetail(err, t('发布失败')))
        setQrStatus('expired')
      }
    }
    timer = setTimeout(() => { void tick() }, 1500)
    return () => {
      if (timer) clearTimeout(timer)
      qrPollRef.current += 1
    }
  }, [qrPolling, qrSessionId, onAuthorized, onClose, refreshOverview])

  if (!open || !platform) return null

  const isOverseas = platform !== 'bilibili' && platform !== 'bluesky'
  const biliChannel = overview?.channels?.bilibili
  const bskyChannel = overview?.channels?.bluesky
  const zernioChannel = overview?.channels?.zernio
  const upChannel = overview?.channels?.upload_post

  const saveBiliCookie = async () => {
    const val = biliCookie.trim()
    if (!val) {
      setError(t('登录 B 站后，打开开发者工具 Application → Cookies，复制 SESSDATA、bili_jct、DedeUserID。只保存在这台机器上。'))
      return
    }
    setSavingBili(true)
    setError(null)
    try {
      const saved = await bilibiliApi.saveConfig({ cookie: val })
      setBiliCookie('')
      stopQr()
      message.success(saved.nickname ? `${t('Cookie 已校验并保存')} · ${saved.nickname}` : t('Cookie 已校验并保存'))
      notifyConnectorsChanged()
      const next = await refreshOverview()
      onAuthorized?.('bilibili', next ?? undefined)
      onClose()
    } catch (err) {
      setError(readApiDetail(err, t('发布失败')))
    } finally {
      setSavingBili(false)
    }
  }

  const clearBili = async () => {
    setClearingBili(true)
    setError(null)
    try {
      stopQr()
      await bilibiliApi.clearConfig()
      message.success(t('已清除本机保存的 B 站账号'))
      notifyConnectorsChanged()
      await refreshOverview()
    } catch (err) {
      setError(readApiDetail(err, t('发布失败')))
    } finally {
      setClearingBili(false)
    }
  }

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
      message.success(t('publish.connectors.bsky_connected', { handle: saved.handle }))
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
      message.success(t('publish.connectors.disconnected'))
      notifyConnectorsChanged()
      await refreshOverview()
    } catch (err) {
      setError(readApiDetail(err, t('发布失败')))
    } finally {
      setClearingBsky(false)
    }
  }

  const saveZernio = async () => {
    const key = zernioKey.trim()
    if (!key) {
      setError(t('publish.connectors.zernio_key_missing'))
      return
    }
    setSavingZernio(true)
    setError(null)
    try {
      const saved = await connectorsApi.saveZernioConfig(key)
      setZernioKey('')
      const count = saved.connected_platforms?.length || 0
      message.success(
        count > 0
          ? t('publish.connectors.zernio_connected_count', { count })
          : t('密钥已校验并保存'),
      )
      notifyConnectorsChanged()
      const next = await refreshOverview()
      onAuthorized?.(platform, next ?? undefined)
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
      message.success(t('已清除本机保存的密钥'))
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
    if (!key && !profile) {
      setError(t('填写密钥，或选择一个默认账号'))
      return
    }
    if (!upChannel?.configured && !key) {
      setError(t('填写密钥，或选择一个默认账号'))
      return
    }
    setSavingUp(true)
    setError(null)
    try {
      const saved = await uploadPostApi.saveConfig({
        ...(key ? { api_key: key } : {}),
        ...(profile ? { user: profile } : {}),
      })
      setUpKey('')
      const who = key ? saved.account?.email : ''
      message.success(key ? (who ? `${t('密钥已校验并保存')} · ${who}` : t('密钥已校验并保存')) : t('已保存'))
      notifyConnectorsChanged()
      const next = await refreshOverview()
      onAuthorized?.(platform, next ?? undefined)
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
      message.success(t('已清除本机保存的密钥'))
      notifyConnectorsChanged()
      await refreshOverview()
    } catch (err) {
      setError(readApiDetail(err, t('发布失败')))
    } finally {
      setClearingUp(false)
    }
  }

  const dialogTitle = platform === 'bilibili'
    ? t('publish.connectors.auth_bili_title')
    : platform === 'bluesky'
      ? t('publish.connectors.auth_bsky_title')
      : platform === 'overseas'
        ? t('publish.connectors.auth_overseas_title')
        : t('publish.connectors.auth_platform_title', { platform: connectorName(platform) })

  const dialogDesc = platform === 'bilibili'
    ? t('publish.bili.qr_hint')
    : platform === 'bluesky'
      ? t('publish.connectors.auth_bsky_desc')
      : t('publish.connectors.auth_overseas_desc')

  return (
    <Dialog
      open={open}
      onClose={onClose}
      className="ac-auth-dialog"
      title={dialogTitle}
      description={dialogDesc}
      footer={
        <>
          <Btn size="sm" variant="text" onClick={() => void openExternalLink(publishGuideHref(i18n.language))}>
            {t('操作教程')}<Icon.External size={12} />
          </Btn>
          <div className="right">
            <Btn size="sm" onClick={onClose}>{t('关闭')}</Btn>
          </div>
        </>
      }
    >
      {platform === 'bilibili' && (
        <div className="ac-auth-panel">
          {biliChannel?.configured && (
            <div className="ac-auth-actions ac-auth-actions--spread">
              <StatusDot tone="ok" label={t('已连接 {{name}}', { name: biliChannel.nickname || t('B站') })} />
              {biliChannel.source === 'file' && (
                <Btn size="sm" variant="danger" loading={clearingBili} onClick={() => void clearBili()}>
                  {t('清除本机保存的账号')}
                </Btn>
              )}
            </div>
          )}
          <div className="ac-auth-qr-box">
            {qrImage ? (
              <img
                src={qrImage}
                alt={t('publish.bili.qr_label')}
                className="ac-auth-qr-img"
                style={{ opacity: qrStatus === 'expired' ? 0.35 : 1 }}
              />
            ) : (
              <div className="ac-auth-qr-img" style={{ display: 'grid', placeItems: 'center', color: 'var(--ac-muted)', fontSize: 12 }}>
                {qrLoading ? t('还在处理中') : t('publish.bili.qr_label')}
              </div>
            )}
            <div className="ac-auth-qr-meta">
              <StatusDot
                tone={qrStatus === 'expired' ? 'error' : qrStatus === 'scanned' ? 'ok' : 'accent'}
                label={
                  qrLoading
                    ? t('还在处理中')
                    : qrStatus === 'scanned'
                      ? t('publish.bili.qr_scanned')
                      : qrStatus === 'expired'
                        ? t('publish.bili.qr_expired')
                        : t('publish.bili.qr_waiting')
                }
              />
              <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
                <Btn size="sm" loading={qrLoading} onClick={() => void startQr()}>
                  {qrImage ? t('publish.bili.qr_refresh') : t('publish.bili.qr_start')}
                </Btn>
              </div>
              {error && <p className="ac-auth-card-error" role="alert">{error}</p>}
            </div>
          </div>
          <details className="ac-disclosure" style={{ marginTop: 2 }}>
            <summary>{t('publish.bili.cookie_fallback')}</summary>
            <div className="ac-auth-panel" style={{ marginTop: 10 }}>
              <div className="ac-auth-field">
                <label htmlFor="ac-bili-cookie-input">{t('B 站 Cookie')}</label>
                <small>{t('登录 B 站后，打开开发者工具 Application → Cookies，复制 SESSDATA、bili_jct、DedeUserID。只保存在这台机器上。')}</small>
                <textarea
                  id="ac-bili-cookie-input"
                  className="ac-input ac-textarea"
                  style={{ minHeight: 72 }}
                  autoComplete="off"
                  spellCheck={false}
                  aria-label={t('B 站 Cookie')}
                  value={biliCookie}
                  onChange={(e) => setBiliCookie(e.target.value)}
                />
              </div>
              <div className="ac-auth-actions">
                <Btn size="sm" variant="cta" loading={savingBili} onClick={() => void saveBiliCookie()}>
                  {t('保存并校验')}
                </Btn>
              </div>
            </div>
          </details>
        </div>
      )}

      {platform === 'bluesky' && (
        <div className="ac-auth-panel">
          {bskyChannel?.configured && (
            <div className="ac-auth-actions ac-auth-actions--spread">
              <StatusDot tone="ok" label={t('已连接 {{name}}', { name: `@${bskyChannel.handle}` })} />
              {bskyChannel.source === 'file' && (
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
              onChange={(e) => setBskyHandle(e.target.value)}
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
                onChange={(e) => setBskyPds(e.target.value)}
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
      )}

      {isOverseas && (
        <div className="ac-auth-panel">
          <div className="ac-auth-gateway-tabs">
            <Segmented
              className="ac-segmented ac-auth-gateway-segmented"
              size="sm"
              ariaLabel={t('publish.connectors.gateway_switcher')}
              value={overseasTab}
              onChange={(next) => {
                overseasTabTouchedRef.current = true
                setError(null)
                setOverseasTab(next as 'zernio' | 'upload_post')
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
                <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
                  <div className="ac-auth-actions ac-auth-actions--spread">
                    <StatusDot
                      tone="ok"
                      label={
                        zernioChannel.api_key_masked
                          ? t('当前密钥 {{key}}', { key: zernioChannel.api_key_masked })
                          : t('已配置')
                      }
                    />
                    {zernioChannel.source === 'file' && (
                      <Btn size="sm" variant="danger" loading={clearingZernio} onClick={() => void clearZernio()}>
                        {t('清除本机保存的密钥')}
                      </Btn>
                    )}
                  </div>
                  {zernioChannel.connected_platforms.length > 0 && (
                    <div className="ac-auth-linked-chips">
                      {zernioChannel.connected_platforms.map((p) => (
                        <span key={p} className="ac-connector-pill ac-connector-pill--ok">
                          <Icon.Check size={11} />{connectorName(p)}
                        </span>
                      ))}
                    </div>
                  )}
                  {zernioChannel.error && <p className="ac-auth-card-error">{zernioChannel.error}</p>}
                </div>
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
                <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
                  <div className="ac-auth-actions ac-auth-actions--spread">
                    <StatusDot
                      tone="ok"
                      label={
                        upChannel.api_key_masked
                          ? t('当前密钥 {{key}}', { key: upChannel.api_key_masked })
                          : t('已配置')
                      }
                    />
                    {upChannel.source === 'file' && (
                      <Btn size="sm" variant="danger" loading={clearingUp} onClick={() => void clearUploadPost()}>
                        {t('清除本机保存的密钥')}
                      </Btn>
                    )}
                  </div>
                  {(upChannel.connected_platforms?.length || 0) > 0 && (
                    <div className="ac-auth-linked-chips">
                      {upChannel.connected_platforms.map((p) => (
                        <span key={p} className="ac-connector-pill ac-connector-pill--ok">
                          <Icon.Check size={11} />{connectorName(p)}
                        </span>
                      ))}
                    </div>
                  )}
                  {upChannel.error && <p className="ac-auth-card-error">{upChannel.error}</p>}
                </div>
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
      )}
    </Dialog>
  )
}

/* ==========================================================================
   Main Platform-Centric Connectors Center (100% shared: Home Modal & Settings)
   ========================================================================== */
export const PlatformConnectors: React.FC<{
  variant?: 'settings' | 'modal'
  onAuthorized?: (platform: string, overview?: ConnectorsOverview) => void
}> = ({ variant = 'settings', onAuthorized }) => {
  useTranslation()
  const [overview, setOverview] = useState<ConnectorsOverview | null>(null)
  const [loading, setLoading] = useState(true)
  const [refreshing, setRefreshing] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [authTarget, setAuthTarget] = useState<AuthDialogTarget | null>(null)

  const load = useCallback(async (isRefresh = false) => {
    if (isRefresh) setRefreshing(true)
    else setLoading(true)
    setError(null)
    try {
      const data = await connectorsApi.getOverview(true)
      setOverview(data)
    } catch (err) {
      setError(readApiDetail(err, t('发布失败')))
    } finally {
      setLoading(false)
      setRefreshing(false)
    }
  }, [])

  useEffect(() => {
    void load(false)
    return onConnectorsChanged(() => { void load(true) })
  }, [load])

  const cards = overview?.platforms?.length ? overview.platforms : FALLBACK_CARDS
  const directCards = cards.filter((c) => c.mode === 'direct')
  const overseasCards = cards.filter((c) => c.mode === 'overseas_gateway')
  const localCards = cards.filter((c) => c.mode === 'local_launcher')
  const connectedCount = overview?.connected_count ?? 0
  const overseasConnectedCount = overseasCards.filter((c) => c.connected).length

  const renderCard = (card: PlatformConnectorCard) => {
    const isLocal = card.mode === 'local_launcher'
    const isDirect = card.mode === 'direct'
    const gwLabel = gatewayBadge(card.gateway)

    return (
      <div
        key={card.platform}
        className={`ac-connector-card${card.connected && !isLocal ? ' is-connected' : ''}${isLocal ? ' is-local' : ''}`}
        data-platform={card.platform}
      >
        <div className="ac-connector-head">
          <div className="ac-connector-identity">
            <PlatformLogo platform={card.platform} size={34} className="ac-connector-icon" />
            <div className="ac-connector-titles">
              <span className="ac-connector-name">{connectorName(card.platform)}</span>
              <span className="ac-connector-desc">{connectorSubtitle(card)}</span>
            </div>
          </div>
          {isLocal ? (
            <span className="ac-connector-pill ac-connector-pill--ok">{t('publish.connectors.local_ready_badge')}</span>
          ) : card.connected ? (
            <span className="ac-connector-pill ac-connector-pill--ok">{gwLabel || t('已连接')}</span>
          ) : isDirect ? (
            <span className="ac-connector-pill">{t('publish.connectors.mode_direct')}</span>
          ) : null}
        </div>

        <div className="ac-connector-foot">
          <div className="ac-connector-meta">
            {isLocal ? (
              <StatusDot tone="ok" label={t('publish.connectors.local_zero_risk')} />
            ) : loading ? (
              <StatusDot tone="muted" label={t('还在处理中')} />
            ) : card.connected ? (
              <StatusDot
                tone="ok"
                label={card.account_label ? t('已连接 {{name}}', { name: card.account_label }) : t('已连接')}
              />
            ) : card.needs_reconnect ? (
              <StatusDot tone="error" label={t('publish.connectors.needs_reconnect')} />
            ) : (
              <StatusDot tone="muted" label={t('未连接')} />
            )}
          </div>
          <div className="ac-connector-actions">
            {isLocal ? (
              card.creator_upload_url ? (
                <Btn size="sm" variant="text" onClick={() => void openExternalLink(card.creator_upload_url!)}>
                  {t('publish.connectors.open_creator')}<Icon.External size={12} />
                </Btn>
              ) : null
            ) : (
              <Btn
                size="sm"
                variant={card.connected ? 'default' : 'cta'}
                onClick={() => setAuthTarget(card.platform as AuthDialogTarget)}
              >
                {card.connected
                  ? t('publish.connectors.manage')
                  : card.platform === 'bilibili'
                    ? t('publish.connectors.qr_connect')
                    : t('publish.connectors.connect')}
              </Btn>
            )}
          </div>
        </div>
      </div>
    )
  }

  return (
    <div className="ac-connectors-root">
      <div className="ac-connectors-topbar">
        <div className="ac-connectors-summary">
          <StatusDot
            tone={connectedCount > 0 ? 'ok' : 'muted'}
            label={t('publish.connectors.connected_summary', { count: connectedCount })}
          />
        </div>
        <div className="ac-connectors-group-actions">
          <Btn size="sm" loading={refreshing} onClick={() => void load(true)}>
            <Icon.Refresh size={13} />{t('刷新账号')}
          </Btn>
          {variant === 'settings' && (
            <Btn size="sm" onClick={() => void openExternalLink(publishGuideHref(i18n.language))}>
              {t('操作教程')}<Icon.External size={12} />
            </Btn>
          )}
        </div>
      </div>

      {error && <p className="ac-auth-card-error" role="alert">{error}</p>}

      {/* Group 1: Direct 1-click */}
      <section className="ac-connectors-group" aria-label={t('publish.connectors.group_direct')}>
        <div className="ac-connectors-group-head">
          <div>
            <h3 className="ac-connectors-group-title">
              {t('publish.connectors.group_direct')}
            </h3>
            <p className="ac-connectors-group-sub">{t('publish.connectors.group_direct_desc')}</p>
          </div>
        </div>
        <div className="ac-connectors-grid">
          {directCards.map(renderCard)}
        </div>
      </section>

      {/* Group 2: Overseas Unified Gateway */}
      <section className="ac-connectors-group" aria-label={t('publish.connectors.group_overseas')}>
        <div className="ac-connectors-group-head">
          <div>
            <h3 className="ac-connectors-group-title">
              {t('publish.connectors.group_overseas')}
              <span className="ac-connector-pill">Zernio · Upload-Post</span>
            </h3>
            <p className="ac-connectors-group-sub">
              {overseasConnectedCount > 0
                ? t('publish.connectors.overseas_lit_hint', { count: overseasConnectedCount })
                : t('publish.connectors.group_overseas_desc')}
            </p>
          </div>
          <div className="ac-connectors-group-actions">
            <Btn size="sm" onClick={() => setAuthTarget('overseas')}>
              {overseasConnectedCount > 0
                ? t('publish.connectors.manage_overseas_channel')
                : t('publish.connectors.connect_overseas_channel')}
            </Btn>
          </div>
        </div>
        <div className="ac-connectors-grid">
          {overseasCards.map(renderCard)}
        </div>
      </section>

      {/* Group 3: Domestic zero-risk local launcher */}
      <section className="ac-connectors-group" aria-label={t('publish.connectors.group_domestic')}>
        <div className="ac-connectors-group-head">
          <div>
            <h3 className="ac-connectors-group-title">
              {t('publish.connectors.group_domestic')}
            </h3>
            <p className="ac-connectors-group-sub">{t('publish.connectors.group_domestic_desc')}</p>
          </div>
        </div>
        <div className="ac-connectors-grid">
          {localCards.map(renderCard)}
        </div>
      </section>

      <PlatformAuthDialog
        open={authTarget !== null}
        platform={authTarget}
        overview={overview}
        onClose={() => setAuthTarget(null)}
        onAuthorized={(plat, next) => {
          if (next) setOverview(next)
          onAuthorized?.(plat, next)
        }}
      />
    </div>
  )
}

/* ==========================================================================
   Modal wrapper for Home / Publish pages ("Plugins / Connectors" drawer)
   ========================================================================== */
export const PlatformConnectorsDialog: React.FC<{
  open: boolean
  onClose: () => void
  onAuthorized?: (platform: string, overview?: ConnectorsOverview) => void
}> = ({ open, onClose, onAuthorized }) => {
  useTranslation()
  if (!open) return null
  return (
    <Dialog
      open={open}
      onClose={onClose}
      className="ac-connectors-dialog"
      title={t('publish.connectors.dialog_title')}
      description={t('publish.connectors.dialog_desc')}
      footer={
        <>
          <Btn size="sm" variant="text" onClick={() => void openExternalLink(publishGuideHref(i18n.language))}>
            {t('操作教程')}<Icon.External size={12} />
          </Btn>
          <div className="right">
            <Btn size="sm" variant="cta" onClick={onClose}>{t('完成')}</Btn>
          </div>
        </>
      }
    >
      <PlatformConnectors variant="modal" onAuthorized={onAuthorized} />
    </Dialog>
  )
}
