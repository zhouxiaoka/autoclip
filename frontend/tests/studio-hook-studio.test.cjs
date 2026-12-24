const { test } = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const ts = require('typescript')
const { runInSandbox } = require('./vm-sandbox.cjs')
const { loadTs } = require('./load-ts.cjs')

const ROOT = path.resolve(__dirname, '../..')

function loadEventCatalogApi() {
  const file = path.join(ROOT, 'frontend/src/analytics/eventCatalog.ts')
  const js = ts.transpileModule(fs.readFileSync(file, 'utf8'), {
    compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2020 },
  }).outputText
  const mod = { exports: {} }
  runInSandbox(js, { exports: mod.exports, module: mod, Set, Map, Object, String, JSON, URL }, { filename: file })
  return mod.exports
}

test('virtualTimeline hook helpers split headlines, prepend lead-in with inherited crop, and remove cleanly', () => {
  const vt = loadTs(path.join(ROOT, 'frontend/src/features/studio/editor/virtualTimeline.ts'))

  // Balanced 2-line split for packaging headlines
  const lines = vt.splitOpeningHeadline('剪得越精细，播客切片反而没人看？')
  assert.equal(lines.length, 2)
  assert.equal(lines[0], '剪得越精细，')
  assert.equal(lines[1], '播客切片反而没人看？')

  // Packaging draft keeps title_lines synced
  const pkgDraft = {
    id: 'd1',
    title: 'Demo',
    hook: '',
    aspect: 'portrait',
    layout: 'crop',
    crop_x: 0.5,
    scenes: [
      { id: 's1', label: 'A', start: 0, end: 12, evidence: '', crop_x: 0.5 },
      {
        id: 's2',
        label: 'B',
        start: 14,
        end: 32,
        evidence: '',
        crop_x: 0.72,
        crop_track: [{ start: 0, crop_x: 0.72, mode: 'crop' }],
      },
    ],
    packaging: {
      version: 1,
      template: 'interview_zh',
      audience_language: 'zh',
      source_language: 'zh',
      title_lines: ['旧标题'],
      title_accent_line: 0,
      cues: [],
      speakers: [],
      tags: [],
      tags_enabled: true,
      highlights: [],
      burned_captions: false,
      fallback: false,
    },
  }

  const patched = vt.buildOpeningHeadlinePatch(pkgDraft, '剪得越精细，播客切片反而没人看？', 'editorial')
  assert.equal(patched.hook, '剪得越精细，播客切片反而没人看？')
  assert.equal(patched.packaging.title_enabled, true)
  assert.equal(patched.packaging.title_lines.length, 2)

  // Highlight lead-in prepends at index 0, inherits crop_x from donor s2, and preserves all main scenes
  const withLead = vt.applyHighlightLeadIn(
    pkgDraft,
    { scene_id: 's2', start: 24.0, end: 26.6, quote: '90% 的切片都死在前三秒' },
    'hook-1',
    '高光前置',
  )
  assert.equal(withLead.length, 3)
  assert.equal(withLead[0].role, 'hook')
  assert.equal(withLead[0].crop_x, 0.72)
  assert.equal(withLead[0].start, 24)
  assert.equal(withLead[0].end, 26.6)
  assert.equal(vt.findHighlightLeadIn(withLead).id, 'hook-1')

  // Replacing lead-in does not duplicate hook scenes
  const replaced = vt.applyHighlightLeadIn(
    { ...pkgDraft, scenes: withLead },
    { scene_id: 's2', start: 28.0, end: 30.5, quote: '十分钟出五条' },
    'hook-2',
    '高光前置',
  )
  assert.equal(replaced.length, 3)
  assert.equal(replaced[0].id, 'hook-2')

  // Removing lead-in restores original main scenes
  const removed = vt.removeHighlightLeadIn(replaced)
  assert.equal(removed.length, 2)
  assert.equal(vt.findHighlightLeadIn(removed), undefined)
})

test('studio_hook_applied telemetry conforms to event_catalog contract', () => {
  const docsCatalog = JSON.parse(fs.readFileSync(path.join(ROOT, 'docs/analytics/event_catalog.json'), 'utf8'))
  const backendCatalog = JSON.parse(fs.readFileSync(path.join(ROOT, 'backend/core/event_catalog.json'), 'utf8'))
  assert.deepEqual(docsCatalog.events.studio_hook_applied, backendCatalog.events.studio_hook_applied)

  const workflow = loadTs(path.join(ROOT, 'frontend/src/analytics/workflow.ts'))
  const catalogApi = loadEventCatalogApi()
  const props = workflow.safeStudioProperties({
    hook_angle: 'contrarian',
    has_lead_in: true,
    created_versions: 3,
    aspect: 'portrait',
    hook: 'private text should be stripped',
  })
  assert.equal(props.hook_angle, 'contrarian')
  assert.equal(props.has_lead_in, true)
  assert.equal(props.created_versions, 3)
  assert.equal(props.hook, undefined)

  const errors = catalogApi.validateEvent('studio_hook_applied', props, docsCatalog)
  assert.equal(errors.length, 0, JSON.stringify(errors))
})

test('issue #1375: formatOpeningHeadlineInput and EditorInspector preserve spaces while typing and across redraws', async () => {
  const vt = loadTs(path.join(ROOT, 'frontend/src/features/studio/editor/virtualTimeline.ts'))

  // 1. Pure round-trip across 20 redraws for English & CJK titles
  const english = 'Defending Your Faith Without Training Is Like Firing a Bazooka Blindly'
  let text = english
  for (let i = 0; i < 20; i += 1) {
    const lines = vt.splitOpeningHeadline(text)
    assert.equal(lines.length, 2)
    text = vt.formatOpeningHeadlineInput(lines)
  }
  assert.equal(text, english)

  const chinese = '剪得越精细，播客切片反而没人看？'
  assert.equal(vt.formatOpeningHeadlineInput(vt.splitOpeningHeadline(chinese)), chinese)

  // 2. Mounted EditorInspector character-by-character typing + blur persistence
  const { Window } = await import('happy-dom')
  const win = new Window({ url: 'http://localhost/' })
  win.document.body.innerHTML = '<div id="root"></div>'
  const prevWindow = global.window
  const prevDocument = global.document
  const prevNavigatorDesc = Object.getOwnPropertyDescriptor(globalThis, 'navigator')
  const prevHTMLElement = global.HTMLElement
  const prevHTMLInputElement = global.HTMLInputElement
  const prevEvent = global.Event
  const prevActEnv = global.IS_REACT_ACT_ENVIRONMENT
  global.window = win
  global.document = win.document
  Object.defineProperty(globalThis, 'navigator', { value: win.navigator, writable: true, configurable: true })
  global.HTMLElement = win.HTMLElement
  global.HTMLInputElement = win.HTMLInputElement
  global.Event = win.Event
  global.IS_REACT_ACT_ENVIRONMENT = true
  const React = require('react')
  const { act } = React
  const { createRoot } = require('react-dom/client')

  const EditorInspector = loadTs(path.join(ROOT, 'frontend/src/features/studio/editor/EditorInspector.tsx'), {
    antd: { Switch: () => null },
    '../../../i18n': { getLocale: () => 'en', t: k => k },
    '../../../utils/pipInstallError': { pipInstallErrorText: () => '' },
    '../../../ui': {
      Btn: ({ children, onClick }) => React.createElement('button', { type: 'button', onClick }, children),
      Dialog: () => null,
      ProgressLine: () => null,
      Row: ({ children }) => React.createElement('div', null, children),
      Segmented: () => null,
      StatusDot: () => null,
      acToast: { success: () => {}, error: () => {}, info: () => {}, warning: () => {} },
      fmtDuration: s => `${s}s`,
    },
    '../../../analytics/flags': { useFlag: () => false },
    '../editingStyleMedia': { posterForTemplate: () => '' },
    '../templateCatalogClient': {
      installRemoteTemplate: async () => ({}),
      resolveLocalizedCopy: v => v,
      useTemplateCatalog: () => ({ items: [], installed: [], loading: false, refresh: () => {} }),
    },
    '../TemplateCloneModal': { __esModule: true, default: () => null },
    '../outputShare': { copyText: async () => true },
    './FullTranscriptEditor': { __esModule: true, default: () => null },
    __globals: { window: win, document: win.document, navigator: win.navigator },
  }).default

  let currentDraft = {
    id: 'draft-1375',
    title: 'Clip',
    hook: '',
    aspect: 'portrait',
    layout: 'crop',
    crop_x: 0.5,
    subtitles: true,
    scenes: [{ id: 's1', label: 'A', start: 0, end: 10, evidence: '', crop_x: 0.5 }],
    packaging: {
      version: 1,
      template: 'interview_zh',
      audience_language: 'en',
      source_language: 'en',
      title_lines: [''],
      title_enabled: true,
      title_accent_line: 0,
      cues: [],
      speakers: [],
      tags: [],
      tags_enabled: false,
      highlights: [],
      burned_captions: false,
      fallback: false,
    },
  }

  const container = win.document.getElementById('root')
  const root = createRoot(container)
  const renderInspector = () => {
    act(() => {
      root.render(React.createElement(EditorInspector, {
        activeTab: 'frame',
        onTabChange: () => {},
        draft: currentDraft,
        scene: currentDraft.scenes[0],
        currentTime: 0,
        cues: [],
        sourceCues: [],
        editableTimeline: true,
        getSubtitlePosition: () => null,
        framing: { status: null, busy: false, error: '' },
        patch: changes => {
          currentDraft = { ...currentDraft, ...changes }
          renderInspector()
        },
        onSeekSubtitle: () => {},
        onPlaySubtitle: () => {},
        onShot: () => {},
        onAutoFrame: () => {},
        onInstallFraming: () => {},
        onExtendStartToCue: () => {},
        onExtendEndToCue: () => {},
        onTrimFirstCue: () => {},
        onTrimLastCue: () => {},
      }))
    })
  }

  const setInputValue = (el, val) => {
    const setter = Object.getOwnPropertyDescriptor(win.HTMLInputElement.prototype, 'value').set
    setter.call(el, val)
    el.dispatchEvent(new win.Event('input', { bubbles: true }))
  }

  try {
    renderInspector()
    const input = container.querySelector('input[aria-label="画面标题"]')
    assert.ok(input, 'headline input must render in frame tab')

    const target = 'Hello world 2026'
    let typed = ''
    for (const ch of target) {
      typed += ch
      act(() => {
        setInputValue(input, typed)
      })
      assert.equal(input.value, typed, `space/char lost while typing "${typed}"`)
    }

    // Blur resyncs from stored packaging.title_lines without dropping any space
    act(() => {
      input.dispatchEvent(new win.FocusEvent('blur', { bubbles: true }))
    })
    assert.equal(input.value, 'Hello world 2026')
    assert.deepEqual([...currentDraft.packaging.title_lines], ['Hello', 'world 2026'])
    assert.equal(currentDraft.packaging.title_enabled, true)
  } finally {
    act(() => { root.unmount() })
    global.window = prevWindow
    global.document = prevDocument
    if (prevNavigatorDesc) Object.defineProperty(globalThis, 'navigator', prevNavigatorDesc)
    else delete globalThis.navigator
    global.HTMLElement = prevHTMLElement
    global.HTMLInputElement = prevHTMLInputElement
    global.Event = prevEvent
    global.IS_REACT_ACT_ENVIRONMENT = prevActEnv
    win.close()
  }
})
