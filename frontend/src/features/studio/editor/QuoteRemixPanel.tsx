import { useEffect, useRef, useState } from 'react'
import { t } from '../../../i18n'
import { Btn, fmtDuration, Icon, Segmented } from '../../../ui'
import { studioApi } from '../api'
import type { Draft, Scene, SubtitleCue } from '../types'
import {
  addProjectQuotes, arrangeQuotes, planRemix, quoteRequest, remixDraft, suggestedRows,
  type QuoteAction, type QuoteRow, type RemixLimit,
} from './quoteRemix'

interface Props {
  initial: QuoteRow[]
  draft: Draft
  projectId: string
  siblings: Draft[]
  transcript: SubtitleCue[]
  sourcePages: SubtitleCue[]
  auditionScene?: Scene
  onPlaySequence: (scenes: Scene[]) => void
  onStopAudition: () => void
  onCreate: (snapshot: Draft, copySession: string) => Promise<void>
}

const seconds = (value: number) => t('studio.remix.seconds', { seconds: Number(value.toFixed(3)) })

export default function QuoteRemixPanel({
  initial, draft, siblings, projectId, transcript, sourcePages,
  auditionScene, onPlaySequence, onStopAudition, onCreate,
}: Props) {
  const [rows, setRows] = useState(initial)
  const [limit, setLimit] = useState<RemixLimit>(draft.remix_limit_seconds ?? 0)
  const [topic, setTopic] = useState('')
  const [pending, setPending] = useState(false)
  const [proposal, setProposal] = useState<{ rows: QuoteRow[]; reason: string }>()
  const request = useRef<AbortController>()
  const list = useRef<HTMLOListElement>(null)
  const [saving, setSaving] = useState(false)
  const copySession = useRef<string>()
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')

  const { scenes, over, skipped, picked } = planRemix(rows, limit)
  const enabled = rows.filter(r => r.included).length
  const proposed = proposal?.rows.filter(r => r.included)
  const cueCount = picked.reduce((n, r) => n + (r.addedCues?.length ?? 0), draft.packaging?.cues.length ?? 0)
  const selected = new Set(scenes)
  const proposalIndex = new Map(proposed?.map((r, i) => [r.number, i + 1]))
  const total = scenes.reduce((sum, s) => sum + (s.end - s.start), 0)
  const invalid = !enabled ? t('studio.remix.empty')
    : over ? t('studio.remix.over', { seconds: Number(over.toFixed(3)) })
    : scenes.length > 30 ? t('studio.remix.too_many')
    : cueCount > 600 ? t('studio.remix.too_many_cues')
    : !scenes.length ? t('studio.remix.no_fit') : ''

  const invalidate = () => {
    request.current?.abort()
    request.current = undefined
    setPending(false)
    setProposal(undefined)
  }

  // Keep unmount cleanup strict: stop main-player audition and abort in-flight AI suggestion.
  useEffect(() => () => {
    request.current?.abort()
    onStopAudition()
  }, [onStopAudition])

  const edit = (index: number, action: QuoteAction) => {
    invalidate()
    onStopAudition()
    setError('')
    setNotice('')
    setRows(current => arrangeQuotes(current, index, action))
  }

  const append = (siblingId: string) => {
    const sibling = siblings.find(item => item.id === siblingId)
    if (!sibling) return
    invalidate()
    onStopAudition()
    const added = addProjectQuotes(rows, draft, sibling, transcript, sourcePages)
    setRows(added.rows)
    setError('')
    if (added.rows.length > rows.length) {
      setNotice(added.skippedLongCaptions ? t('studio.remix.captions_too_long') : '')
    } else {
      setNotice(added.skippedLongCaptions ? t('studio.remix.captions_too_long') : t('studio.remix.no_new'))
    }
  }

  const suggest = async () => {
    const payload = quoteRequest(rows, limit, topic)
    if (!payload) return
    invalidate()
    onStopAudition()
    const controller = new AbortController()
    request.current = controller
    setPending(true)
    setError('')
    try {
      const reply = await studioApi.suggestRemix(projectId, draft.id, payload, controller.signal)
      if (request.current !== controller) return
      const next = suggestedRows(rows, reply.order, limit)
      if (next) setProposal({ rows: next, reason: reply.reason })
      else setError(t('studio.remix.ai_error'))
    } catch {
      if (request.current === controller) setError(t('studio.remix.ai_error'))
    } finally {
      if (request.current === controller) {
        request.current = undefined
        setPending(false)
      }
    }
  }

  const create = async () => {
    if (invalid || saving) return
    invalidate()
    onStopAudition()
    setSaving(true)
    setError('')
    try {
      copySession.current ??= crypto.randomUUID().replace(/-/g, '')
      await onCreate(remixDraft(draft, picked, limit), copySession.current)
    } catch {
      setSaving(false)
      setError(t('studio.remix.save_error'))
    }
  }

  const handleReset = () => {
    invalidate()
    onStopAudition()
    setRows(initial)
    setLimit(draft.remix_limit_seconds ?? 0)
    setTopic('')
    setError('')
    setNotice('')
  }

  return (
    <fieldset className="wb-remix-inline" disabled={saving}>
      <div className="wb-remix-head">
        <p className="wb-remix-intro">{t('studio.remix.intro')}</p>

        <div className="wb-remix-summary-row">
          <span className="wb-remix-stat">
            {t('studio.remix.selected')} {scenes.length} · {seconds(total)}
          </span>
          <div className="wb-remix-summary-btns">
            <Btn
              size="sm"
              disabled={!scenes.length}
              onClick={() => (auditionScene ? onStopAudition() : onPlaySequence(scenes))}
            >
              {auditionScene ? t('studio.remix.stop') : t('studio.remix.play')}
            </Btn>
            <Btn size="sm" disabled={saving} onClick={handleReset}>
              {t('studio.remix.reset')}
            </Btn>
          </div>
        </div>

        <div className="wb-remix-limit-row">
          <Segmented<'0' | '15' | '30' | '60'>
            size="sm"
            ariaLabel={t('studio.remix.limit')}
            value={String(limit) as '0' | '15' | '30' | '60'}
            onChange={value => {
              invalidate()
              onStopAudition()
              setLimit(Number(value) as RemixLimit)
              setError('')
            }}
            options={[
              { value: '0', label: t('studio.remix.unlimited') },
              { value: '15', label: seconds(15) },
              { value: '30', label: seconds(30) },
              { value: '60', label: seconds(60) },
            ]}
          />
        </div>

        {siblings.length > 0 && (
          <select
            className="wb-remix-field"
            value=""
            aria-label={t('studio.remix.add_draft')}
            onChange={event => append(event.currentTarget.value)}
          >
            <option value="" disabled>{t('studio.remix.add_draft')}</option>
            {siblings.map(d => <option key={d.id} value={d.id}>{d.title}</option>)}
          </select>
        )}

        <details className="wb-remix-ai" onToggle={e => { if (!e.currentTarget.open) invalidate() }}>
          <summary>{t('studio.remix.ai')}</summary>
          <input
            className="wb-remix-field"
            type="text"
            maxLength={300}
            value={topic}
            aria-label={t('studio.remix.topic')}
            placeholder={t('studio.remix.topic')}
            onChange={e => { invalidate(); setTopic(e.target.value) }}
          />
          <p className="wb-remix-ai-note">{t('studio.remix.ai_notice')}</p>
          {enabled > 120 && <p className="wb-remix-alert" role="alert">{t('studio.remix.ai_max')}</p>}
          {proposal && proposed && (
            <div className="wb-remix-proposal" role="status">
              <strong>
                {t('studio.remix.proposal')} · {proposed.map(r => r.number).join(' → ')} ·{' '}
                {seconds(proposed.reduce((sum, r) => sum + r.scene.end - r.scene.start, 0))}
              </strong>
              {proposal.reason && <p>{proposal.reason}</p>}
            </div>
          )}
          <div className="wb-remix-actions">
            {proposal && proposed ? (
              <>
                <Btn size="sm" onClick={() => (auditionScene ? onStopAudition() : onPlaySequence(proposed.map(r => r.scene)))}>
                  {auditionScene ? t('studio.remix.stop') : t('studio.remix.play')}
                </Btn>
                <Btn size="sm" onClick={() => { invalidate(); onStopAudition(); setRows(proposal.rows); list.current?.scrollTo(0, 0) }}>
                  {t('studio.remix.apply')}
                </Btn>
              </>
            ) : (
              <Btn
                size="sm"
                loading={pending}
                disabled={pending || !!over || !enabled || enabled > 120 || !picked.length || rows.filter(r => r.locked).length > 30}
                onClick={() => void suggest()}
              >
                {t('studio.remix.suggest')}
              </Btn>
            )}
            {(pending || proposal) && <Btn size="sm" onClick={invalidate}>{t('取消')}</Btn>}
          </div>
        </details>

        {invalid ? (
          <p className="wb-remix-alert" role="alert">{invalid}</p>
        ) : skipped > 0 ? (
          <p className="wb-remix-status" role="status">{t('studio.remix.skipped', { count: skipped })}</p>
        ) : null}
        {notice && <p className="wb-remix-status" role="status">{notice}</p>}
        {error && <p className="wb-remix-alert" role="alert">{error}</p>}
      </div>

      <ol className="wb-remix-list" ref={list}>
        {rows.map(({ number, scene, locked, included, fromDraft }, i) => (
          <li
            key={number}
            aria-current={auditionScene === scene}
            className={proposalIndex.has(number) ? 'is-proposed' : selected.has(scene) ? '' : 'is-skipped'}
          >
            <input
              type="checkbox"
              aria-label={t('studio.remix.include') + ' ' + number}
              checked={included}
              disabled={locked}
              onChange={() => edit(i, 'include')}
            />
            <div className="wb-remix-card-body">
              <button
                className="wb-remix-quote"
                type="button"
                title={t('studio.remix.audition')}
                onClick={() => onPlaySequence([scene])}
              >
                <span className="wb-remix-meta">
                  <Icon.Play size={11} />
                  {number} · {fmtDuration(scene.start)} · {seconds(scene.end - scene.start)}
                  {proposalIndex.has(number) && <b>{t('studio.remix.ai')} #{proposalIndex.get(number)}</b>}
                </span>
                {fromDraft && <small>{fromDraft}</small>}
                <span className="wb-remix-text">{scene.evidence}</span>
              </button>
              <div className="wb-remix-actions">
                <button type="button" onClick={() => edit(i, 'open')}>{t('studio.remix.open')}</button>
                <button type="button" aria-pressed={locked} onClick={() => edit(i, 'lock')}>{t('studio.remix.lock')}</button>
                <button
                  type="button"
                  aria-label={t('studio.remix.earlier') + ' ' + number}
                  title={t('studio.remix.earlier')}
                  disabled={!i}
                  onClick={() => edit(i, 'earlier')}
                >
                  <Icon.Up size={13} />
                </button>
                <button
                  type="button"
                  aria-label={t('studio.remix.later') + ' ' + number}
                  title={t('studio.remix.later')}
                  disabled={i === rows.length - 1}
                  onClick={() => edit(i, 'later')}
                >
                  <Icon.Down size={13} />
                </button>
              </div>
            </div>
          </li>
        ))}
      </ol>

      <div className="wb-remix-footer">
        <Btn
          variant="cta"
          className="wb-remix-save-btn"
          loading={saving}
          disabled={!!invalid || saving || pending || !!proposal}
          onClick={() => void create()}
        >
          {t('studio.remix.create')}
        </Btn>
      </div>
    </fieldset>
  )
}
