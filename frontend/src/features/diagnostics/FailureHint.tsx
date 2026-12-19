import { useEffect, useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { t } from '../../i18n'
import { useTranslation } from 'react-i18next'
import { acToast } from '../../ui/toast'
import { diagnosticsApi } from '../../services/api'
import {
  FAILURE_HINT_MAX_MS,
  FAILURE_HINT_MS,
  HINT_COPY,
  buildOptInConsentPayload,
  canSubmitOptIn,
  claimFailureHint,
  createHintTimer,
  createOptInSelection,
  hintKind,
  setOptInLogs,
  setOptInMedia,
  taskOrigin,
  type HintKind,
  type OptInSelection,
} from './failureHintPolicy'

type ProjectLike = Parameters<typeof taskOrigin>[0]

/** First-failure diagnostics prompt. Strict opt-in: dismissing keeps both switches off and never enables consent. */
export default function FailureHint({ active, project }: { active: boolean; project: ProjectLike }) {
  useTranslation()
  const navigate = useNavigate()
  const [kind, setKind] = useState<HintKind | null>(null)
  const [selection, setSelection] = useState<OptInSelection>(() => createOptInSelection())
  const [submitting, setSubmitting] = useState(false)
  const timer = useRef<ReturnType<typeof createHintTimer> | null>(null)
  const root = useRef<HTMLDivElement | null>(null)

  useEffect(() => {
    if (!active) return
    let live = true
    const read = diagnosticsApi.consent
    if (typeof read !== 'function') return
    read()
      .then((grant) => {
        if (!live || !claimFailureHint()) return
        setSelection(createOptInSelection())
        setKind(hintKind(taskOrigin(project), grant))
      })
      .catch(() => {
        /* Can't tell whether sending is on. Stay quiet instead of claiming a send. */
      })
    return () => { live = false }
  }, [active, project])

  useEffect(() => {
    if (kind !== 'on') return
    const clock = createHintTimer(FAILURE_HINT_MS, () => setKind(null))
    timer.current = clock
    clock.start()
    const cap = window.setTimeout(() => setKind(null), FAILURE_HINT_MAX_MS)
    return () => {
      clock.stop()
      window.clearTimeout(cap)
    }
  }, [kind])

  const pausedInside = (next: EventTarget | null) => next instanceof Node && root.current?.contains(next)

  const handleDismiss = () => {
    setSelection(createOptInSelection())
    setKind(null)
  }

  const handleSubmit = async () => {
    const payload = buildOptInConsentPayload(selection)
    if (!payload || submitting) return
    setSubmitting(true)
    try {
      await diagnosticsApi.setConsent(payload)
      if (typeof window !== 'undefined') {
        window.dispatchEvent(new Event('autoclip-diagnostics-consent'))
      }
      acToast.success(t('diagnostics.optin.saved'))
      setKind(null)
    } catch {
      acToast.warning(t('诊断设置没有保存，请重试。'))
    } finally {
      setSubmitting(false)
    }
  }

  if (!kind || typeof document === 'undefined') return null

  if (kind === 'optin') {
    const canSubmit = canSubmitOptIn(selection)
    return (
      <div
        ref={root}
        className="ac-failure-hint ac-failure-hint--optin"
        role="region"
        aria-live="polite"
        aria-label={t('diagnostics.optin.title')}
        data-testid="failure-hint-optin"
      >
        <div className="ac-failure-hint__head">
          <span className="ac-failure-hint__title">{t('diagnostics.optin.title')}</span>
          <button
            type="button"
            className="ac-failure-hint-link"
            onClick={() => navigate('/settings?section=diagnostics')}
          >{t('设置')}</button>
        </div>
        <div className="ac-failure-hint__checks">
          <label className="ac-failure-hint__check">
            <input
              type="checkbox"
              data-testid="failure-hint-consent-logs"
              checked={selection.logs}
              disabled={submitting}
              onChange={(e) => setSelection((cur) => setOptInLogs(cur, e.target.checked))}
            />
            <span>{t('diagnostics.optin.logs')}</span>
          </label>
          <label className={`ac-failure-hint__check${!selection.logs ? ' is-disabled' : ''}`}>
            <input
              type="checkbox"
              data-testid="failure-hint-consent-media"
              checked={selection.media}
              disabled={!selection.logs || submitting}
              onChange={(e) => setSelection((cur) => setOptInMedia(cur, e.target.checked))}
            />
            <span>{t('diagnostics.optin.media')}</span>
          </label>
        </div>
        <div className="ac-failure-hint__actions">
          <button
            type="button"
            className="ac-failure-hint__btn-secondary"
            data-testid="failure-hint-dismiss"
            disabled={submitting}
            onClick={handleDismiss}
          >{t('diagnostics.optin.dismiss')}</button>
          <button
            type="button"
            className="ac-failure-hint__btn-primary"
            data-testid="failure-hint-submit"
            disabled={!canSubmit || submitting}
            onClick={() => void handleSubmit()}
          >{t('diagnostics.optin.submit')}</button>
        </div>
      </div>
    )
  }

  return (
    <div
      ref={root}
      className="ac-failure-hint"
      role="status"
      aria-live="polite"
      onMouseEnter={() => timer.current?.pause()}
      onMouseLeave={event => { if (!pausedInside(event.relatedTarget)) timer.current?.resume() }}
      onFocus={() => timer.current?.pause()}
      onBlur={event => { if (!pausedInside(event.relatedTarget)) timer.current?.resume() }}
    >
      <span>{t(HINT_COPY.on)}</span>
      <button
        type="button"
        className="ac-failure-hint-link"
        onClick={() => navigate('/settings?section=diagnostics')}
      >{t('设置')}</button>
    </div>
  )
}
