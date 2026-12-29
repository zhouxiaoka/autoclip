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

test('#1418: isExportPreviewOutdated detects dirty, updated, and revision mismatch states', () => {
  const { draftExportState, isExportPreviewOutdated } = loadTs(
    path.join(srcRoot, 'features/studio/draftExportState.ts'),
  )
  const v1Job = {
    job_id: 'job-v1',
    draft_id: 'draft-1',
    title: 'Demo',
    revision: 1,
    status: 'completed',
    percent: 100,
    created_at: '2026-04-01T00:00:00Z',
  }
  const v1Draft = { id: 'draft-1', revision: 1, aspect: 'portrait', html_template: 'editorial' }
  const v2Draft = { id: 'draft-1', revision: 2, aspect: 'portrait', html_template: 'editorial' }

  const readyState = draftExportState(v1Draft, [v1Job], false)
  assert.equal(isExportPreviewOutdated(v1Draft, v1Job, readyState, false), false)
  assert.equal(isExportPreviewOutdated(v1Draft, v1Job, readyState, true), true)

  const updatedState = draftExportState(v2Draft, [v1Job], false)
  assert.equal(updatedState.status, 'updated')
  assert.equal(isExportPreviewOutdated(v2Draft, v1Job, updatedState, false), true)
  assert.equal(isExportPreviewOutdated(v2Draft, undefined, updatedState, false), false)
})

test('#1418: EditorStage shows stale export banner + 1-click re-render CTA when exportOutdated is true', async () => {
  await withHappyDom(async win => {
    const EditorStage = loadTs(path.join(srcRoot, 'features/studio/editor/EditorStage.tsx'), {
      '../../../i18n': { t: k => k },
      '../../../ui': {
        Btn: ({ children, onClick, disabled, ...rest }) =>
          React.createElement('button', { type: 'button', onClick, disabled, ...rest }, children),
        Segmented: ({ options, value, onChange }) =>
          React.createElement(
            'div',
            null,
            options.map(opt =>
              React.createElement(
                'button',
                {
                  key: opt.value,
                  type: 'button',
                  disabled: opt.disabled,
                  'aria-pressed': value === opt.value,
                  onClick: () => onChange(opt.value),
                },
                opt.label,
              ),
            ),
          ),
      },
      '../api': {
        studioApi: {
          video: (pid, jid) => `/video/${pid}/${jid}`,
          source: pid => `/source/${pid}`,
          compatibleSource: (pid, ver) => `/compat/${pid}/${ver}`,
        },
        exportPoster: () => '/poster.jpg',
      },
      '../TitleArtwork': () => null,
      '../titlePresets': { isArtworkStyle: () => false },
      '../bilingualSrt': { cueSecondaryText: () => '' },
      '../captionAppearance': { captionAppearancePreviewStyle: () => ({}) },
      './virtualTimeline': { withoutEndingPunctuation: s => s },
    }).default

    let rerenderClicks = 0
    const baseProps = {
      projectId: 'p1',
      draft: {
        id: 'd1',
        title: 'Clip',
        revision: 2,
        aspect: 'portrait',
        layout: 'crop',
        hook: '',
        scenes: [{ id: 's1', label: 'S1', start: 0, end: 10 }],
      },
      selectedScene: 0,
      showingExport: true,
      previewJob: {
        job_id: 'job-v1',
        draft_id: 'd1',
        title: 'Clip',
        revision: 1,
        status: 'completed',
        percent: 100,
        created_at: '2026-04-01T00:00:00Z',
        result: { width: 1080, height: 1920, duration: 10, warnings: [] },
      },
      exportOutdated: true,
      exportBusy: false,
      onRerenderExport: () => { rerenderClicks += 1 },
      sourcePreview: { status: 'idle' },
      playbackError: false,
      cropping: false,
      subtitlesOn: true,
      previewCues: [],
      currentTime: 0,
      muted: false,
      exportMuted: false,
      sourceSize: { width: 1920, height: 1080 },
      video: { current: null },
      exportVideo: { current: null },
      exportPosition: { current: undefined },
      pendingExportSeek: { current: undefined },
      pendingSeekRef: { current: null },
      onShowPreview: () => {},
      onPreparePreview: async () => {},
      onPreviewStall: () => {},
      onClearPreviewStall: () => {},
      onSetFailedExportPreview: () => {},
      onSetPlaybackError: () => {},
      onSetPlaying: () => {},
      onSetSourceDuration: () => {},
      onSetSourceSize: () => {},
      onTogglePlay: () => {},
      onToggleExportPlay: () => {},
      onSeekExport: () => {},
      onSyncExportPlayback: () => {},
      onTimeUpdate: () => {},
      onShot: () => {},
    }

    const container = win.document.getElementById('root')
    const root = createRoot(container)
    await act(async () => {
      root.render(React.createElement(EditorStage, baseProps))
    })

    const banner = win.document.querySelector('[data-testid="editor-stale-export-banner"]')
    const chip = win.document.querySelector('[data-testid="editor-export-outdated-chip"]')
    const btn = win.document.querySelector('[data-testid="editor-rerender-stale-preview-btn"]')
    assert.ok(banner, 'stale export banner should be visible')
    assert.ok(chip, 'stale export chip should be visible in stage meta')
    assert.ok(btn, '1-click re-render button should be visible')

    await act(async () => {
      btn.click()
    })
    assert.equal(rerenderClicks, 1)

    await act(async () => {
      root.render(React.createElement(EditorStage, { ...baseProps, exportOutdated: false }))
    })
    assert.equal(win.document.querySelector('[data-testid="editor-stale-export-banner"]'), null)
    assert.equal(win.document.querySelector('[data-testid="editor-export-outdated-chip"]'), null)

    await act(async () => {
      root.unmount()
    })
  })
})

test('#1418: EditorTopbar shows Apply edits & export label when exportOutdated is true', async () => {
  await withHappyDom(async win => {
    const EditorTopbar = loadTs(path.join(srcRoot, 'features/studio/editor/EditorTopbar.tsx'), {
      '../../../i18n': { t: k => k },
      '../../../ui': {
        Icon: { Back: () => null, Edit: () => null },
      },
      '../../../context/ThemeContext': {
        useTheme: () => ({ theme: 'dark', toggleTheme: () => {} }),
      },
    }).default

    const props = {
      draft: { id: 'd1', title: 'Clip', revision: 2 },
      saveStatus: 'saved',
      canUndo: false,
      canRedo: false,
      busy: '',
      exportBusy: false,
      exportOutdated: true,
      nleEnabled: false,
      onBackOverview: () => {},
      onRenameTitle: () => {},
      onUndo: () => {},
      onRedo: () => {},
      onSaveNow: () => {},
      onExportMp4: () => {},
      onExportNle: () => {},
    }

    const container = win.document.getElementById('root')
    const root = createRoot(container)
    await act(async () => {
      root.render(React.createElement(EditorTopbar, props))
    })

    const btn = win.document.querySelector('[data-testid="editor-export-mp4-btn"]')
    assert.ok(btn)
    assert.equal(btn.getAttribute('data-export-outdated'), 'true')
    assert.equal(btn.textContent, 'studio.workbench.apply_and_export_mp4')

    await act(async () => {
      root.render(React.createElement(EditorTopbar, { ...props, exportOutdated: false }))
    })
    assert.equal(btn.getAttribute('data-export-outdated'), 'false')
    assert.equal(btn.textContent, '导出 MP4')

    await act(async () => {
      root.unmount()
    })
  })
})

test('#1418: useEditorExport never downloads or publishes stale V1 job when draft has newer revision', async () => {
  await withHappyDom(async win => {
    const exportCalls = []
    const downloadCalls = []
    const publishedPaths = []
    const searchParamUpdates = []

    const { useEditorExport } = loadTs(path.join(srcRoot, 'features/studio/editor/useEditorExport.ts'), {
      '../../../ui/toast': { acToast: { success: () => {}, warning: () => {} } },
      '../../../i18n': { t: k => k },
      '../../../analytics/studio': {
        observeStudioDownload: async fn => fn(),
        studioDownloadRequested: () => {},
      },
      '../api': {
        studioApi: {
          export: async (pid, did, rev, draft, vid) => {
            exportCalls.push({ pid, did, rev, vid })
            return { job_id: `job-v${rev}`, draft_id: did, revision: rev, status: 'queued', percent: 0 }
          },
          video: (pid, jid) => `/video/${pid}/${jid}`,
        },
        errorText: e => String(e),
      },
      '../nativeDownload': {
        isDesktopDownload: () => true,
        saveStudioExport: async (pid, jid) => { downloadCalls.push({ pid, jid }) },
      },
      '../overrides': { markOutputTaken: () => {} },
    })

    let hookApi = null
    function Harness({ draft, dirty, jobs }) {
      hookApi = useEditorExport({
        projectId: 'p1',
        draftId: 'd1',
        variantId: 'v1',
        openedExportId: 'job-v1',
        workspace: {
          drafts: [draft],
          events: [],
          jobs,
          output_variants: [{ id: 'v1', draft_id: 'd1', draft_revision: 1, strategy_id: 'tiktok', strategy_version: 1, branding: { outro_enabled: false, outro_version: '1' }, status: 'completed', render_job_id: 'job-v1', created_at: '2026-04-01T00:00:00Z' }],
          analysis: null,
        },
        draft,
        dirty,
        setBusy: () => {},
        setError: () => {},
        setSearchParams: params => searchParamUpdates.push(params),
        navigateToPublish: p => publishedPaths.push(p),
        saveNow: async () => draft,
        refresh: () => {},
      })
      return null
    }

    const v1Job = {
      job_id: 'job-v1',
      draft_id: 'd1',
      title: 'Clip',
      revision: 1,
      status: 'completed',
      percent: 100,
      created_at: '2026-04-01T00:00:00Z',
    }
    const v2Draft = {
      id: 'd1',
      title: 'Edited Clip',
      revision: 2,
      aspect: 'portrait',
      html_template: 'editorial',
      scenes: [{ id: 's1', label: 'S1', start: 0, end: 8 }],
    }

    const container = win.document.getElementById('root')
    const root = createRoot(container)
    await act(async () => {
      root.render(React.createElement(Harness, { draft: v2Draft, dirty: false, jobs: [v1Job] }))
    })

    assert.equal(hookApi.exportOutdated, true)

    // 1. Export MP4 must NOT download stale job-v1; it must export revision 2.
    await act(async () => {
      await hookApi.exportAndSaveMp4()
    })
    assert.equal(downloadCalls.length, 0, 'must not silently download stale job-v1')
    assert.equal(exportCalls.length, 1)
    assert.equal(exportCalls[0].rev, 2)
    assert.equal(searchParamUpdates[0].export, 'job-v2')

    // 2. Publish must NOT navigate to stale job-v1; it must queue a fresh export first.
    await act(async () => {
      await hookApi.openPublish()
    })
    assert.equal(publishedPaths.length, 0, 'must not open Publish with stale job-v1')
    assert.equal(exportCalls.length, 2)
    assert.equal(exportCalls[1].rev, 2)

    await act(async () => {
      root.unmount()
    })
  })
})

test('AutoMotion eligibility: hides conflicting templates and respects backend capability flags while preserving 16:9 templates', async () => {
  const { isAutoMotionConflictingTemplate, isAutoMotionTemplateEligible } = loadTs(
    path.join(srcRoot, 'features/studio/automotionEligibility.ts'),
  )

  for (const id of [
    'depth_billboard',
    'depth_zen',
    'depth_card_peek',
    'depth_chapter_num',
    'depth_neon_glow',
    'depth_custom_future',
    'gta_wasted',
    'meme_setup',
    'streamer_pip',
    'streamer_split',
  ]) {
    assert.equal(isAutoMotionConflictingTemplate(id), true, `${id} should conflict with AutoMotion`)
    assert.equal(isAutoMotionTemplateEligible({ html_template: id }), false, `${id} should be ineligible`)
  }

  // Landscape & standard templates MUST remain eligible!
  for (const id of [
    '',
    'classic',
    'none',
    'editorial',
    'editorial_landscape',
    'street',
    'cinema',
    'podcast_dark',
    'studio_luxe_16x9',
    'minimal_slate_16x9',
    'obsidian_pro_16x9',
  ]) {
    assert.equal(isAutoMotionConflictingTemplate(id), false, `${id || '<empty>'} must NOT be blocked`)
    assert.equal(isAutoMotionTemplateEligible({ html_template: id }), true, `${id || '<empty>'} must stay eligible`)
  }

  // Backend capability flags take precedence over template heuristic
  assert.equal(isAutoMotionTemplateEligible({ html_template: 'editorial', automotion_eligible: false }), false)
  assert.equal(isAutoMotionTemplateEligible({ html_template: 'editorial' }, undefined, undefined, { eligible: false }), false)
  assert.equal(isAutoMotionTemplateEligible({ html_template: 'depth_billboard', automotion_eligible: true }), true)

  // Verify DOM rendering on OutputVariantCard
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
      '../../analytics/flags': { useFlag: () => true },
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

    const baseJob = {
      job_id: 'job-1',
      draft_id: 'd1',
      title: 'Clip',
      revision: 1,
      status: 'completed',
      percent: 100,
      created_at: '2026-04-01T00:00:00Z',
      result: { width: 1080, height: 1920, duration: 25, warnings: [] },
    }
    const baseVariant = {
      id: 'var-1',
      draft_id: 'd1',
      draft_revision: 1,
      strategy_id: 'tiktok',
      strategy_version: 1,
      branding: { outro_enabled: false, outro_version: '1' },
      status: 'completed',
      render_job_id: 'job-1',
      created_at: '2026-04-01T00:00:00Z',
    }

    const container = win.document.getElementById('root')
    const root = createRoot(container)

    // Conflicting template -> trigger button hidden
    for (const tpl of ['depth_billboard', 'depth_zen', 'gta_wasted', 'meme_setup']) {
      await act(async () => {
        root.render(React.createElement(Card, {
          projectId: 'p1',
          variant: { ...baseVariant, html_template: tpl },
          job: baseJob,
          onRetry: () => {},
          onProduce: () => {},
        }))
      })
      assert.equal(
        win.document.querySelector('[data-testid="automotion-beta-btn"]'),
        null,
        `AutoMotion button must be hidden for conflicting template ${tpl}`,
      )
    }

    // Backend automotion_eligible: false -> trigger button hidden
    await act(async () => {
      root.render(React.createElement(Card, {
        projectId: 'p1',
        variant: { ...baseVariant, html_template: 'editorial', automotion_eligible: false },
        job: baseJob,
        onRetry: () => {},
        onProduce: () => {},
      }))
    })
    assert.equal(win.document.querySelector('[data-testid="automotion-beta-btn"]'), null)

    // 16:9 editorial_landscape & portrait editorial -> trigger button visible
    for (const tpl of ['editorial_landscape', 'editorial', 'studio_luxe_16x9']) {
      await act(async () => {
        root.render(React.createElement(Card, {
          projectId: 'p1',
          variant: { ...baseVariant, html_template: tpl },
          job: baseJob,
          onRetry: () => {},
          onProduce: () => {},
        }))
      })
      assert.ok(
        win.document.querySelector('[data-testid="automotion-beta-btn"]'),
        `AutoMotion button must remain visible for ${tpl}`,
      )
    }

    await act(async () => {
      root.unmount()
    })
  })
})

test('all 21 locale files include the new #1418 workbench export sync keys', () => {
  const localesDir = path.join(srcRoot, 'i18n/locales')
  const files = fs.readdirSync(localesDir).filter(f => f.endsWith('.json')).sort()
  assert.equal(files.length, 21)
  const required = [
    'studio.workbench.outdated_badge',
    'studio.workbench.export_preview_outdated',
    'studio.workbench.rerender_export_preview',
    'studio.workbench.apply_and_export_mp4',
  ]
  for (const file of files) {
    const data = JSON.parse(fs.readFileSync(path.join(localesDir, file), 'utf8'))
    for (const key of required) {
      assert.equal(typeof data[key], 'string', `${file} missing ${key}`)
      assert.ok(data[key].trim().length > 0, `${file} has empty ${key}`)
    }
  }
})
