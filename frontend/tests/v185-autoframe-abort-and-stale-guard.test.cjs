const { test } = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const React = require('react')
const { createRoot } = require('react-dom/client')
const { act } = require('react')
const { loadTs } = require('./load-ts.cjs')

const srcRoot = path.join(__dirname, '../src')

async function withHappyDom(fn) {
  const { Window } = await import('happy-dom')
  const win = new Window({ url: 'http://localhost/' })
  win.document.body.innerHTML = '<div id="root"></div>'
  const prevWindow = global.window
  const prevDocument = global.document
  const prevHTMLElement = global.HTMLElement
  const prevActEnv = global.IS_REACT_ACT_ENVIRONMENT
  const prevNavDesc = Object.getOwnPropertyDescriptor(globalThis, 'navigator')
  global.window = win
  global.document = win.document
  global.HTMLElement = win.HTMLElement
  global.IS_REACT_ACT_ENVIRONMENT = true
  Object.defineProperty(globalThis, 'navigator', {
    value: win.navigator,
    configurable: true,
    writable: true,
  })
  try {
    return await fn(win)
  } finally {
    global.window = prevWindow
    global.document = prevDocument
    global.HTMLElement = prevHTMLElement
    global.IS_REACT_ACT_ENVIRONMENT = prevActEnv
    if (prevNavDesc) {
      Object.defineProperty(globalThis, 'navigator', prevNavDesc)
    } else {
      delete globalThis.navigator
    }
    win.close()
  }
}

test('studioApi.autoFrame uses 300000ms timeout and forwards AbortSignal', async () => {
  const postCalls = []
  const { studioApi } = loadTs(path.join(srcRoot, 'features/studio/api.ts'), {
    '../../services/api': {
      default: {
        defaults: { baseURL: '/api/v1' },
        post: async (url, body, config) => {
          postCalls.push({ url, body, config })
          return { scenes: [] }
        },
        get: async () => ({}),
        put: async () => ({}),
        delete: async () => ({}),
      },
    },
    '../../analytics/posthog': { captureBusinessEvent: () => {} },
    '../../analytics/workflow': {
      safeStudioProperties: p => p,
      telemetryId: () => 'tid',
    },
    '../../analytics/studio': {
      observeStudioOperation: async (_name, fn) => fn(),
      studioImportProperties: () => ({}),
      studioGoals: () => ({}),
      observeStudioWorkspace: () => {},
    },
    '../../analytics/observer': { workflow: { context: () => ({}), watch: () => {} } },
    './transcriptionRecovery': { probeConfig: () => ({}) },
    './noticeRuntime': { noteWorkspaceCompletion: () => {} },
    './subtitleState': { effectiveSubtitles: () => true },
  })

  const controller = new AbortController()
  await studioApi.autoFrame('proj-1', { id: 'd1', scenes: [] }, 'manual', controller.signal)
  assert.equal(postCalls.length, 1)
  assert.equal(postCalls[0].url, '/studio/proj-1/auto-frame')
  assert.equal(postCalls[0].config.timeout, 300000)
  assert.equal(postCalls[0].config.signal, controller.signal)
})

test('useEditorFraming: cancelAutoFrame aborts request cleanly, unmount aborts, and in-flight scene edit discards stale result', async () => {
  await withHappyDom(async win => {
    let resolveAutoFrame = null
    let rejectAutoFrame = null
    const signals = []

    const { useEditorFraming } = loadTs(path.join(srcRoot, 'features/studio/editor/useEditorFraming.ts'), {
      '../../../i18n': { t: k => k },
      '../api': {
        studioApi: {
          framingStatus: async () => ({ status: 'installed' }),
          framingInstall: async () => ({ status: 'installed', started: false }),
          autoFrame: (_pid, _draft, _trigger, signal) => {
            signals.push(signal)
            return new Promise((resolve, reject) => {
              resolveAutoFrame = resolve
              rejectAutoFrame = reject
            })
          },
        },
        errorText: e => String(e),
      },
    })

    let hookApi = null
    let currentDraft = {
      id: 'd1',
      aspect: 'portrait',
      layout: 'fit',
      crop_x: 0.5,
      scenes: [{ id: 's1', label: 'S1', start: 0, end: 12 }],
    }
    const draftRef = { current: currentDraft }
    const patchedScenes = []

    function Harness({ draft }) {
      draftRef.current = draft
      hookApi = useEditorFraming({
        projectId: 'p1',
        draft,
        draftRef,
        currentTimeRef: { current: 1 },
        publishJobId: null,
        patch: changes => {
          if (changes.scenes) patchedScenes.push(changes.scenes)
        },
      })
      return null
    }

    const container = win.document.getElementById('root')
    const root = createRoot(container)
    await act(async () => {
      root.render(React.createElement(Harness, { draft: currentDraft }))
    })
    // Wait for framingStatus effect to settle to 'installed'
    await act(async () => {
      await new Promise(r => setTimeout(r, 10))
    })

    // 1. User starts autoFrame and clicks cancel -> signal aborted, busy=false, no error
    let run1 = null
    await act(async () => {
      run1 = hookApi.autoFrame(currentDraft, 'manual')
    })
    assert.equal(hookApi.framing.busy, true)
    assert.equal(signals.length, 1)
    assert.equal(signals[0].aborted, false)

    await act(async () => {
      hookApi.cancelAutoFrame()
      rejectAutoFrame(Object.assign(new Error('canceled'), { code: 'ERR_CANCELED' }))
      await run1
    })
    assert.equal(signals[0].aborted, true, 'cancelAutoFrame must abort the AbortController signal')
    assert.equal(hookApi.framing.busy, false)
    assert.equal(hookApi.framing.error, undefined, 'user cancel must not show an error banner')
    assert.equal(patchedScenes.length, 0)

    // 2. User edits scenes while autoFrame is in flight -> stale response discarded
    let run2 = null
    await act(async () => {
      run2 = hookApi.autoFrame(currentDraft, 'manual')
    })
    const editedDraft = {
      ...currentDraft,
      scenes: [{ id: 's1', label: 'S1', start: 0, end: 8 }],
    }
    currentDraft = editedDraft
    await act(async () => {
      root.render(React.createElement(Harness, { draft: editedDraft }))
    })
    await act(async () => {
      resolveAutoFrame({
        scenes: [{ id: 's1', crop_x: 0.72, crop_track: [{ start: 0, crop_x: 0.72, mode: 'crop', ease: 0 }], fit_shots: 0 }],
      })
      await run2
    })
    assert.equal(patchedScenes.length, 0, 'stale autoFrame result MUST NOT overwrite user scene edits')
    assert.equal(hookApi.framing.error, 'studio.workbench.auto_frame_stale')

    // 2b. User switches aspect while autoFrame is in flight -> stale response discarded
    let run2b = null
    await act(async () => {
      run2b = hookApi.autoFrame(editedDraft, 'manual')
    })
    const aspectChangedDraft = {
      ...editedDraft,
      aspect: '16:9',
    }
    currentDraft = aspectChangedDraft
    await act(async () => {
      root.render(React.createElement(Harness, { draft: aspectChangedDraft }))
    })
    await act(async () => {
      resolveAutoFrame({
        scenes: [{ id: 's1', crop_x: 0.42, crop_track: [{ start: 0, crop_x: 0.42, mode: 'crop', ease: 0 }], fit_shots: 0 }],
      })
      await run2b
    })
    assert.equal(patchedScenes.length, 0, 'stale autoFrame result MUST NOT apply after aspect switch')
    assert.equal(hookApi.framing.error, 'studio.workbench.auto_frame_stale')

    // 3. Unmount while autoFrame is in flight -> signal automatically aborted
    await act(async () => {
      void hookApi.autoFrame(aspectChangedDraft, 'manual')
    })
    const lastSignal = signals[signals.length - 1]
    assert.equal(lastSignal.aborted, false)
    await act(async () => {
      root.unmount()
    })
    assert.equal(lastSignal.aborted, true, 'unmounting while in flight must abort signal')
  })
})

test('EditorInspector renders cancel button while framing.busy is true and calls onCancelAutoFrame', async () => {
  await withHappyDom(async win => {
    let cancelClicks = 0
    const EditorInspector = loadTs(path.join(srcRoot, 'features/studio/editor/EditorInspector.tsx'), {
      antd: {
        Switch: () => null,
      },
      '../../../i18n': { getLocale: () => 'zh', t: k => k },
      '../../../utils/pipInstallError': { pipInstallErrorText: () => '' },
      '../../../ui': {
        Btn: ({ children, onClick, disabled, loading: _l, variant: _v, size: _s, ...rest }) =>
          React.createElement('button', { type: 'button', onClick, disabled, ...rest }, children),
        Dialog: () => null,
        ProgressLine: () => null,
        Row: ({ label, children }) => React.createElement('div', null, label, children),
        Segmented: () => null,
        StatusDot: () => null,
        acToast: { success: () => {}, error: () => {}, info: () => {} },
        fmtDuration: s => `${s}s`,
      },
      '../../../analytics/flags': { useFlag: () => true },
      '../editingStyle': { isBuiltinTemplate: () => true },
      '../bilingualSrt': { hasBilingualCapability: () => false },
      '../editingStyleMedia': { posterForTemplate: () => null },
      '../templateCatalogClient': {
        installRemoteTemplate: async () => {},
        resolveLocalizedCopy: v => String(v || ''),
        useTemplateCatalog: () => ({ items: [], installed: [], refresh: () => {} }),
      },
      '../TemplateCloneModal': { default: () => null },
      '../outputShare': { copyText: async () => true },
      './FullTranscriptEditor': { default: () => null },
    }).default

    const container = win.document.getElementById('root')
    const root = createRoot(container)
    await act(async () => {
      root.render(React.createElement(EditorInspector, {
        draft: {
          id: 'd1',
          title: 'Clip',
          revision: 1,
          aspect: 'portrait',
          layout: 'crop',
          hook: '',
          original_audio: true,
          subtitles: true,
          scenes: [{ id: 's1', label: 'S1', start: 0, end: 12 }],
        },
        patch: () => {},
        activeTab: 'frame',
        onTabChange: () => {},
        editableTimeline: true,
        scene: { id: 's1', label: 'S1', start: 0, end: 12 },
        currentTime: 0,
        cues: [],
        sourceCues: [],
        onSeekSubtitle: () => {},
        onPlaySubtitle: () => {},
        onShot: () => {},
        framing: { busy: true, status: { status: 'installed' } },
        onAutoFrame: () => {},
        onCancelAutoFrame: () => { cancelClicks += 1 },
        onInstallFraming: () => {},
      }))
    })

    const cancelBtn = win.document.querySelector('[data-testid="inspector-cancel-autoframe-btn"]')
    assert.ok(cancelBtn, 'cancel button should render while auto-framing is busy')
    await act(async () => {
      cancelBtn.click()
    })
    assert.equal(cancelClicks, 1)

    await act(async () => {
      root.unmount()
    })
  })
})

test('all 21 UI locales define studio.workbench.auto_frame_stale', () => {
  const localesDir = path.join(srcRoot, 'i18n/locales')
  const files = fs.readdirSync(localesDir).filter(f => f.endsWith('.json')).sort()
  assert.equal(files.length, 21)
  for (const file of files) {
    const data = JSON.parse(fs.readFileSync(path.join(localesDir, file), 'utf8'))
    assert.equal(typeof data['studio.workbench.auto_frame_stale'], 'string', `${file} missing auto_frame_stale`)
    assert.ok(data['studio.workbench.auto_frame_stale'].trim().length > 0)
  }
})
