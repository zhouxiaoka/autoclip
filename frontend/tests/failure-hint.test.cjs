const { test } = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('path')
const ts = require('typescript')

const root = path.resolve(__dirname, '../..')
const hintSource = fs.readFileSync(path.join(root, 'frontend/src/features/diagnostics/failureHintPolicy.ts'), 'utf8')
const viewSource = fs.readFileSync(path.join(root, 'frontend/src/features/diagnostics/FailureHint.tsx'), 'utf8')
const compiled = ts.transpileModule(hintSource, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2020 } }).outputText
const hintModule = { exports: {} }
const loadHint = new Function('module', 'exports', 'localStorage', compiled)
loadHint(hintModule, hintModule.exports, { getItem: () => null, setItem: () => undefined })
const hint = hintModule.exports

test('a failed project card keeps the thumbnail above the text', () => {
  const css = fs.readFileSync(path.join(root, 'frontend/src/ui/ac.css'), 'utf8')
  const card = fs.readFileSync(path.join(root, 'frontend/src/components/ProjectCard.tsx'), 'utf8')
  assert.match(css, /\.ac-card \{[^}]*flex-direction: column/)
  assert.match(css, /\.ac-card-thumb \{[^}]*aspect-ratio: 16 \/ 9/)
  assert.doesNotMatch(css, /ac-project-card--failed[\s\S]*112px/)
  assert.match(card, /ac-failure-summary/)
  assert.match(card, /failureView\.primary/)
  assert.match(card, /ac-failure-outcome/)
})

test('the startup card and the import prompt are gone', () => {
  const app = fs.readFileSync(path.join(root, 'frontend/src/App.tsx'), 'utf8')
  const importer = fs.readFileSync(path.join(root, 'frontend/src/features/studio/CreativeImport.tsx'), 'utf8')
  assert.equal(fs.existsSync(path.join(root, 'frontend/src/features/diagnostics/DiagnosticsNotice.tsx')), false)
  assert.doesNotMatch(app, /DiagnosticsNotice/)
  assert.doesNotMatch(importer, /FailureHint|一小段视频|自动发送/)
  assert.match(viewSource, /aria-live="polite"/)
  assert.match(viewSource, /FAILURE_HINT_MS/)
  assert.match(viewSource, /FAILURE_HINT_MAX_MS/)
  assert.match(viewSource, /navigate\('\/settings\?section=diagnostics'\)/)
  assert.doesNotMatch(viewSource, /aria-modal|ac-dialog-backdrop|autoFocus/)
  assert.doesNotMatch(viewSource, /已发送|成功发送/)
  assert.match(viewSource, /failure-hint-consent-logs/)
  assert.match(viewSource, /failure-hint-consent-media/)
  assert.match(viewSource, /failure-hint-submit/)
  assert.match(viewSource, /failure-hint-dismiss/)
  assert.match(viewSource, /disabled=\{!selection\.logs \|\| submitting\}/)
  assert.match(viewSource, /disabled=\{!canSubmit \|\| submitting\}/)
})

test('opt-in selection defaults to both unchecked, disables media until logs checked, and dismiss never enables consent', () => {
  const on = { diagnostics: true, media: true }
  for (const origin of ['file', 'link', 'unknown']) assert.equal(hint.hintKind(origin, on), 'on')
  assert.equal(hint.hintKind('file', { diagnostics: true, media: false }), 'on')
  assert.equal(hint.hintKind('file', { diagnostics: false, media: true }), 'optin')
  assert.equal(hint.hintKind('link', { diagnostics: false, media: false }), 'optin')
  assert.equal(hint.hintKind('file', { diagnostics: true, media: true, unreadable: true }), 'optin')
  assert.equal(hint.HINT_COPY.on, '我们会收集本次错误信息，帮助改善体验，可在设置中关闭。')
  assert.doesNotMatch(hint.HINT_COPY.on, /视频|片段|原片|已发送|成功/)

  // Strict opt-in defaults: both unchecked, submit disabled, media ignored while logs unchecked.
  let sel = hint.createOptInSelection()
  assert.deepEqual(sel, { logs: false, media: false })
  assert.equal(hint.canSubmitOptIn(sel), false)
  assert.equal(hint.buildOptInConsentPayload(sel), null)

  // Checking media while logs is unchecked must keep both false.
  sel = hint.setOptInMedia(sel, true)
  assert.deepEqual(sel, { logs: false, media: false })
  assert.equal(hint.buildOptInConsentPayload(sel), null)

  // Checking logs enables submit with media still false.
  sel = hint.setOptInLogs(sel, true)
  assert.deepEqual(sel, { logs: true, media: false })
  assert.equal(hint.canSubmitOptIn(sel), true)
  assert.deepEqual(hint.buildOptInConsentPayload(sel), {
    diagnostics: true,
    media: false,
    full_original: false,
    informed: true,
  })

  // Checking media after logs enables media in payload while keeping full_original false.
  sel = hint.setOptInMedia(sel, true)
  assert.deepEqual(hint.buildOptInConsentPayload(sel), {
    diagnostics: true,
    media: true,
    full_original: false,
    informed: true,
  })

  // Unchecking logs resets media back to false and disables submit.
  sel = hint.setOptInLogs(sel, false)
  assert.deepEqual(sel, { logs: false, media: false })
  assert.equal(hint.canSubmitOptIn(sel), false)
  assert.equal(hint.buildOptInConsentPayload(sel), null)

  // Dismiss handler in FailureHint.tsx never calls setConsent.
  const dismissBody = viewSource.slice(viewSource.indexOf('const handleDismiss'), viewSource.indexOf('const handleSubmit'))
  assert.doesNotMatch(dismissBody, /setConsent/)

  // All 21 locales define diagnostics.optin.* keys and no stale default-on privacy_use copy.
  const localesDir = path.join(root, 'frontend/src/i18n/locales')
  const files = fs.readdirSync(localesDir).filter(f => f.endsWith('.json'))
  assert.equal(files.length, 21)
  for (const file of files) {
    const dict = JSON.parse(fs.readFileSync(path.join(localesDir, file), 'utf8'))
    for (const k of ['diagnostics.optin.title', 'diagnostics.optin.logs', 'diagnostics.optin.media', 'diagnostics.optin.submit', 'diagnostics.optin.dismiss', 'diagnostics.optin.saved']) {
      assert.ok(typeof dict[k] === 'string' && dict[k].trim().length > 0, `${file} missing ${k}`)
    }
  }
})

test('the first failure is remembered across a restart and does not repeat', () => {
  const memory = new Map()
  const storage = {
    getItem: key => memory.has(key) ? memory.get(key) : null,
    setItem: (key, value) => memory.set(key, value),
  }
  const first = hint.createHintGate(storage)
  assert.equal(first.claim(), true)
  assert.equal(first.claim(), false)
  const restarted = hint.createHintGate(storage)
  assert.equal(restarted.claim(), false)
  assert.equal(memory.get(hint.FAILURE_HINT_KEY), '1')
})

test('a failure already on screen is history; only a live flip arms the hint', () => {
  const home = fs.readFileSync(path.join(root, 'frontend/src/pages/HomePage.tsx'), 'utf8')
  const detail = fs.readFileSync(path.join(root, 'frontend/src/pages/ProjectDetailPage.tsx'), 'utf8')
  const importer = fs.readFileSync(path.join(root, 'frontend/src/features/studio/CreativeImport.tsx'), 'utf8')
  assert.match(home, /nextLiveFailure/)
  assert.match(home, /<FailureHint/)
  assert.match(detail, /nextLiveFailure/)
  assert.doesNotMatch(importer, /FailureHint/)
  assert.match(importer, /navigate\(`\/project\/\$\{result\.project_id\}`\)/)
  let previous = {}
  let step = hint.nextLiveFailure(previous, [{ id: 'old', status: 'failed', source_file: 'a.mp4' }])
  assert.equal(step.failed, null)
  previous = step.previous
  step = hint.nextLiveFailure(previous, [{ id: 'old', status: 'failed', source_file: 'a.mp4' }])
  assert.equal(step.failed, null)
  step = hint.nextLiveFailure({}, [{ id: 'live', status: 'processing', source_file: 'b.mp4' }])
  step = hint.nextLiveFailure(step.previous, [{ id: 'live', status: 'failed', source_file: 'b.mp4' }])
  assert.equal(step.failed.id, 'live')
})

test('the hint dismisses itself and pauses while hovered', () => {
  const pending = []
  const schedule = (fn, ms) => { const id = pending.length; pending.push({ fn, ms, id }); return id }
  const cancel = id => { const item = pending.find(entry => entry.id === id); if (item) item.cancelled = true }
  let done = 0
  const clock = hint.createHintTimer(hint.FAILURE_HINT_MS, () => { done += 1 }, schedule, cancel)
  clock.start(1_000)
  assert.equal(pending[0].ms, 7000)
  clock.pause(3_000)
  assert.equal(clock.paused, true)
  assert.equal(clock.remaining, 5000)
  clock.resume(4_000)
  assert.equal(pending.at(-1).ms, 5000)
  pending.at(-1).fn()
  assert.equal(done, 1)
  clock.resume(9_000)
  assert.equal(done, 1)
})

test('index.css has zero external Google Fonts imports and STAGE_COLORS has zero legacy purple/pink', () => {
  const indexCss = fs.readFileSync(path.join(root, 'frontend/src/index.css'), 'utf8')
  const progressStore = fs.readFileSync(path.join(root, 'frontend/src/stores/useSimpleProgressStore.ts'), 'utf8')
  assert.doesNotMatch(indexCss, /fonts\.googleapis\.com|fonts\.gstatic\.com/i)
  assert.doesNotMatch(progressStore, /#722ed1|#eb2f96/i)
})
