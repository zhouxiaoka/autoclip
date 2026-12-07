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
})

test('formatTranscriptText joins non-empty trimmed cue texts across lines', () => {
  assert.equal(
    vt.formatTranscriptText([
      { text: '  第一句台词  ' },
      { text: '   ' },
      { text: '' },
      { text: null },
      { text: '第二句台词\n' },
    ]),
    '第一句台词\n第二句台词',
  )
  assert.equal(vt.formatTranscriptText([]), '')
})
