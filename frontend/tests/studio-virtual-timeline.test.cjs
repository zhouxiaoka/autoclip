const { test } = require('node:test')
const assert = require('node:assert/strict')
const path = require('node:path')
const { loadTs } = require('./load-ts.cjs')

const vt = loadTs(path.join(__dirname, '../src/features/studio/editor/virtualTimeline.ts'))

const scenes = [
  {
    id: 's1',
    label: 'Intro',
    start: 10,
    end: 20,
    evidence: '',
    crop_x: 0.4,
    crop_track: [
      { start: 0, crop_x: 0.35, mode: 'crop', ease: 0 },
      { start: 6, crop_x: 0.65, mode: 'crop', ease: 0.2 },
    ],
  },
  { id: 's2', label: 'Core', start: 40, end: 52, evidence: '', crop_x: 0.5 },
]

test('buildTimeline & clipToSource / sourceToClip round-trip seamlessly across scenes', () => {
  const tl = vt.buildTimeline(scenes)
  assert.equal(tl.totalDuration, 22)
  assert.equal(tl.segments.length, 2)
  assert.equal(tl.segments[0].clipStart, 0)
  assert.equal(tl.segments[0].clipEnd, 10)
  assert.equal(tl.segments[1].clipStart, 10)
  assert.equal(tl.segments[1].clipEnd, 22)

  const loc1 = vt.clipToSource(tl, 4.5)
  assert.equal(loc1.sceneIndex, 0)
  assert.equal(loc1.sourceTime, 14.5)
  assert.equal(vt.sourceToClip(tl, 0, 14.5), 4.5)

  const loc2 = vt.clipToSource(tl, 12.5)
  assert.equal(loc2.sceneIndex, 1)
  assert.equal(loc2.sourceTime, 42.5)
  assert.equal(vt.sourceToClip(tl, 1, 42.5), 12.5)
})

test('trimSceneEdge enforces bounds and rebases crop_track keyframes', () => {
  const trimmedStart = vt.trimSceneEdge(scenes, 0, 'start', 14, 100)
  assert.equal(trimmedStart[0].start, 14)
  assert.equal(trimmedStart[0].end, 20)
  assert.equal(trimmedStart[0].crop_track[0].start, 0)
  assert.equal(trimmedStart[0].crop_track[0].crop_x, 0.35)
  assert.equal(trimmedStart[0].crop_track[1].start, 2)
  assert.equal(trimmedStart[0].crop_track[1].crop_x, 0.65)

  // Trimming past end clamps to end - 0.1
  const clamped = vt.trimSceneEdge(scenes, 0, 'start', 25, 100)
  assert.equal(clamped[0].start, 19.9)

  // Trimming end past sourceDuration clamps to sourceDuration
  const clampedEnd = vt.trimSceneEdge(scenes, 1, 'end', 999, 60)
  assert.equal(clampedEnd[1].end, 60)
})

test('splitSceneAt splits scene at playhead and rebases both halves crop_track', () => {
  const res = vt.splitSceneAt(scenes, 5.0, 's1_right')
  assert.equal(res.didSplit, true)
  assert.equal(res.selectedIndex, 1)
  assert.equal(res.scenes.length, 3)
  assert.equal(res.scenes[0].start, 10)
  assert.equal(res.scenes[0].end, 15)
  assert.equal(res.scenes[1].id, 's1_right')
  assert.equal(res.scenes[1].start, 15)
  assert.equal(res.scenes[1].end, 20)
  // Second keyframe was at +6s (source 16s), so in right half (starting at 15s) it must sit at +1s.
  assert.equal(res.scenes[1].crop_track.length, 2)
  assert.equal(res.scenes[1].crop_track[0].crop_x, 0.35)
  assert.equal(res.scenes[1].crop_track[1].start, 1)
  assert.equal(res.scenes[1].crop_track[1].crop_x, 0.65)

  // Splitting too close to an edge is rejected cleanly
  const edgeRes = vt.splitSceneAt(scenes, 0.05, 's_nope')
  assert.equal(edgeRes.didSplit, false)
})

test('mapCuesToClipMarkers maps overlapping source cues into clip coordinates', () => {
  const tl = vt.buildTimeline(scenes)
  const markers = vt.mapCuesToClipMarkers(tl, [
    { start: 12, end: 15, text: 'First' },
    { start: 25, end: 30, text: 'Outside' },
    { start: 42, end: 46, text: 'Second' },
  ])
  assert.equal(markers.length, 2)
  assert.equal(markers[0].clipStart, 2)
  assert.equal(markers[0].clipEnd, 5)
  assert.equal(markers[1].clipStart, 12)
  assert.equal(markers[1].clipEnd, 16)
})

test('patchPackagingCueText updates cue inline without mutating original or accepting blank text', () => {
  const draft = {
    id: 'd1', title: 't', hook: '', scenes, language: 'zh', aspect: 'portrait', layout: 'crop',
    subtitles: true, original_audio: true, revision: 1, updated_at: '', origin: 'ai',
    packaging: { version: 1, template: 'interview_zh', audience_language: 'zh', source_language: 'zh', title_lines: ['A'], title_accent_line: 0, cues: [{ start: 10, end: 12, text: '错别字', original: '错别字' }], speakers: [], tags: [], tags_enabled: false, highlights: [], burned_captions: false, fallback: false },
  }
  const patched = vt.patchPackagingCueText(draft, 0, '正确字幕')
  assert.equal(patched.cues[0].text, '正确字幕')
  assert.equal(draft.packaging.cues[0].text, '错别字')
  assert.equal(vt.patchPackagingCueText(draft, 0, '   '), null)
})

test('cuesInScenes filters full-source SRT cues strictly to active scenes', () => {
  const allCues = [
    { start: 0, end: 2.5, text: 'Before scene' },
    { start: 10, end: 13, text: 'Inside scene 1' },
    { start: 25, end: 29, text: 'Between scenes' },
    { start: 41, end: 44, text: 'Inside scene 2' },
    { start: 55, end: 58, text: 'After scene 2' },
  ]
  const visible = vt.cuesInScenes(allCues, scenes)
  assert.deepEqual(visible.map(c => c.text), ['Inside scene 1', 'Inside scene 2'])
})

test('upsertEditableCueText scaffolds valid packaging for standalone drafts without pre-existing packaging', () => {
  const standalone = {
    id: 'd2', title: 'Sam Altman', hook: '', scenes, language: 'source', aspect: 'original', layout: 'fit',
    subtitles: true, original_audio: true, revision: 1, updated_at: '', origin: 'clip',
    packaging: null,
  }
  const visible = [
    { start: 10, end: 13, text: 'First line' },
    { start: 13, end: 16, text: 'Second line' },
  ]
  const pkg = vt.upsertEditableCueText(standalone, visible, visible[0], 'Edited first line')
  assert.equal(pkg.version, 1)
  assert.equal(pkg.template, 'podcast_en')
  assert.equal(pkg.cues.length, 2)
  assert.equal(pkg.cues[0].text, 'Edited first line')
  assert.equal(pkg.cues[1].text, 'Second line')
  assert.equal(vt.upsertEditableCueText(standalone, visible, visible[0], '   '), null)
})

test('upsertEditableCueText preserves source Persian captions without translating to English and flags explicit fa target', () => {
  const persianCues = [
    { start: 10, end: 13, text: 'این یک ویدیوی فارسی درباره آینده هوش مصنوعی است' },
    { start: 13, end: 16, text: 'بسیار عالی و کاربردی برای سازندگان محتوا' },
  ]
  const sourceDraft = {
    id: 'd-fa-src', title: 'Persian', hook: '', scenes, language: 'source', aspect: 'original', layout: 'fit',
    subtitles: true, original_audio: true, revision: 1, updated_at: '', origin: 'clip',
    packaging: null,
  }
  const sourcePkg = vt.upsertEditableCueText(sourceDraft, persianCues, persianCues[0], 'ویرایش اول')
  assert.equal(sourcePkg.audience_language, 'fa')
  assert.equal(sourcePkg.source_language, 'fa')

  const enCues = [
    { start: 10, end: 13, text: 'Welcome everyone to our engineering podcast today' },
    { start: 13, end: 16, text: 'We are discussing open source video pipelines' },
  ]
  const targetFaDraft = { ...sourceDraft, id: 'd-fa-tgt', language: 'fa' }
  const targetFaPkg = vt.upsertEditableCueText(targetFaDraft, enCues, enCues[0], 'خوش آمدید به پادکست ما')
  assert.equal(targetFaPkg.audience_language, 'fa')
  assert.equal(targetFaPkg.source_language, 'en')

  const full = vt.replaceTranscriptText(sourceDraft, persianCues, 'ویرایش اول\n\nویرایش دوم')
  assert.equal(full.status, 'updated')
  assert.equal(full.packaging.source_language, 'fa')
  assert.equal(full.packaging.audience_language, 'fa')
  assert.equal(full.packaging.cues[0].original, persianCues[0].text)
})

test('formatTranscriptText separates non-empty cues with one blank line', () => {
  assert.equal(
    vt.formatTranscriptText([
      { text: '  第一句台词  ' },
      { text: '   ' },
      { text: '' },
      { text: null },
      { text: '第二句台词\n' },
    ]),
    '第一句台词\n\n第二句台词',
  )
  assert.equal(vt.formatTranscriptText([]), '')
})

test('full subtitles follow reordered scenes and keep split-cue timestamps', () => {
  const cues = [
    { start: 2, end: 4, text: 'Second in playback' },
    { start: 22, end: 25, text: 'First in playback' },
    { start: 15, end: 17, text: 'Trimmed out' },
  ]
  const order = vt.cuesInPlaybackOrder(cues, [
    { start: 21, end: 23 },
    { start: 23, end: 26 },
    { start: 1, end: 5 },
  ])
  assert.deepEqual(Array.from(order, c => [c.start, c.end]), [[22, 25], [2, 4]])
  assert.equal(vt.formatTranscriptText(order), 'First in playback\n\nSecond in playback')
  const result = vt.upsertEditableCueText({ packaging: { cues } }, order, cues[1], 'Corrected')
  assert.equal(result.cues[1].text, 'Corrected')
  assert.equal(result.cues[1].start, 22)
  assert.equal(result.cues[1].end, 25)
})

test('transcript copy keeps an existing wrapped subtitle on one line', () => {
  assert.equal(vt.formatTranscriptText([{ text: 'One\ntwo' }, { text: 'Three' }]), 'One two\n\nThree')
})


test('pasting a complete transcript updates the corresponding time spans in playback order', () => {
  const cues = [
    { start: 2, end: 4, text: 'Second cue', original: 'Second cue original' },
    { start: 15, end: 17, text: 'Outside the cut' },
    { start: 22, end: 25, text: 'First\ncue', original: 'First cue original' },
  ]
  const order = vt.cuesInPlaybackOrder(cues, [{ start: 21, end: 26 }, { start: 1, end: 5 }])
  const draft = { packaging: { cues, captions_enabled: false } }
  assert.equal(vt.replaceTranscriptText(draft, order, vt.formatTranscriptText(order)).status, 'unchanged')
  assert.equal(vt.replaceTranscriptText(draft, order, 'First cue\r\n\r\nSecond cue\r\n').status, 'unchanged')
  const result = vt.replaceTranscriptText(draft, order, 'Edited first\r\n\r\nEdited second\r\n')
  assert.equal(result.status, 'updated')
  assert.equal(result.packaging.captions_enabled, false)
  assert.deepEqual(JSON.parse(JSON.stringify(result.packaging.cues)), [
    { start: 2, end: 4, text: 'Edited second', original: 'Second cue original' },
    cues[1],
    { start: 22, end: 25, text: 'Edited first', original: 'First cue original' },
  ])
  assert.equal(draft.packaging.cues[0].text, 'Second cue')
})

test('a pasted transcript with unmatched lines never produces a partial or shifted save', () => {
  const cues = [{ start: 1, end: 2, text: 'First' }, { start: 2, end: 3, text: 'Second' }]
  const draft = { packaging: { cues } }
  const invalid = vt.replaceTranscriptText(draft, cues, 'Only one line')
  assert.deepEqual(JSON.parse(JSON.stringify(invalid)), { status: 'line_count', expected: 2, actual: 1 })
  assert.equal(vt.replaceTranscriptText(draft, cues, 'First\nSecond\nThird').status, 'line_count')
  assert.equal(vt.replaceTranscriptText(draft, cues, ''.padEnd(601, '字') + '\nSecond').status, 'line_length')
  assert.equal(vt.replaceTranscriptText(draft, cues, '😀'.repeat(600) + '\nSecond').status, 'updated')
})

test('full replacement also saves text for drafts with source captions only', () => {
  const cue = { start: 1.3, end: 2.4, text: 'Source subtitle' }
  const draft = { title: 'Clip', language: 'source', subtitles: true, packaging: null }
  const result = vt.replaceTranscriptText(draft, [cue], 'Edited subtitle')
  assert.equal(result.status, 'updated')
  assert.deepEqual(JSON.parse(JSON.stringify(result.packaging.cues)), [
    { start: 1.3, end: 2.4, text: 'Edited subtitle', original: 'Source subtitle' },
  ])
})


test('shows caption endings according to the switch without mutating the stored text', () => {
  const cues = [
    { start: 1, end: 2, text: '你好，世界？！ ' },
    { start: 2, end: 3, text: '她说：“先停，等一下。”' },
    { start: 3, end: 4, text: '第一行，\n第二行。' },
    { start: 4, end: 5, text: '提高10%' },
    { start: 5, end: 6, text: '……' },
  ]
  assert.deepEqual(cues.map(cue => vt.withoutEndingPunctuation(cue.text)), [
    '你好，世界 ', '她说：“先停，等一下”', '第一行，\n第二行', '提高10%', '……',
  ])
  assert.equal(vt.formatTranscriptText(cues.slice(0, 2), true), '你好，世界\n\n她说：“先停，等一下”')
  assert.equal(vt.formatTranscriptText(cues.slice(0, 2), false), '你好，世界？！\n\n她说：“先停，等一下。”')
})

test('editing the stripped transcript retains hidden punctuation and timings', () => {
  const cues = [{ start: 1, end: 2, text: 'First.' }, { start: 2, end: 3, text: '“Second。”' }]
  const draft = { packaging: { cues }, strip_caption_punctuation: true }
  assert.equal(vt.replaceTranscriptText(draft, cues, vt.formatTranscriptText(cues, true)).status, 'unchanged')
  const result = vt.replaceTranscriptText(draft, cues, 'Updated first\n\n“Second updated”')
  assert.equal(result.status, 'updated')
  assert.deepEqual(JSON.parse(JSON.stringify(result.packaging.cues)), [
    { start: 1, end: 2, text: 'Updated first.' },
    { start: 2, end: 3, text: '“Second updated。”' },
  ])
  assert.equal(vt.upsertEditableCueText(draft, cues, cues[0], 'A fix').cues[0].text, 'A fix.')
  assert.equal(vt.upsertEditableCueText(draft, cues, cues[0], '   '), null)
})

test('subtitle playback starts inside the first matching scene in playback order', () => {
  const timeline = vt.buildTimeline([
    { id: 'trimmed', start: 20, end: 26 },
    { id: 'earlier', start: 5, end: 21 },
  ])
  const cue = { start: 18, end: 24, text: 'Spanning a cut' }
  const jump = vt.subtitlePlaybackLocation(timeline, cue)
  assert.equal(jump.sceneIndex, 0)
  assert.equal(jump.sourceTime, 20)
  assert.equal(vt.subtitlePlaybackLocation(timeline, { start: 30, end: 31, text: 'Outside' }), null)
})

test('transcript time buttons follow non-empty lines and pause mapping while the line count differs', () => {
  const cues = [{ start: 10, end: 12, text: 'First' }, { start: 15, end: 16, text: 'Second' }]
  const mapped = vt.transcriptRows('Edited first\r\n\r\nEdited second\r\n', cues)
  assert.deepEqual(Array.from(mapped, row => row.cue?.start ?? null), [10, null, 15, null])
  assert.ok(vt.transcriptRows('Only one line', cues).every(row => !row.cue))
})


test('export subtitle timestamps follow the saved cut order rather than the current draft', () => {
  const exported = [[20, 25, 0], [8, 11, 5], [120, 125, 8]]
  const cue = { start: 7, end: 9, text: 'Started before second cut' }
  const target = vt.exportedSubtitlePosition(exported, cue)
  assert.deepEqual({ ...target }, { sourceTime: 8, clipTime: 5 })
  assert.equal(vt.exportedSubtitlePosition(exported, { start: 26, end: 27, text: 'Removed' }), null)
  assert.equal(vt.exportedSourceTime(exported, 6.25), 9.25)
  assert.equal(vt.exportedSourceTime(exported, 8), 120)
  assert.equal(vt.exportedSourceTime(exported, 13.5), null)
})

test('source-only edits preserve untouched subtitles in a recording with over 600 cues', () => {
  const source = Array.from({ length: 700 }, (_, i) => ({ start: i * 2, end: i * 2 + 1, text: 'Cue ' + i }))
  const draft = { title: 'Clip', language: 'source', subtitles: true, scenes: [{ start: 1300, end: 1301 }] }
  const updated = vt.replaceTranscriptText(draft, [source[650]], 'Edited first cue', 18)
  assert.equal(updated.status, 'updated')
  assert.equal(updated.packaging.source_cue_line_limit, 18)
  assert.equal(updated.packaging.cues.length, 1)
  const extended = { ...draft, packaging: updated.packaging, scenes: [{ start: 1300, end: 1305 }] }
  const visible = vt.cuesInScenes(vt.editableCaptionCues(extended, source), extended.scenes)
  assert.equal(visible.map(cue => cue.text).join('|'), 'Edited first cue|Cue 651|Cue 652')
  const packaging = vt.upsertEditableCueText(extended, visible, visible[1], 'Edited second cue', 18)
  assert.equal(packaging.cues.map(cue => cue.text).join('|'), 'Edited first cue|Edited second cue')
  assert.equal(vt.editableCaptionCues({ ...extended, packaging }, source).at(-1).text, 'Cue 699')
})

test('simultaneous source captions can be edited independently in segmented or full mode', () => {
  const rows = [
    { start: 3, end: 4, text: 'First speaker', source_page_id: 'first' },
    { start: 3, end: 4, text: 'Second speaker', source_page_id: 'second' },
  ]
  const draft = { title: 'Clip', language: 'source', subtitles: true }
  const full = vt.replaceTranscriptText(draft, rows, 'First speaker\nSecond edited', 18)
  assert.equal(full.status, 'updated')
  const refreshed = { ...draft, packaging: full.packaging }
  const visible = vt.editableCaptionCues(refreshed, rows)
  assert.deepEqual(Array.from(visible, cue => cue.text), ['First speaker', 'Second edited'])
  const packaging = vt.upsertEditableCueText(refreshed, visible, visible[0], 'First edited', 18)
  assert.deepEqual(Array.from(vt.editableCaptionCues({ ...draft, packaging }, rows), cue => cue.text), ['First edited', 'Second edited'])

  const legacy = { ...draft, packaging: { ...full.packaging, cues: [
    { start: 3, end: 4, text: 'Old edit', original: 'Second speaker' },
  ] } }
  assert.deepEqual(Array.from(vt.editableCaptionCues(legacy, rows), cue => cue.text), ['First speaker', 'Old edit'])
})

test('segmented edits target the selected cue in older packaged drafts with equal timestamps', () => {
  const cues = [
    { start: 3, end: 4, text: 'Old first', original: 'One' },
    { start: 3, end: 4, text: 'Old second', original: 'Two' },
  ]
  const pack = vt.upsertEditableCueText({ packaging: { cues } }, cues, cues[1], 'Second edited')
  assert.deepEqual(Array.from(pack.cues, cue => cue.text), ['Old first', 'Second edited'])
})

test('editing an equal-interval source cue never deletes another cue legacy edit (PR #945 Major #20)', () => {
  const sourceCues = [
    { start: 3, end: 4, text: 'Same', source_page_id: 'p1' },
    { start: 3, end: 4, text: 'Second', source_page_id: 'p2' },
  ]
  // Legacy record without source_page_id belongs to p2 (original: 'Second'), whose displayed text now matches p1 ('Same').
  const draft = {
    scenes: [{ id: 's1', start: 0, end: 10 }],
    packaging: {
      source_cue_line_limit: 12,
      cues: [{ start: 3, end: 4, text: 'Same', original: 'Second' }],
    },
  }
  const editable = vt.editableCaptionCues(draft, sourceCues)
  const firstCue = editable.find(c => c.source_page_id === 'p1')
  const updated = vt.upsertEditableCueText(draft, editable, firstCue, 'First edited', 12, sourceCues)
  assert.ok(updated)
  const after = vt.editableCaptionCues({ packaging: updated }, sourceCues)
  assert.deepEqual(
    Array.from(after, c => [c.source_page_id, c.text]),
    [['p1', 'First edited'], ['p2', 'Same']],
  )
})

test('fallback transcript seeding preserves source cues outside current scenes for later scene extension (PR #945 Major #8)', () => {
  const allSourceCues = [
    { start: 0, end: 3, text: 'Before scene' },
    { start: 5, end: 8, text: 'Inside scene' },
    { start: 12, end: 15, text: 'After scene' },
  ]
  const draft = { scenes: [{ id: 's1', start: 4, end: 10 }] }
  const visible = vt.cuesInScenes(allSourceCues, draft.scenes)
  const full = vt.replaceTranscriptText(draft, visible, 'Inside edited', undefined, allSourceCues)
  assert.equal(full.status, 'updated')
  assert.deepEqual(
    Array.from(full.packaging.cues, c => [c.start, c.end, c.text]),
    [
      [0, 3, 'Before scene'],
      [5, 8, 'Inside edited'],
      [12, 15, 'After scene'],
    ],
  )
  const segmented = vt.upsertEditableCueText(draft, visible, visible[0], 'Inside segmented', undefined, allSourceCues)
  assert.ok(segmented)
  assert.deepEqual(
    Array.from(segmented.cues, c => [c.start, c.end, c.text]),
    [
      [0, 3, 'Before scene'],
      [5, 8, 'Inside segmented'],
      [12, 15, 'After scene'],
    ],
  )
})

test('trimming inside a shot preserves its protected face band', () => {
  const track = [{ start: 0, crop_x: 0.3, mode: 'crop', face_band: [0.24, 0.48] }]
  assert.deepEqual(vt.rebaseCropTrack(track, 10, 12, 16)[0].face_band, [0.24, 0.48])
})

test('trim retains protected source graphics for the new opening shot', () => {
  const track = [{ start: 0, crop_x: 0.3, mode: 'crop', clear_y: [0.14, 0.83] }]
  assert.deepEqual(vt.rebaseCropTrack(track, 10, 12, 16)[0].clear_y, [0.14, 0.83])
})
