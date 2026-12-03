const { test } = require('node:test')
const assert = require('node:assert/strict')
const path = require('node:path')
const { loadTs } = require('./load-ts.cjs')

const editor = path.resolve(__dirname, '../src/features/studio/editor')
const { buildTimeline } = loadTs(path.join(editor, 'virtualTimeline.ts'))
const { buildClipTranscript, patchTranscriptLines, transcriptCursorOffset } = loadTs(path.join(editor, 'transcriptLines.ts'))

const timeline = buildTimeline([
  { id: 'opening', start: 30, end: 34 },
  { id: 'main-before-split', start: 10, end: 12 },
  { id: 'main-after-split', start: 12, end: 15 },
  { id: 'replay', start: 30, end: 34 },
])
const packaging = {
  cues: [
    { start: 10, end: 14, text: 'One\nline', original: 'Source line', speaker: 'Speaker' },
    { start: 32, end: 33, text: 'Repeated', original: 'Spoken text' },
    { start: 22, end: 23, text: 'Cut out' },
    { start: 14.98, end: 15.02, text: 'Short' },
  ],
}

test('full transcript follows the cut, keeps repeats and joins a cue across a continuous split', () => {
  const rows = buildClipTranscript(timeline, packaging.cues)
  assert.deepEqual(Array.from(rows, row => [row.cueIndex, row.text]), [
    [1, 'Repeated'], [0, 'One line'], [3, 'Short'], [1, 'Repeated'],
  ])
  assert.deepEqual(Array.from(rows, row => row.clipStart), [2, 4, 8.98, 11])
  assert.equal(rows[1].clipEnd, 8)
  assert.equal(rows[2].clipEnd, 9)
})

test('pasting in playback order changes only source cue text and synchronizes repeated occurrences', () => {
  const rows = buildClipTranscript(timeline, packaging.cues)
  const result = patchTranscriptLines(packaging, rows, ['New repeated', 'Edited first', 'Short', 'Repeated'])
  assert.equal(result.status, 'ok')
  assert.deepEqual(Array.from(result.packaging.cues, cue => cue.text), ['Edited first', 'New repeated', 'Cut out', 'Short'])
  assert.deepEqual({ ...result.packaging.cues[0] }, { ...packaging.cues[0], text: 'Edited first' })
  assert.deepEqual({ ...result.packaging.cues[1] }, { ...packaging.cues[1], text: 'New repeated' })
  assert.equal(result.packaging.cues[2], packaging.cues[2])
  assert.deepEqual(Array.from(buildClipTranscript(timeline, result.packaging.cues), row => row.text), [
    'New repeated', 'Edited first', 'Short', 'New repeated',
  ])
})

test('invalid multi-line paste leaves the entire transcript unchanged', () => {
  const rows = buildClipTranscript(timeline, packaging.cues)
  for (const [lines, expected] of [
    [['Too', 'few'], 'count'],
    [['Changed', '', 'Short', 'Repeated'], 'invalid'],
    [['Repeated', 'x'.repeat(601), 'Short', 'Repeated'], 'invalid'],
    [['First edit', 'One line', 'Short', 'Different edit'], 'conflict'],
  ]) {
    assert.equal(patchTranscriptLines(packaging, rows, lines).status, expected)
  }
  const unchanged = patchTranscriptLines(packaging, rows, Array.from(rows, row => row.text))
  assert.equal(unchanged.packaging, packaging)
  assert.equal(packaging.cues[0].text, 'One\nline')
})

test('cursor follows its subtitle line when an earlier occurrence of the same cue changes length', () => {
  assert.equal(transcriptCursorOffset('Original\nUpdated', ['Updated', 'Updated'], 11), 10)
  assert.equal(transcriptCursorOffset('Updated\nUpdated\n', ['Updated', 'Updated'], 16), 15)
})

test('full view uses one selectable textarea and applies a paste as a single draft update', () => {
  let mode = 'full'
  const Btn = () => null
  const { default: SubtitleTranscript } = loadTs(path.join(editor, 'SubtitleTranscript.tsx'), {
    react: {
      useState: initial => [initial === 'segments' ? mode : initial, () => {}],
      useMemo: compute => compute(),
      useRef: current => ({ current }),
      useId: () => 'transcript-test',
    },
    antd: { message: {} },
    '../../../i18n': { t: key => key },
    '../../../ui': { Btn, Row: () => null, Segmented: () => null, fmtDuration: String },
    '../outputShare': { copyText: async () => true },
    __globals: { requestAnimationFrame: () => 0 },
  })
  const patches = []
  const props = { draft: { packaging }, cues: packaging.cues, timeline, currentTime: 0, patch: changes => patches.push(changes) }
  function elements(node) {
    if (Array.isArray(node)) return node.flatMap(elements)
    if (!node || typeof node !== 'object') return []
    return [node, ...elements(node.props?.children)]
  }
  const fullElements = elements(SubtitleTranscript(props))
  const fields = fullElements.filter(node => node.type === 'textarea').map(node => node.props)
  const isCopyButton = node => node.type === Btn && node.props.children === 'studio.workbench.transcript_copy'
  assert.equal(fields.length, 1)
  assert.ok(fullElements.findIndex(isCopyButton) > fullElements.findIndex(node => node.type === 'textarea'))
  assert.equal(fields[0].value, 'Repeated\nOne line\nShort\nRepeated')
  const onPaste = value => fields[0].onPaste({
    clipboardData: { getData: () => value },
    preventDefault: () => {},
    currentTarget: { value: fields[0].value, selectionStart: 0, selectionEnd: fields[0].value.length },
  })
  onPaste('Wrong\nCount')
  assert.equal(patches.length, 0)
  onPaste('New repeated\nEdited first\nShort\nNew repeated\n')
  assert.equal(patches.length, 1)
  assert.deepEqual({ ...patches[0].packaging.cues[0] }, { ...packaging.cues[0], text: 'Edited first' })
  const readOnly = elements(SubtitleTranscript({ ...props, draft: {} })).filter(node => node.type === 'textarea').map(node => node.props)
  assert.equal(readOnly.length, 1)
  assert.equal(readOnly[0].readOnly, true)
  assert.equal(readOnly[0].value, fields[0].value)
  mode = 'segments'
  assert.equal(elements(SubtitleTranscript(props)).some(isCopyButton), false)
})
