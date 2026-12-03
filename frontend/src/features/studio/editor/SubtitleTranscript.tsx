import { useId, useMemo, useRef, useState } from 'react'
import { message } from 'antd'
import { t } from '../../../i18n'
import { Btn, Row, Segmented, fmtDuration } from '../../../ui'
import { copyText } from '../outputShare'
import type { Draft, SubtitleCue } from '../types'
import { buildClipTranscript, patchTranscriptLines, singleLineCaption, transcriptCursorOffset } from './transcriptLines'
import { MAX_CUE_TEXT_LENGTH, patchPackagingCueText, type VirtualTimeline } from './virtualTimeline'

export default function SubtitleTranscript({
  draft,
  cues,
  timeline,
  currentTime,
  patch,
  onSeekSourceTime,
}: {
  draft: Draft
  cues: SubtitleCue[]
  timeline: VirtualTimeline
  currentTime: number
  patch: (changes: Partial<Draft>, coalesceKey?: string) => void
  onSeekSourceTime: (time: number) => void
}) {
  const [mode, setMode] = useState<'segments' | 'full'>('segments')
  const [editError, setEditError] = useState('')
  const [composition, setComposition] = useState<string | null>(null)
  const composing = useRef(false)
  const errorId = useId()
  const packaging = draft.packaging?.cues?.length ? draft.packaging : null
  const displayCues = packaging?.cues ?? cues
  const rows = useMemo(() => buildClipTranscript(timeline, displayCues), [timeline, displayCues])
  const transcriptText = useMemo(() => rows.map(row => row.text).join('\n'), [rows])
  const full = mode === 'full'

  const updateCue = (index: number, text: string) => {
    if (text === displayCues[index].text) return
    const updated = patchPackagingCueText(draft, index, text)
    if (updated) patch({ packaging: updated }, `cue:${index}`)
  }

  const copyFull = async () => {
    if (await copyText(transcriptText)) message.success(t('studio.workbench.transcript_copied'))
    else message.error(t('复制失败，请稍后重试'))
  }

  const updateTranscript = (
    input: HTMLTextAreaElement,
    edit: Pick<HTMLTextAreaElement, 'value' | 'selectionStart' | 'selectionEnd'> = input,
    pasted = false,
  ) => {
    if (!packaging) return
    const text = edit.value
    const lines = text.split('\n')
    if (pasted && lines.length === rows.length + 1 && lines[lines.length - 1] === '') lines.pop()
    const result = patchTranscriptLines(packaging, rows, lines)
    if (result.status !== 'ok') {
      setEditError(t(`studio.workbench.transcript_paste_${result.status}`, { count: rows.length, max: MAX_CUE_TEXT_LENGTH }))
      return
    }
    setEditError('')
    if (result.packaging === packaging) return
    const nextLines = rows.map(row => singleLineCaption(result.packaging.cues[row.cueIndex].text))
    const nextText = nextLines.join('\n')
    if (pasted || text !== nextText) {
      // Pasting or updating a repeated cue can change text before the current caret.
      const start = transcriptCursorOffset(text, nextLines, edit.selectionStart)
      const end = transcriptCursorOffset(text, nextLines, edit.selectionEnd)
      requestAnimationFrame(() => {
        if (document.activeElement === input && input.value === nextText) input.setSelectionRange(start, end)
      })
    }
    const key = !pasted && result.cueIndex !== undefined ? `cue:${result.cueIndex}` : undefined
    patch({ packaging: result.packaging }, key)
  }

  return (
    <Row stack label={t('studio.workbench.transcript_title')}
      hint={full
        ? packaging && t('studio.workbench.transcript_full_hint')
        : t(packaging ? 'studio.workbench.transcript_edit_hint' : 'studio.workbench.transcript_jump_hint')}>
      <div className="studio-wb-transcript-toolbar">
        <Segmented size="sm" ariaLabel={t('studio.workbench.transcript_title')} value={mode}
          onChange={next => { setMode(next); setEditError('') }}
          options={[
            { value: 'segments', label: t('studio.workbench.transcript_segments') },
            { value: 'full', label: t('studio.workbench.transcript_full') },
          ]} />
      </div>
      {(full ? rows.length : displayCues.length) === 0 ? (
        <p className="studio-muted">{t('studio.workbench.transcript_empty')}</p>
      ) : full ? (
        <>
          <textarea className="studio-wb-transcript-input" rows={Math.min(14, Math.max(5, rows.length))}
            aria-label={t('studio.workbench.transcript_title')} value={composition ?? transcriptText}
            aria-invalid={!!editError} aria-describedby={editError ? errorId : undefined}
            readOnly={!packaging}
            onCompositionStart={() => { composing.current = true }}
            onCompositionEnd={event => {
              composing.current = false
              setComposition(null)
              updateTranscript(event.currentTarget)
            }}
            onChange={event => {
              if (composing.current) setComposition(event.target.value)
              else updateTranscript(event.currentTarget)
            }}
            onPaste={event => {
              if (!packaging) return
              const inserted = event.clipboardData.getData('text/plain').replace(/\r\n?/g, '\n')
              if (!inserted) return
              event.preventDefault()
              const input = event.currentTarget
              const value = input.value.slice(0, input.selectionStart) + inserted + input.value.slice(input.selectionEnd)
              const cursor = input.selectionStart + inserted.length
              updateTranscript(input, { value, selectionStart: cursor, selectionEnd: cursor }, true)
            }} />
          {editError && <p id={errorId} className="studio-wb-transcript-error" role="alert">{editError}</p>}
        </>
      ) : (
        <div className="studio-wb-cue-list">
          {displayCues.map((cue, index) => (
            <div key={`${cue.start}-${index}`}
              className={`studio-wb-cue-card${cue.start <= currentTime && currentTime < cue.end ? ' is-active' : ''}`}
              onClick={() => onSeekSourceTime(cue.start + 0.05)}>
              <div className="studio-wb-cue-head ac-mono">
                <span>{fmtDuration(cue.start)} – {fmtDuration(cue.end)}</span>
                <span>{t(packaging ? 'studio.workbench.editable' : 'studio.workbench.jump')}</span>
              </div>
              {packaging ? (
                <input className="studio-wb-cue-input"
                  aria-label={`${t('studio.workbench.transcript_line')} ${index + 1}`}
                  value={cue.text}
                  onChange={event => updateCue(index, event.target.value)} />
              ) : <p className="studio-wb-cue-readonly">{cue.text}</p>}
            </div>
          ))}
        </div>
      )}
      {full && (
        <div className="studio-wb-transcript-footer">
          <Btn size="sm" disabled={!rows.length} onClick={() => void copyFull()}>
            {t('studio.workbench.transcript_copy')}
          </Btn>
        </div>
      )}
    </Row>
  )
}
