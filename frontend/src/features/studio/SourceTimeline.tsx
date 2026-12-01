import { useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { t } from '../../i18n'
import type { Clip } from '../../store/useProjectStore'
import { fmtDuration, parseTimecode } from '../../ui'
import { studioApi } from './api'
import type { Draft } from './types'

interface SourceRange {
  key: string
  title: string
  start: number
  end: number
}

function clipSeconds(value: unknown) {
  if (typeof value === 'number') return value
  if (typeof value !== 'string') return NaN
  const clock = value.trim().replace(',', '.')
  if (/^\d+(?:\.\d+)?$/.test(clock)) return Number(clock)
  if (/^\d+:[0-5]?\d(?:\.\d+)?$/.test(clock)) return parseTimecode('00:' + clock)
  if (/^\d+:[0-5]?\d:[0-5]?\d(?:\.\d+)?$/.test(clock)) return parseTimecode(clock)
  return NaN
}

function sourceClock(seconds: number) {
  const ms = Math.round(seconds * 1000)
  const fraction = String(ms % 1000).padStart(3, '0').replace(/0+$/, '')
  return fmtDuration(Math.floor(ms / 1000)) + (fraction ? '.' + fraction : '')
}

function playableRanges(ranges: SourceRange[], duration: number) {
  return ranges.filter(({ start, end }) => Number.isFinite(start) && Number.isFinite(end)
    && start >= 0 && end > start && (!duration || start < duration))
    .map(range => duration && range.end > duration ? { ...range, end: duration } : range)
    .sort((a, b) => a.start - b.start || a.end - b.end)
}

export default function SourceTimeline({ projectId, drafts, clips }: { projectId: string; drafts: Draft[]; clips: Clip[] }) {
  useTranslation()
  const video = useRef<HTMLVideoElement>(null)
  const pendingStart = useRef<number | null>(null)
  const [open, setOpen] = useState(false)
  const [duration, setDuration] = useState(0)
  const [group, setGroup] = useState<'drafts' | 'clips'>('drafts')
  const [selected, setSelected] = useState('')

  const draftRanges = playableRanges(drafts.flatMap(draft => draft.scenes.map((scene, index) => ({
    key: `draft:${draft.id}:${scene.id}:${index}`,
    title: draft.scenes.length > 1
      ? `${draft.title} · ${t('镜头 {{n}}/{{total}}', { n: index + 1, total: draft.scenes.length })}`
      : draft.title,
    start: scene.start, end: scene.end,
  }))), duration)
  const clipRanges = playableRanges(clips.map(clip => ({
    key: `clip:${clip.id}`, title: clip.generated_title || clip.title || t('未命名片段'),
    start: clipSeconds(clip.start_time), end: clipSeconds(clip.end_time),
  })), duration)
  const showDrafts = draftRanges.length > 0 && (group === 'drafts' || !clipRanges.length)
  const ranges = showDrafts ? draftRanges : clipRanges

  function seek(range: SourceRange) {
    const player = video.current
    if (!player) return
    setSelected(range.key)
    player.pause()
    if (player.readyState < 1) {
      pendingStart.current = range.start
      return
    }
    pendingStart.current = null
    player.currentTime = range.start
  }

  return <details className="studio-details studio-source-details" onToggle={event => {
    const expanded = event.currentTarget.open
    setOpen(expanded)
    if (!expanded) video.current?.pause()
  }}>
    <summary>{ranges.length ? t('原片时间线') : t('原素材')}</summary>
    <video ref={video} controls playsInline preload={open ? 'metadata' : 'none'} className="studio-source-video"
      aria-label={t('原素材')} src={studioApi.source(projectId)} onLoadedMetadata={event => {
        const player = event.currentTarget
        const length = Number.isFinite(player.duration) && player.duration > 0 ? player.duration : 0
        setDuration(length)
        if (pendingStart.current !== null) {
          if (!length || pendingStart.current < length) player.currentTime = pendingStart.current
          pendingStart.current = null
        }
      }} />
    {ranges.length > 0 && <div className="studio-timeline">
      <div className="studio-row">
        {draftRanges.length > 0 && clipRanges.length > 0
          ? <select aria-label={t('原片时间线')} value={showDrafts ? 'drafts' : 'clips'} onChange={event => {
              setGroup(event.target.value === 'clips' ? 'clips' : 'drafts')
              setSelected('')
              pendingStart.current = null
            }}>
              <option value="drafts">{t('按原片时间查看草稿镜头')}</option>
              <option value="clips">{t('按原片时间查看切片')}</option>
            </select>
          : <span>{showDrafts ? t('按原片时间查看草稿镜头') : t('按原片时间查看切片')}</span>}
        {duration > 0 && <span className="studio-muted">{t('原素材 {{duration}}', { duration: fmtDuration(duration) })}</span>}
      </div>
      <ol>
        {ranges.map(range => <li key={range.key}><button type="button" aria-pressed={range.key === selected}
          onClick={() => seek(range)}>
          <span>{range.title}</span><bdi className="ac-mono" dir="ltr">{sourceClock(range.start)}–{sourceClock(range.end)}</bdi>
          {duration > 0 && <span className="studio-timeline-track" aria-hidden="true"><i style={{
            left: `${100 * range.start / duration}%`, width: `${100 * (range.end - range.start) / duration}%`,
          }} /></span>}
        </button></li>)}
      </ol>
    </div>}
  </details>
}
