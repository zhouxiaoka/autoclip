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
  const prevHTMLInputElement = global.HTMLInputElement
  const prevEvent = global.Event
  const prevActEnv = global.IS_REACT_ACT_ENVIRONMENT
  const prevNavDesc = Object.getOwnPropertyDescriptor(globalThis, 'navigator')
  global.window = win
  global.document = win.document
  global.HTMLElement = win.HTMLElement
  global.HTMLInputElement = win.HTMLInputElement
  global.Event = win.Event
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
    global.HTMLInputElement = prevHTMLInputElement
    global.Event = prevEvent
    global.IS_REACT_ACT_ENVIRONMENT = prevActEnv
    if (prevNavDesc) {
      Object.defineProperty(globalThis, 'navigator', prevNavDesc)
    } else {
      delete globalThis.navigator
    }
    win.close()
  }
}

test('P0: clearing title in EditorInspector never disables input and allows typing a replacement title directly', async () => {
  await withHappyDom(async win => {
    const EditorInspector = loadTs(path.join(srcRoot, 'features/studio/editor/EditorInspector.tsx'), {
      antd: {
        Switch: ({ checked, onChange, 'aria-label': ariaLabel, 'data-testid': testId }) =>
          React.createElement('button', {
            type: 'button',
            role: 'switch',
            'aria-checked': Boolean(checked),
            'aria-label': ariaLabel,
            'data-testid': testId,
            onClick: () => onChange?.(!checked),
          }),
      },
      '../../../i18n': { getLocale: () => 'zh', t: k => k },
      '../../../utils/pipInstallError': { pipInstallErrorText: () => '' },
      '../../../ui': {
        Btn: ({ children, onClick, disabled, loading: _l, variant: _v, size: _s, ...rest }) =>
          React.createElement('button', { type: 'button', onClick, disabled, ...rest }, children),
        Dialog: ({ open, children }) => (open ? React.createElement('div', null, children) : null),
        ProgressLine: () => null,
        Row: ({ label, hint, children }) => React.createElement('div', null, React.createElement('span', null, label), hint ? React.createElement('small', null, hint) : null, children),
        Segmented: ({ options, value, onChange }) =>
          React.createElement('div', null, options.map(o => React.createElement('button', { key: o.value, type: 'button', 'aria-pressed': value === o.value, onClick: () => onChange?.(o.value) }, o.label))),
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

    let latestDraft = {
      id: 'd1',
      title: 'Clip',
      revision: 1,
      aspect: 'portrait',
      layout: 'crop',
      hook: 'Initial Title',
      original_audio: true,
      subtitles: true,
      scenes: [{ id: 's1', label: 'S1', start: 0, end: 12 }],
      packaging: {
        version: 2,
        template: 'editorial',
        title_enabled: true,
        title_lines: ['Initial Title'],
        captions_enabled: true,
        cues: [],
      },
    }

    function StatefulHost({ silenceTrim }) {
      const [draft, setDraft] = React.useState(latestDraft)
      latestDraft = draft
      return React.createElement(EditorInspector, {
        draft,
        patch: changes => setDraft(prev => ({ ...prev, ...changes })),
        templateEditable: false,
        activeTab: 'frame',
        onTabChange: () => {},
        editableTimeline: true,
        scene: draft.scenes[0],
        currentTime: 1,
        cues: [],
        sourceCues: [],
        onSeekSubtitle: () => {},
        onPlaySubtitle: () => {},
        onShot: () => {},
        framing: { busy: false },
        onAutoFrame: () => {},
        onInstallFraming: () => {},
        silenceTrim,
        onTrimSilences: () => {},
      })
    }

    const container = win.document.getElementById('root')
    const root = createRoot(container)
    await act(async () => {
      root.render(React.createElement(StatefulHost, { silenceTrim: { busy: false } }))
    })

    const input = win.document.querySelector('input[aria-label="画面标题"]')
    assert.ok(input, 'title input should render')
    assert.equal(input.disabled, false)

    // Helper to trigger React onChange on the rendered controlled <input>
    const setInputValue = async val => {
      const propsKey = Object.keys(input).find(k => k.startsWith('__reactProps$'))
      assert.ok(propsKey && typeof input[propsKey].onChange === 'function', 'input must have React onChange handler')
      await act(async () => {
        input.value = val
        input[propsKey].onChange({ target: input, currentTarget: input })
      })
    }

    // 1. Clear the title completely
    await setInputValue('')
    assert.equal(latestDraft.packaging.title_enabled, false, 'clearing text marks title_enabled false for render')
    assert.equal(input.disabled, false, 'clearing title MUST NOT disable the input')

    // 2. Immediately type a replacement title without touching any switch
    await setInputValue('Fresh Replacement')
    assert.equal(input.disabled, false)
    assert.equal(latestDraft.packaging.title_enabled, true, 'typing new title automatically re-enables title_enabled')
    assert.equal(latestDraft.packaging.title_lines.join(' '), 'Fresh Replacement')

    // 3. Verify live region semantics on silence trim status (status vs alert)
    const statusEl = win.document.querySelector('[data-testid="inspector-silence-trim-status"]')
    assert.ok(statusEl)
    assert.equal(statusEl.getAttribute('role'), 'status')
    assert.equal(statusEl.getAttribute('aria-live'), 'polite')

    await act(async () => {
      root.render(React.createElement(StatefulHost, { silenceTrim: { busy: false, error: 'Trim failed' } }))
    })
    assert.equal(win.document.querySelector('[data-testid="inspector-silence-trim-status"]').getAttribute('role'), 'alert')

    await act(async () => {
      root.unmount()
    })
  })
})

test('P1 Path A & Path B: useSilenceTrim rejects stale in-flight results and invalidates undo after subsequent scene edits', async () => {
  await withHappyDom(async win => {
    let resolveTrim = null
    let trimCallCount = 0

    const { useSilenceTrim } = loadTs(path.join(srcRoot, 'features/studio/editor/useSilenceTrim.ts'), {
      '../../../i18n': { t: k => k },
      '../api': {
        studioApi: {
          trimSilences: () => {
            trimCallCount += 1
            return new Promise(resolve => { resolveTrim = resolve })
          },
        },
        errorText: e => String(e),
      },
    })

    let api = null
    let currentDraft = {
      id: 'd1',
      scenes: [{ id: 's1', label: 'S1', start: 0, end: 12 }],
    }
    const draftRef = { current: currentDraft }
    const patchedScenes = []

    function Harness({ draft, framingBusy = false }) {
      draftRef.current = draft
      api = useSilenceTrim({
        projectId: 'p1',
        draft,
        draftRef,
        framingBusy,
        patch: changes => {
          if (changes.scenes) {
            patchedScenes.push(changes.scenes)
            currentDraft = { ...draftRef.current, scenes: changes.scenes }
            draftRef.current = currentDraft
          }
        },
      })
      return null
    }

    const container = win.document.getElementById('root')
    const root = createRoot(container)
    await act(async () => {
      root.render(React.createElement(Harness, { draft: currentDraft, framingBusy: true }))
    })

    // Guard: cannot start trim while auto-framing is busy
    await act(async () => {
      await api.trimSilences()
    })
    assert.equal(trimCallCount, 0, 'must not start silence trim while auto-framing is busy')

    // Path A: User edits scenes while trimSilences is in flight -> stale response discarded
    await act(async () => {
      root.render(React.createElement(Harness, { draft: currentDraft, framingBusy: false }))
    })
    let inFlightPromise = null
    await act(async () => {
      inFlightPromise = api.trimSilences()
    })
    assert.equal(trimCallCount, 1)

    // User modifies scenes while request is pending
    const userEditedDraft = {
      id: 'd1',
      scenes: [{ id: 's1', label: 'S1', start: 0, end: 9 }],
    }
    currentDraft = userEditedDraft
    await act(async () => {
      root.render(React.createElement(Harness, { draft: userEditedDraft, framingBusy: false }))
    })

    // Stale server response arrives
    await act(async () => {
      resolveTrim({
        scenes: [{ id: 's1', label: 'S1', start: 0, end: 10.5 }],
        removed_count: 2,
        removed_sec: 1.5,
      })
      await inFlightPromise
    })
    assert.equal(patchedScenes.length, 0, 'stale trim response MUST NOT overwrite in-flight user edits')
    assert.equal(api.silenceTrim.error, 'studio.workbench.silence_trim_stale')

    // Path B: Clean trim succeeds -> subsequent user scene edit invalidates canUndo
    await act(async () => {
      inFlightPromise = api.trimSilences()
    })
    const trimmedScenes = [{ id: 's1', label: 'S1', start: 0, end: 7.5 }]
    await act(async () => {
      resolveTrim({
        scenes: trimmedScenes,
        removed_count: 1,
        removed_sec: 1.5,
      })
      await inFlightPromise
    })
    assert.equal(patchedScenes.length, 1)
    assert.equal(api.silenceTrim.canUndo, true)

    // Render with the trimmed scenes, then simulate a subsequent user timeline edit
    await act(async () => {
      root.render(React.createElement(Harness, { draft: { id: 'd1', scenes: trimmedScenes }, framingBusy: false }))
    })
    assert.equal(api.silenceTrim.canUndo, true, 'canUndo remains valid when scenes match applied trim')

    const laterUserEdit = { id: 'd1', scenes: [{ id: 's1', label: 'S1', start: 1, end: 7 }] }
    await act(async () => {
      root.render(React.createElement(Harness, { draft: laterUserEdit, framingBusy: false }))
    })
    assert.equal(api.silenceTrim.canUndo, false, 'subsequent scene edit MUST invalidate undo snapshot')

    // Calling undoSilenceTrim after invalidation must be a no-op
    await act(async () => {
      api.undoSilenceTrim()
    })
    assert.equal(patchedScenes.length, 1, 'undo after invalidation MUST NOT clobber later edits')

    await act(async () => {
      root.unmount()
    })
  })
})

test('CodeRabbit #5: OutputVariantCard hides inline runtime install-and-run retry when studio_automotion_beta_v1 is OFF', async () => {
  let flagOn = false

  await withHappyDom(async win => {
    const Card = loadTs(path.join(srcRoot, 'features/studio/OutputVariantCard.tsx'), {
      'react-router-dom': {
        Link: ({ to, children, className }) => React.createElement('a', { href: to, className }, children),
        useNavigate: () => () => {},
      },
      '../../i18n': { t: k => k },
      '../../ui': {
        acToast: { info: () => {}, warning: () => {}, success: () => {} },
        Btn: ({ children, onClick, disabled, className }) =>
          React.createElement('button', { type: 'button', onClick, disabled, className }, children),
        Icon: { Edit: () => null, ThumbsDown: () => null },
        fmtDuration: sec => `${sec}s`,
      },
      '../../analytics/flags': { useFlag: name => (name === 'studio_automotion_beta_v1' ? flagOn : true) },
      '../../analytics/studio': {
        trackAutoMotionRequested: () => {},
        trackAutoMotionVersionSwitched: () => {},
        trackOutputPlayEnded: () => {},
        trackOutputPlayed: () => {},
      },
      './StudioDownloadLink': { default: () => null },
      './OutputFeedback': { default: () => null },
      './api': {
        exportPoster: () => '/poster.jpg',
        studioApi: {
          video: () => '/video.mp4',
          variantCover: () => '/cover.jpg',
          triggerAutoMotion: async () => ({}),
          switchAutoMotionVersion: async () => ({}),
        },
      },
      './outputVariantPublish': {
        outputAnalytics: () => ({ template: 'editorial' }),
        studioPublishPreviewPath: () => '/publish',
      },
      './outputShare': {
        markRatingAsked: () => {},
        markStarPrompted: () => {},
        shouldAskRating: () => false,
        shouldAskStar: () => false,
      },
      './platformLabel': { platformLabel: s => s },
      './packagingLabel': { packagingLabel: () => '', packagingFallbackHint: () => '' },
      './quick-output.css': {},
      './subtitleState': { effectiveSubtitles: () => true },
      './failureAction': { readableFailure: () => '', failureStep: () => '', BILLING_GUIDANCE: '' },
    }).default

    const props = {
      projectId: 'p1',
      variant: {
        id: 'v1',
        draft_id: 'd1',
        draft_revision: 1,
        strategy_id: 'tiktok',
        strategy_version: 1,
        branding: { outro_enabled: false, outro_version: '1' },
        status: 'completed',
        render_job_id: 'j1',
        html_template: 'editorial',
        created_at: '2026-04-01T00:00:00Z',
        automotion_beta: {
          status: 'fallback',
          active_version: 'original',
          reason: 'missing_packaging_runtime',
        },
      },
      job: {
        job_id: 'j1',
        draft_id: 'd1',
        title: 'Clip',
        revision: 1,
        status: 'completed',
        percent: 100,
        created_at: '2026-04-01T00:00:00Z',
        result: { width: 1080, height: 1920, duration: 20, warnings: [] },
      },
      onRetry: () => {},
      onProduce: () => {},
    }

    const container = win.document.getElementById('root')
    const root = createRoot(container)
    await act(async () => {
      root.render(React.createElement(Card, props))
    })
    assert.equal(win.document.querySelector('[data-testid="automotion-inline-install-btn"]'), null)

    flagOn = true
    await act(async () => {
      root.render(React.createElement(Card, props))
    })
    assert.ok(win.document.querySelector('[data-testid="automotion-inline-install-btn"]'))

    await act(async () => {
      root.unmount()
    })
  })
})

test('all 21 UI locales define studio.workbench.silence_trim_stale', () => {
  const localesDir = path.join(srcRoot, 'i18n/locales')
  const files = fs.readdirSync(localesDir).filter(f => f.endsWith('.json')).sort()
  assert.equal(files.length, 21)
  for (const file of files) {
    const data = JSON.parse(fs.readFileSync(path.join(localesDir, file), 'utf8'))
    assert.equal(typeof data['studio.workbench.silence_trim_stale'], 'string', `${file} missing silence_trim_stale`)
    assert.ok(data['studio.workbench.silence_trim_stale'].trim().length > 0)
  }
})
