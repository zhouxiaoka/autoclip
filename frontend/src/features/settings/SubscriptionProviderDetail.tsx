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

export function resolveChatGPTAuthSurface(explicitSurface?: 'home_setup' | 'settings'): 'home_setup' | 'settings' {
  if (explicitSurface === 'home_setup' || explicitSurface === 'settings') return explicitSurface
  try {
    const search = typeof window !== 'undefined' ? (window.location?.search || '') : ''
    const hash = typeof window !== 'undefined' ? (window.location?.hash || '') : ''
    const query = search || (hash.includes('?') ? hash.slice(hash.indexOf('?')) : '')
    const params = new URLSearchParams(query)
    if (params.get('surface') === 'home_setup' || params.get('return_import') === '1') {
      return 'home_setup'
    }
  } catch { /* fallback to settings */ }
  return 'settings'
}

export function resolveChatGPTAuthFailure(res: Pick<ChatGPTSubscriptionPollResult, 'status' | 'reason' | 'error_code' | 'message'>): {
  reason: string
  messageKey: string
  fallbackMessage?: string
} {
  const code = String(res.reason || res.error_code || (res.status === 'expired' ? 'expired' : '')).trim().toLowerCase()
  if (code === 'oauth_code_invalid_grant' || code === 'invalid_grant' || code === 'token_exchange_failed') {
    return { reason: code === 'invalid_grant' ? 'oauth_code_invalid_grant' : code, messageKey: 'settings.providers.chatgpt_subscription.error_invalid_grant' }
  }
  if (
    code === 'oauth_invalid_client'
    || code === 'invalid_client'
    || code === 'oauth_unauthorized_client'
    || code === 'oauth_invalid_scope'
  ) {
    return { reason: code === 'invalid_client' ? 'oauth_invalid_client' : code, messageKey: 'settings.providers.chatgpt_subscription.error_invalid_client' }
  }
  if (
    code === 'oauth_http_401'
    || code === 'subscription_required'
    || code === 'ineligible_plan'
    || code === 'free_plan_unsupported'
  ) {
    return { reason: code, messageKey: 'settings.providers.chatgpt_subscription.error_plan_ineligible' }
  }
  if (code === 'access_denied') {
    return { reason: 'access_denied', messageKey: 'settings.providers.chatgpt_subscription.error_access_denied' }
  }
  if (code === 'expired' || code === 'timeout') {
    return { reason: code, messageKey: 'settings.providers.chatgpt_subscription.error_expired' }
  }
  return {
    reason: code || 'unknown',
    messageKey: 'settings.providers.chatgpt_subscription.sign_in_failed',
    fallbackMessage: res.message || undefined,
  }
}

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
  surface,
  onConnected,
  onDisconnected,
  onSwitchToApiKey,
  onSwitchProvider,
}: {
  connection: Connection
  signInDisabled?: boolean
  surface?: 'home_setup' | 'settings'
  onConnected: (payload: {
    connectionId: string
    accountLabel: string
    models: { id: string; display_name: string }[]
    supportsVision: boolean | null
  }) => void
  onDisconnected: (connectionId: string) => void
  onSwitchToApiKey?: () => void
  onSwitchProvider?: (providerId: string) => void
}) {
  const connectionId = connection.id || 'chatgpt_subscription'
  const [status, setStatus] = useState<ChatGPTSubscriptionStatus | null>(connection.oauth_status || null)
  const [attemptId, setAttemptId] = useState<string | null>(null)
  const [authUrl, setAuthUrl] = useState<string>('')
  const [copiedLink, setCopiedLink] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string>('')
  const [errorReason, setErrorReason] = useState<string>('')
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
      setErrorReason('')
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
      setErrorReason('')
      return
    }
    const mapped = resolveChatGPTAuthFailure(res)
    setErrorReason(mapped.reason)
    setError(mapped.fallbackMessage || t(mapped.messageKey))
  }

  const startSignIn = async () => {
    clearPoll()
    clearCopyTimer()
    const gen = pollGen.current
    setError('')
    setErrorReason('')
    setAttemptId(null)
    setAuthUrl('')
    setCopiedLink(false)
    setBusy(true)
    try {
      const authSurface = resolveChatGPTAuthSurface(surface)
      const started = await siwcRequest<ChatGPTSubscriptionStartResult>('/settings/subscriptions/chatgpt/start', {
        method: 'POST',
        body: JSON.stringify({ connection_id: connectionId, surface: authSurface }),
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
      setErrorReason('start_failed')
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
          {!signInDisabled && (
            <p className="ac-note" data-testid="chatgpt-plan-requirement">
              {t('settings.providers.chatgpt_subscription.plan_requirement')}
            </p>
          )}
          {!signInDisabled && needsReauth && !error && (
            <p className="ac-inline-warn" role="status" data-testid="chatgpt-session-expired">
              {t('settings.providers.chatgpt_subscription.session_expired')}
            </p>
          )}
          <div className="ac-provider-test-row">
            <Btn size="sm" variant="cta" disabled={busy || signInDisabled} data-testid="chatgpt-sign-in-btn" onClick={() => void startSignIn()}>
              {needsReauth && !error
                ? t('settings.providers.chatgpt_subscription.reconnect')
                : error
                  ? t('settings.providers.chatgpt_subscription.retry_sign_in')
                  : t('settings.providers.chatgpt_subscription.sign_in')}
            </Btn>
            {onSwitchToApiKey && (
              <Btn size="sm" variant="text" disabled={busy} data-testid="chatgpt-fallback-api-key-btn" onClick={onSwitchToApiKey}>
                {t('settings.providers.chatgpt_subscription.fallback_api_key')}
              </Btn>
            )}
          </div>
        </div>
      )}

      {error && (
        <div className="ac-inline-error" role="alert" data-testid="chatgpt-auth-error" data-error-reason={errorReason || 'unknown'}>
          <p style={{ margin: 0 }}>{error}</p>
          {(onSwitchProvider || onSwitchToApiKey) && (
            <div className="ac-provider-test-row" data-testid="chatgpt-rescue-alternatives" style={{ marginTop: 8, flexWrap: 'wrap', gap: 6 }}>
              {onSwitchProvider && (
                <>
                  <Btn size="sm" variant="default" data-testid="chatgpt-rescue-gemini-btn" onClick={() => onSwitchProvider('gemini')}>
                    {t('settings.providers.chatgpt_subscription.rescue_gemini')}
                  </Btn>
                  <Btn size="sm" variant="default" data-testid="chatgpt-rescue-ollama-btn" onClick={() => onSwitchProvider('ollama')}>
                    {t('settings.providers.chatgpt_subscription.rescue_ollama')}
                  </Btn>
                  <Btn size="sm" variant="default" data-testid="chatgpt-rescue-apimart-btn" onClick={() => onSwitchProvider('apimart')}>
                    {t('settings.providers.chatgpt_subscription.rescue_apimart')}
                  </Btn>
                </>
              )}
              {onSwitchToApiKey && (
                <Btn size="sm" variant="text" data-testid="chatgpt-error-fallback-api-key-btn" onClick={onSwitchToApiKey}>
                  {t('settings.providers.chatgpt_subscription.fallback_api_key')}
                </Btn>
              )}
            </div>
          )}
        </div>
      )}

      <p className="ac-note" style={{ marginTop: 10 }}>
        {t('settings.providers.chatgpt_subscription.capabilities_note')}
      </p>
    </div>
  )
}
