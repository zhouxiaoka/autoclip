import React, { useCallback, useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import i18n, { t } from '../i18n'
import { Btn, Dialog, Icon, StatusDot } from '../ui'
import { openExternalLink } from '../utils/externalLinks'
import { BilibiliAuthPanel } from './BilibiliAuthPanel'
import { BlueskyAuthPanel } from './BlueskyAuthPanel'
import {
  connectorName,
  connectorSubtitle,
  FALLBACK_CARDS,
  gatewayBadge,
  type AuthDialogTarget,
} from './connectorMeta'
import {
  connectorsApi,
  onConnectorsChanged,
  type ConnectorsOverview,
  type PlatformConnectorCard,
} from './connectorsApi'
import { publishGuideHref } from './guide'
import { OverseasGatewayPanel } from './OverseasGatewayPanel'
import { PlatformLogo } from './PlatformLogo'
import { readApiDetail } from './uploadPost'
import './connectors.css'

export type { AuthDialogTarget }

/* ==========================================================================
   Inline Auth Dialog (1-click contextual auth for any platform)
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
  const [savingZernio, setSavingZernio] = useState(false)
  const [savingUp, setSavingUp] = useState(false)

  const refreshOverview = useCallback(async (): Promise<ConnectorsOverview | null> => {
    try {
      const next = await connectorsApi.getOverview(true)
      setOverview(next)
      return next
    } catch {
      return null
    }
  }, [])

  useEffect(() => {
    if (initialOverview) setOverview(initialOverview)
  }, [initialOverview])

  useEffect(() => {
    setError(null)
    if (open && platform && !initialOverview) {
      void refreshOverview()
    }
  }, [open, platform, initialOverview, refreshOverview])

  if (!open || !platform) return null

  const isOverseas = platform !== 'bilibili' && platform !== 'bluesky'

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
      closable
      closeLabel={t('关闭')}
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
        <BilibiliAuthPanel
          active={open && platform === 'bilibili'}
          channel={overview?.channels?.bilibili}
          error={error}
          setError={setError}
          refreshOverview={refreshOverview}
          onAuthorized={onAuthorized}
          onClose={onClose}
        />
      )}

      {platform === 'bluesky' && (
        <BlueskyAuthPanel
          channel={overview?.channels?.bluesky}
          error={error}
          setError={setError}
          refreshOverview={refreshOverview}
          onAuthorized={onAuthorized}
          onClose={onClose}
        />
      )}

      {isOverseas && (
        <OverseasGatewayPanel
          open={open}
          platform={platform}
          overview={overview}
          initialOverview={initialOverview}
          error={error}
          setError={setError}
          savingZernio={savingZernio}
          setSavingZernio={setSavingZernio}
          savingUp={savingUp}
          setSavingUp={setSavingUp}
          refreshOverview={refreshOverview}
          onAuthorized={onAuthorized}
          onClose={onClose}
        />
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
      closable
      closeLabel={t('关闭')}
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
