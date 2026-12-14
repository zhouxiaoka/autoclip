import { useEffect, useRef, useState } from 'react'
import { t } from '../../../i18n'
import { Btn, Dialog, fmtDuration, Icon, Segmented } from '../../../ui'
import { studioApi, type SourcePreview } from '../api'
import type { Draft, Scene, SubtitleCue } from '../types'
import {
  addProjectQuotes, arrangeQuotes, planRemix, quoteRequest, remixDraft, suggestedRows,
  type QuoteAction, type QuoteRow, type RemixLimit,
} from './quoteRemix'

interface Props {
  initial: QuoteRow[]
  source: string
  sourcePreview: SourcePreview
  onPreparePreview: () => Promise<void>
  draft: Draft
  projectId: string
  siblings: Draft[]
  transcript: SubtitleCue[]
  sourcePages: SubtitleCue[]
  onCreate: (snapshot: Draft, copySession: string) => Promise<void>
  onClose: () => void
}

const seconds = (value: number) => t('studio.remix.seconds', { seconds: Number(value.toFixed(3)) })

export default function QuoteRemixDialog({
  initial, source, sourcePreview, onPreparePreview, onCreate, onClose, draft, siblings, projectId, transcript, sourcePages,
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
  const [playing, setPlaying] = useState<Scene>()
  const [failedSource, setFailedSource] = useState<string>()
  const preparing = sourcePreview.status === 'queued' || sourcePreview.status === 'running'
  const video = useRef<HTMLVideoElement>(null)
  const queue = useRef<Scene[]>([])
  const { scenes, over, skipped, picked } = planRemix(rows, limit)
  const enabled = rows.filter(r => r.included).length
  const proposed = proposal?.rows.filter(r => r.included)
  const cueCount = picked.reduce((n, r) => n + (r.addedCues?.length ?? 0), draft.packaging?.cues.length ?? 0)
  const selected = new Set(scenes)
  const proposalIndex = new Map(proposed?.map((r, i) => [r.number, i + 1]))
  const total = scenes.reduce((sum, s) => sum + (s.end - s.start), 0)
  const invalid = over ? t('studio.remix.over', { seconds: Number(over.toFixed(3)) })
    : scenes.length > 30 ? t('studio.remix.too_many')
    : cueCount > 600 ? t('studio.remix.too_many_cues')
    : !scenes.length ? (skipped ? t('studio.remix.no_fit') : t('studio.remix.empty')) : ''

  // Isolate audition from the workbench playhead, history and autosave.
  const stop = () => {
    queue.current = []
    video.current?.pause()
    setPlaying(undefined)
  }
  const play = (clips: Scene[]) => {
    const player = video.current
    if (!clips.length || !player) return stop()
    queue.current = clips
    setError('')
    setPlaying(clips[0])
    player.currentTime = clips[0].start
    void player.play().catch(() => {
      if (queue.current !== clips) return
      stop()
      setFailedSource(source)
    })
  }
  const advance = () => {
    const player = video.current
    const current = queue.current[0]
    if (player && current && !player.seeking && (player.ended || player.currentTime >= current.end)) {
      play(queue.current.slice(1))
    }
  }
  useEffect(() => {
    const player = video.current
    return () => { request.current?.abort(); queue.current = []; player?.pause() }
  }, [])
  useEffect(() => {
    if (!playing) return
    const timer = window.setInterval(advance, 25)
    return () => window.clearInterval(timer)
  }, [playing])

  const invalidate = () => {
    stop()
    request.current?.abort()
    setPending(false)
    setProposal(undefined)
    setError('')
  }
  const edit = (index: number, action: QuoteAction) => {
    invalidate()
    setRows(arrangeQuotes(rows, index, action))
  }
  const append = (id: string) => {
    const donor = siblings.find(d => d.id === id)
    if (!donor) return
    invalidate()
    const { rows: next, skippedLongCaptions } = addProjectQuotes(rows, draft, donor, transcript, sourcePages)
    if (skippedLongCaptions) setError(t('studio.remix.captions_too_long'))
    else if (next.length === rows.length) setError(t('studio.remix.no_new'))
    if (next.length === rows.length) return
    setRows(next)
    requestAnimationFrame(() => list.current?.children[rows.length]?.scrollIntoView({ block: 'nearest' }))
  }
  const suggest = async () => {
    invalidate()
    const controller = new AbortController()
    request.current = controller
    setPending(true)
    try {
      const reply = await studioApi.suggestRemix(projectId, draft.id, quoteRequest(rows, limit, topic), controller.signal)
      if (controller.signal.aborted) return
      const next = suggestedRows(rows, reply.order, limit)
      if (next) setProposal({ rows: next, reason: typeof reply.reason === 'string' ? reply.reason : '' })
      else setError(t('studio.remix.ai_error'))
    } catch {
      if (!controller.signal.aborted) setError(t('studio.remix.ai_error'))
    } finally {
      if (!controller.signal.aborted) setPending(false)
    }
  }
  const create = async () => {
    if (saving || invalid || pending || proposal) return
    stop()
    setSaving(true)
    setError('')
    try {
      // A retry in this dialog can recover a saved copy after a lost response.
      copySession.current ??= Array.from(crypto.getRandomValues(new Uint8Array(16)),
        byte => byte.toString(16).padStart(2, '0')).join('')
      await onCreate(remixDraft(draft, picked, limit), copySession.current)
    } catch {
      setSaving(false)
      setError(t('studio.remix.save_error'))
    }
  }

  return (
    <Dialog open closable={!saving} onClose={() => { if (!saving) onClose() }}
      title={t('studio.remix.title')} closeLabel={t('studio.remix.close')}
      description={t('studio.remix.intro')} className="wb-remix-dialog"
      footer={<>
        <Btn size="sm" disabled={saving} onClick={() => { invalidate(); setRows(initial); setLimit(draft.remix_limit_seconds ?? 0); setTopic('') }}>
          {t('studio.remix.reset')}
        </Btn>
        <Btn variant="cta" loading={saving} disabled={!!invalid || saving || pending || !!proposal} onClick={() => void create()}>
          {t('studio.remix.create')}
        </Btn>
      </>}>
      <fieldset className="wb-remix" disabled={saving}>
        <section className="wb-remix-preview">
          <video ref={video} src={source} playsInline preload="metadata" aria-label={t('studio.remix.source')}
            onLoadedMetadata={e => { e.currentTarget.currentTime = queue.current[0]?.start ?? initial[0].scene.start }}
            onEmptied={stop} onPlaying={() => setFailedSource(undefined)}
            onError={() => { stop(); setFailedSource(source) }}
            onEnded={advance} onTimeUpdate={advance} />
          {sourcePreview.status !== 'completed' && (preparing || failedSource === source || sourcePreview.status === 'failed') && (
            <Btn size="sm" disabled={preparing} onClick={() => void onPreparePreview()}>
              {preparing ? t('正在生成兼容预览…') : t('原片无法播放 · 生成兼容预览')}
            </Btn>
          )}
          {sourcePreview.status === 'completed' && failedSource === source && <p role="alert">{t('studio.remix.preview_error')}</p>}
          {sourcePreview.status === 'failed' && sourcePreview.error && <p role="alert">{t(sourcePreview.error)}</p>}
          <div className="wb-remix-toolbar">
            <Btn size="sm" disabled={!playing && !!invalid} onClick={() => playing ? stop() : play(scenes)}>
              {playing ? t('studio.remix.stop') : t('studio.remix.play')}
            </Btn>
            <span>{t('studio.remix.selected')} · {scenes.length} · {seconds(total)}</span>
          </div>
          <div className="wb-remix-toolbar">
            <span>{t('studio.remix.limit')}</span>
            <Segmented size="sm" ariaLabel={t('studio.remix.limit')} value={String(limit)}
              options={['0', '15', '30', '60'].map(value => ({
                value, label: value === '0' ? t('studio.remix.unlimited') : seconds(Number(value)),
              }))}
              onChange={v => { invalidate(); setLimit(Number(v) as RemixLimit) }} />
          </div>
          {limit !== 0 && <p>{t('studio.remix.encoding_hint')}</p>}
          <div className="wb-remix-order">
            {t('studio.remix.result')}
            {rows.filter(r => selected.has(r.scene)).map(row => (
              <button type="button" key={row.number} aria-label={t('studio.remix.audition') + ' ' + row.number}
                title={row.scene.evidence} aria-current={row.scene === playing}
                onClick={() => play([row.scene])}>{row.number}</button>
            ))}
          </div>
          {invalid ? <p role="alert">{invalid}</p> : skipped > 0 && <p role="status">{t('studio.remix.skipped', { count: skipped })}</p>}
          {siblings.length > 0 && (
            <select className="wb-remix-field" value="" aria-label={t('studio.remix.add_draft')}
              onChange={event => append(event.currentTarget.value)}>
              <option value="" disabled>{t('studio.remix.add_draft')}</option>
              {siblings.map(d => <option key={d.id} value={d.id}>{d.title}</option>)}
            </select>
          )}
          <details className="wb-remix-ai" onToggle={e => { if (!e.currentTarget.open) invalidate() }}>
            <summary>{t('studio.remix.ai')}</summary>
            <input className="wb-remix-field" type="text" maxLength={300} value={topic}
              aria-label={t('studio.remix.topic')} placeholder={t('studio.remix.topic')}
              onChange={e => { invalidate(); setTopic(e.target.value) }} />
            <p>{t('studio.remix.ai_notice')}</p>
            {enabled > 120 && <p role="alert">{t('studio.remix.ai_max')}</p>}
            {proposal && proposed && (
              <div role="status">
                <strong>{t('studio.remix.proposal')} · {proposed.map(r => r.number).join(' → ')} · {seconds(proposed.reduce((sum, r) => sum + r.scene.end - r.scene.start, 0))}</strong>
                {proposal.reason && <p>{proposal.reason}</p>}
              </div>
            )}
            <div className="wb-remix-actions">
              {proposal && proposed ? <>
                <Btn size="sm" onClick={() => playing ? stop() : play(proposed.map(r => r.scene))}>
                  {playing ? t('studio.remix.stop') : t('studio.remix.play')}
                </Btn>
                <Btn size="sm" onClick={() => { invalidate(); setRows(proposal.rows); list.current?.scrollTo(0, 0) }}>
                  {t('studio.remix.apply')}
                </Btn>
              </> : (
                <Btn size="sm" loading={pending}
                  disabled={pending || !!over || !enabled || enabled > 120 || !picked.length || rows.filter(r => r.locked).length > 30}
                  onClick={() => void suggest()}>{t('studio.remix.suggest')}</Btn>
              )}
              {(pending || proposal) && <Btn size="sm" onClick={invalidate}>{t('取消')}</Btn>}
            </div>
          </details>
          {error && <p role="alert">{error}</p>}
        </section>
        <ol className="wb-remix-list" ref={list}>
          {rows.map(({ number, scene, locked, included, fromDraft }, i) => (
            <li key={number} aria-current={playing === scene}
              className={proposalIndex.has(number) ? 'is-proposed' : selected.has(scene) ? '' : 'is-skipped'}>
              <input type="checkbox" aria-label={t('studio.remix.include') + ' ' + number}
                checked={included} disabled={locked} onChange={() => edit(i, 'include')} />
              <div>
                <button className="wb-remix-quote" type="button" title={t('studio.remix.audition')}
                  onClick={() => play([scene])}>
                  <span><Icon.Play size={12} /> {number} · {fmtDuration(scene.start)} · {seconds(scene.end - scene.start)}
                    {proposalIndex.has(number) && <b>{t('studio.remix.ai')} · {proposalIndex.get(number)}</b>}
                  </span>
                  {fromDraft && <small>{fromDraft}</small>}
                  {scene.evidence}
                </button>
                <div className="wb-remix-actions">
                  <button type="button" onClick={() => edit(i, 'open')}>{t('studio.remix.open')}</button>
                  <button type="button" aria-pressed={locked} onClick={() => edit(i, 'lock')}>{t('studio.remix.lock')}</button>
                  <button type="button" aria-label={t('studio.remix.earlier') + ' ' + number} title={t('studio.remix.earlier')}
                    disabled={!i} onClick={() => edit(i, 'earlier')}><Icon.Up size={14} /></button>
                  <button type="button" aria-label={t('studio.remix.later') + ' ' + number} title={t('studio.remix.later')}
                    disabled={i === rows.length - 1} onClick={() => edit(i, 'later')}><Icon.Down size={14} /></button>
                </div>
              </div>
            </li>
          ))}
        </ol>
      </fieldset>
    </Dialog>
  )
}
