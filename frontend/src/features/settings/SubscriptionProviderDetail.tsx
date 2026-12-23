import { useEffect, useRef, useState } from 'react'
import { t } from '../../i18n'
import { acToast, Btn, Icon, StatusDot } from '../../ui'
import { copyTextToClipboard, openExternalLink } from '../../utils/externalLinks'
import { buildApiUrl } from '../../utils/apiConfig'
import type {
  ChatGPTSubscriptionPollResult,
  ChatGPTSubscriptionStartResult,
  ChatGPTSubscriptionStatus,
  Connection,
} from './modelSettingsApi'

const USAGE_URL = 'https://chatgpt.com/#settings/ConnectedApps'
const POLL_INTERVAL_MS = 1500

async function siwcRequest<T>(path: string, init?: RequestInit): Promise<T> {
  const resp = await fetch(buildApiUrl(path), {
    ...init,
    headers: { 'Content-Type': 'application/json', ...(init?.headers || {}) },
  })
  const data = await resp.json().catch(() => ({}))
  if (!resp.ok) {
    const detail = (data as { detail?: { message?: string } | string })?.detail
    const msg = typeof detail === 'string' ? detail : detail?.message
    throw new Error(msg || `HTTP ${resp.status}`)
  }
  return data as T
}

export default function SubscriptionProviderDetail({
  connection,
  signInDisabled = false,
  onConnected,
  onDisconnected,
}: {
  connection: Connection
  signInDisabled?: boolean
  onConnected: (payload: {
    connectionId: string
    accountLabel: string
    models: { id: string; display_name: string }[]
    supportsVision: boolean | null
  }) => void
  onDisconnected: (connectionId: string) => void
}) {
  const connectionId = connection.id || 'chatgpt_subscription'
  const [status, setStatus] = useState<ChatGPTSubscriptionStatus | null>(connection.oauth_status || null)
  const [attemptId, setAttemptId] = useState<string | null>(null)
  const [authUrl, setAuthUrl] = useState<string>('')
  const [copiedLink, setCopiedLink] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string>('')
  const pollTimer = useRef<number | null>(null)
  const copyTimer = useRef<number | null>(null)
  const pollGen = useRef(0)
  const alive = useRef(true)

  const clearPoll = () => {
    pollGen.current += 1
    if (pollTimer.current !== null) {
      window.clearTimeout(pollTimer.current)
      pollTimer.current = null
    }
  }

  const clearCopyTimer = () => {
    if (copyTimer.current !== null) {
      window.clearTimeout(copyTimer.current)
      copyTimer.current = null
    }
  }

  useEffect(() => {
    alive.current = true
    void (async () => {
      try {
        const current = await siwcRequest<ChatGPTSubscriptionStatus>(
          `/settings/subscriptions/chatgpt/status?connection_id=${encodeURIComponent(connectionId)}`,
        )
        if (alive.current) setStatus(current)
      } catch {
        // Keep hydrated status from settings response.
      }
    })()
    return () => {
      alive.current = false
      clearPoll()
      clearCopyTimer()
    }
  }, [connectionId])

  const handlePollResult = (res: ChatGPTSubscriptionPollResult) => {
    if (!alive.current) return
    if (res.status === 'pending') return
    clearPoll()
    setAttemptId(null)
    setAuthUrl('')
    setBusy(false)
    if (res.status === 'connected') {
      setError('')
      setStatus({
        supported: true,
        connected: true,
        status: 'connected',
        account_label: res.account_label || 'ChatGPT',
        needs_reauth: false,
      })
      onConnected({
        connectionId: res.connection_id || connectionId,
        accountLabel: res.account_label || 'ChatGPT',
        models: res.models || [],
        supportsVision: res.supports_vision ?? null,
      })
      return
    }
    if (res.status === 'cancelled') {
      setError('')
      return
    }
    setError(res.message || t('settings.providers.chatgpt_subscription.sign_in_failed'))
  }

  const startSignIn = async () => {
    clearPoll()
    const gen = pollGen.current
    setError('')
    setBusy(true)
    try {
      const started = await siwcRequest<ChatGPTSubscriptionStartResult>('/settings/subscriptions/chatgpt/start', {
        method: 'POST',
        body: JSON.stringify({ connection_id: connectionId }),
      })
      if (!alive.current || pollGen.current !== gen) return
      setAttemptId(started.attempt_id)
      setAuthUrl(started.auth_url)
      openExternalLink(started.auth_url)
      const schedulePoll = () => {
        if (!alive.current || pollGen.current !== gen) return
        pollTimer.current = window.setTimeout(async () => {
          pollTimer.current = null
          if (!alive.current || pollGen.current !== gen) return
          try {
            const res = await siwcRequest<ChatGPTSubscriptionPollResult>(
              `/settings/subscriptions/chatgpt/status/${encodeURIComponent(started.attempt_id)}`,
            )
            if (!alive.current || pollGen.current !== gen) return
            if (res.status === 'pending') {
              schedulePoll()
              return
            }
            handlePollResult(res)
          } catch {
            // Keep polling sequentially until deadline or explicit cancel.
            schedulePoll()
          }
        }, POLL_INTERVAL_MS)
      }
      schedulePoll()
    } catch (err: unknown) {
      if (!alive.current) return
      setBusy(false)
      const message = err instanceof Error ? err.message : ''
      setError(message || t('settings.providers.chatgpt_subscription.sign_in_failed'))
    }
  }

  const cancelSignIn = async () => {
    const active = attemptId
    clearPoll()
    clearCopyTimer()
    setAttemptId(null)
    setAuthUrl('')
    setCopiedLink(false)
    setBusy(false)
    if (active) {
      try {
        await siwcRequest(`/settings/subscriptions/chatgpt/cancel/${encodeURIComponent(active)}`, { method: 'POST' })
      } catch {
        // Ignore cancel errors on expired attempts.
      }
    }
  }

  const disconnect = async () => {
    clearPoll()
    setError('')
    setBusy(true)
    try {
      await siwcRequest('/settings/subscriptions/chatgpt/disconnect', {
        method: 'POST',
        body: JSON.stringify({ connection_id: connectionId }),
      })
      if (!alive.current) return
      setStatus({
        supported: true,
        connected: false,
        status: 'disconnected',
        account_label: '',
        needs_reauth: false,
      })
      onDisconnected(connectionId)
    } catch {
      if (alive.current) setError(t('settings.providers.chatgpt_subscription.disconnect_failed'))
    } finally {
      if (alive.current) setBusy(false)
    }
  }

  const copyAuthLink = async () => {
    if (!authUrl) return
    const ok = typeof copyTextToClipboard === 'function'
      ? await copyTextToClipboard(authUrl)
      : await navigator.clipboard?.writeText(authUrl).then(() => true, () => false)
    if (!alive.current) return
    if (ok) {
      setCopiedLink(true)
      clearCopyTimer()
      copyTimer.current = window.setTimeout(() => {
        if (alive.current) setCopiedLink(false)
      }, 2500)
      if (typeof acToast?.success === 'function') {
        acToast.success(t('settings.providers.chatgpt_subscription.link_copied'))
      }
      return
    }
    if (typeof acToast?.warning === 'function') {
      acToast.warning(t('请手动访问:{{value1}}', { value1: authUrl }), 8)
    }
  }

  const unsupported = status !== null && !status.supported
  const connected = Boolean(status?.connected && !status.needs_reauth)
  const needsReauth = Boolean(status?.needs_reauth)

  return (
    <div className="ac-subscription-panel" data-testid="chatgpt-subscription-panel">
      {unsupported && (
        <div className="ac-inline-warn" role="status">
          {t('settings.providers.chatgpt_subscription.desktop_only')}
        </div>
      )}

      {!unsupported && attemptId && (
        <div className="ac-subscription-wait" role="status">
          <p className="ac-note">{t('settings.providers.chatgpt_subscription.waiting_browser')}</p>
          <div className="ac-provider-test-row">
            {authUrl && (
              <>
                <Btn size="sm" variant="default" onClick={() => void openExternalLink(authUrl)}>
                  {t('settings.providers.chatgpt_subscription.reopen_browser')}
                  <Icon.External size={12} />
                </Btn>
                <Btn
                  size="sm"
                  variant="default"
                  data-testid="chatgpt-copy-auth-link"
                  onClick={() => void copyAuthLink()}
                >
                  {copiedLink
                    ? t('settings.providers.chatgpt_subscription.link_copied')
                    : t('settings.providers.chatgpt_subscription.copy_link')}
                </Btn>
              </>
            )}
            <Btn size="sm" variant="text" onClick={() => void cancelSignIn()}>
              {t('取消')}
            </Btn>
          </div>
        </div>
      )}

      {!unsupported && !attemptId && connected && (
        <div className="ac-subscription-connected">
          <div className="ac-provider-test-row">
            <StatusDot tone="ok" label={t('settings.providers.chatgpt_subscription.connected_as', { account: status?.account_label || 'ChatGPT' })} />
            <Btn size="sm" variant="text" onClick={() => openExternalLink(USAGE_URL)}>
              {t('settings.providers.chatgpt_subscription.manage_usage')}
              <Icon.External size={12} />
            </Btn>
            <Btn size="sm" variant="text" disabled={busy} onClick={() => void disconnect()}>
              {t('settings.providers.chatgpt_subscription.disconnect')}
            </Btn>
          </div>
        </div>
      )}

      {!unsupported && !attemptId && !connected && (
        <div className="ac-subscription-disconnected">
          {signInDisabled && (
            <p className="ac-inline-warn" role="status">
              {t('settings.providers.chatgpt_subscription.flag_disabled')}
            </p>
          )}
          {!signInDisabled && needsReauth && (
            <p className="ac-inline-warn" role="status">
              {t('settings.providers.chatgpt_subscription.session_expired')}
            </p>
          )}
          <div className="ac-provider-test-row">
            <Btn size="sm" variant="cta" disabled={busy || signInDisabled} onClick={() => void startSignIn()}>
              {needsReauth
                ? t('settings.providers.chatgpt_subscription.reconnect')
                : t('settings.providers.chatgpt_subscription.sign_in')}
            </Btn>
          </div>
        </div>
      )}

      {error && (
        <p className="ac-inline-error" role="alert">
          {error}
        </p>
      )}

      <p className="ac-note" style={{ marginTop: 10 }}>
        {t('settings.providers.chatgpt_subscription.capabilities_note')}
      </p>
    </div>
  )
}
