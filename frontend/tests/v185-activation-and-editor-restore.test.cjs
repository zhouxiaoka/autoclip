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

test('P1-1: LocalVideoPreviewHost routes non-zh locales (en/ru/fr/es/ja/...) to youtube_shorts + source language', async () => {
  const calls = []
  let activeLocale = 'en'

  await withHappyDom(async win => {
    const mod = loadTs(path.join(srcRoot, 'features/home/LocalVideoPreviewHost.tsx'), {
      'react-i18next': { useTranslation: () => ({ t: k => k }) },
      '../../i18n': { getLocale: () => activeLocale, t: k => k },
      '../../ui': { acToast: { error: () => {}, success: () => {} } },
      '../studio/api': {
        studioApi: {
          startLocalPreview: async payload => {
            calls.push(payload)
            return {
              project_id: 'preview-1',
              job_id: 'job-1',
              template_id: payload.template_id,
              fallback_used: false,
              subtitle_mode: 'none',
              duration_sec: 12,
              title: 'clip.mp4',
            }
          },
          get: async () => ({
            jobs: [{ job_id: 'job-1', status: 'completed', percent: 100, result: { duration: 12 } }],
          }),
          video: () => '/video.mp4',
        },
        exportPoster: () => '/poster.jpg',
      },
      '../share/CompletionScreeningModal': { default: () => null },
      '../../analytics/studio': {
        trackStudioLocalPreviewCompleted: () => {},
        trackStudioLocalPreviewSetupClicked: () => {},
        trackStudioLocalPreviewStarted: () => {},
      },
      './LocalVideoPreview.css': {},
    })

    // 1. Verify exported resolver directly across 10 locales
    for (const loc of ['en', 'en-US', 'ru', 'fr', 'es', 'ja', 'pt', 'de', 'id', 'tr']) {
      assert.deepEqual({ ...mod.resolveLocalPreviewDefaults(loc) }, {
        platform: 'youtube_shorts',
        language: 'source',
      }, `locale ${loc} should route to youtube_shorts + source`)
    }
    for (const loc of ['zh', 'zh-CN', 'zh-TW']) {
      assert.deepEqual({ ...mod.resolveLocalPreviewDefaults(loc) }, {
        platform: 'xiaohongshu',
        language: 'source',
      }, `locale ${loc} should route to xiaohongshu + source`)
    }

    // 2. Real hook execution via rendered Harness across ru, fr, zh
    let ctrl = null
    function Harness() {
      ctrl = mod.useLocalVideoPreview({
        templateId: 'editorial',
        templateName: 'Editorial',
        onProjectCreated: () => {},
        onSetupApiKey: () => {},
      })
      return ctrl.renderHost()
    }

    const container = win.document.getElementById('root')
    const root = createRoot(container)
    await act(async () => {
      root.render(React.createElement(Harness))
    })

    for (const [loc, expectedPlatform] of [['ru', 'youtube_shorts'], ['fr', 'youtube_shorts'], ['es', 'youtube_shorts'], ['ja', 'youtube_shorts'], ['zh', 'xiaohongshu']]) {
      activeLocale = loc
      const fakeFile = new win.File(['hello'], `sample-${loc}.mp4`, { type: 'video/mp4' })
      await act(async () => {
        await ctrl.runWithFile(fakeFile, 'welcome_drop')
      })
      const last = calls[calls.length - 1]
      assert.equal(last.platform, expectedPlatform, `rendered hook for ${loc}`)
      assert.equal(last.language, 'source', `rendered hook for ${loc} must send source language`)
    }

    await act(async () => {
      root.unmount()
    })
  })
})

test('P1-2 (#1463): EditorInspector renders working title_enabled, original_audio, and trimSilences controls', async () => {
  await withHappyDom(async win => {
    const patches = []
    let trimClicks = 0
    let undoTrimClicks = 0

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
        Btn: ({ children, onClick, disabled, loading: _loading, variant: _variant, size: _size, ...rest }) =>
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

    const baseDraft = {
      id: 'd1',
      title: 'Test Clip',
      revision: 1,
      aspect: 'portrait',
      layout: 'crop',
      hook: '',
      original_audio: true,
      subtitles: true,
      scenes: [{ id: 's1', label: 'S1', start: 0, end: 12 }],
      packaging: {
        version: 2,
        template: 'editorial',
        title_enabled: true,
        title_lines: ['Hello World'],
        captions_enabled: true,
        cues: [],
      },
    }

    const baseProps = {
      draft: baseDraft,
      patch: changes => patches.push(changes),
      templateEditable: false,
      activeTab: 'frame',
      onTabChange: () => {},
      editableTimeline: true,
      scene: baseDraft.scenes[0],
      currentTime: 1,
      cues: [],
      sourceCues: [],
      onSeekSubtitle: () => {},
      onPlaySubtitle: () => {},
      onShot: () => {},
      framing: { busy: false },
      onAutoFrame: () => {},
      onInstallFraming: () => {},
      silenceTrim: { busy: false, canUndo: true, result: { removed_count: 3, removed_sec: 2.4 } },
      onTrimSilences: () => { trimClicks += 1 },
      onUndoSilenceTrim: () => { undoTrimClicks += 1 },
    }

    const container = win.document.getElementById('root')
    const root = createRoot(container)
    await act(async () => {
      root.render(React.createElement(EditorInspector, baseProps))
    })

    const titleSwitch = win.document.querySelector('[data-testid="inspector-title-enabled-switch"]')
    const audioSwitch = win.document.querySelector('[data-testid="inspector-original-audio-switch"]')
    const trimBtn = win.document.querySelector('[data-testid="inspector-trim-silences-btn"]')
    const undoBtn = win.document.querySelector('[data-testid="inspector-undo-silence-trim-btn"]')

    assert.ok(titleSwitch, 'title_enabled switch must render in EditorInspector')
    assert.ok(audioSwitch, 'original_audio switch must render in EditorInspector')
    assert.ok(trimBtn, 'trimSilences button must render in EditorInspector')
    assert.ok(undoBtn, 'undo silence trim button must render when canUndo is true')

    await act(async () => {
      titleSwitch.click()
      audioSwitch.click()
      trimBtn.click()
      undoBtn.click()
    })

    assert.equal(patches.some(p => p.packaging && p.packaging.title_enabled === false), true)
    assert.equal(patches.some(p => p.original_audio === false), true)
    assert.equal(trimClicks, 1)
    assert.equal(undoTrimClicks, 1)

    await act(async () => {
      root.unmount()
    })
  })
})

test('P1-3: studio_automotion_beta_v1 PostHog flag gates OutputVariantCard trigger and ImportPreferences selector', async () => {
  let flagOn = true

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

    const ImportPreferences = loadTs(path.join(srcRoot, 'features/studio/ImportPreferences.tsx'), {
      'react-i18next': { useTranslation: () => ({ t: k => k }) },
      antd: {
        Select: () => null,
        Switch: () => null,
      },
      '../../i18n': { default: { language: 'en' }, t: k => k },
      '../../ui': {
        acToast: { success: () => {} },
        Row: ({ label, children }) => React.createElement('div', null, label, children),
        Segmented: ({ options }) => React.createElement('div', null, options.map(o => React.createElement('span', { key: o.value }, o.label))),
      },
      '../../analytics/flags': { useFlag: name => (name === 'studio_automotion_beta_v1' ? flagOn : true) },
      '../../services/api': { settingsApi: { getAutoMotion: async () => ({ auto_motion_mode: 'top1' }), setAutoMotion: async m => ({ auto_motion_mode: m }) } },
      './outputLanguages': { useOutputLanguages: () => [{ code: 'en', native_name: 'English' }] },
    }).default

    const cardProps = {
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

    const prefProps = {
      value: { goal: 'auto', language: 'source', duration: null, aspect: null, instruction: '' },
      onChange: () => {},
    }

    const container = win.document.getElementById('root')
    const root = createRoot(container)

    // Flag ON -> both visible
    flagOn = true
    await act(async () => {
      root.render(React.createElement('div', null, React.createElement(Card, cardProps), React.createElement(ImportPreferences, prefProps)))
    })
    assert.ok(win.document.querySelector('[data-testid="automotion-beta-btn"]'), 'AutoMotion button visible when flag is ON')
    assert.ok(win.document.querySelector('[data-testid="automotion-mode-segmented"]'), 'AutoMotion mode selector visible when flag is ON')

    // Flag OFF (remote kill-switch) -> both hidden
    flagOn = false
    await act(async () => {
      root.render(React.createElement('div', null, React.createElement(Card, cardProps), React.createElement(ImportPreferences, prefProps)))
    })
    assert.equal(win.document.querySelector('[data-testid="automotion-beta-btn"]'), null, 'AutoMotion button hidden when kill-switched')
    assert.equal(win.document.querySelector('[data-testid="automotion-mode-segmented"]'), null, 'AutoMotion mode selector hidden when kill-switched')

    await act(async () => {
      root.unmount()
    })
  })
})

test('P1-4: resolveLauncherOutputLanguage matches backend resolve_output_language across domestic, international, mixed, and explicit choices', () => {
  const { resolveLauncherOutputLanguage } = loadTs(
    path.join(srcRoot, 'features/studio/outputLanguageSummary.ts'),
  )
  assert.deepEqual({ ...resolveLauncherOutputLanguage('source', ['tiktok', 'youtube_shorts']) }, { mode: 'source', code: 'source' })
  assert.deepEqual({ ...resolveLauncherOutputLanguage('source', ['douyin', 'xiaohongshu']) }, { mode: 'platform_zh', code: 'zh' })
  assert.deepEqual({ ...resolveLauncherOutputLanguage('source', ['douyin', 'tiktok']) }, { mode: 'mixed', code: 'source' })
  assert.deepEqual({ ...resolveLauncherOutputLanguage('fr', ['douyin', 'xiaohongshu']) }, { mode: 'explicit', code: 'fr' })
  assert.deepEqual({ ...resolveLauncherOutputLanguage('en', ['youtube_shorts']) }, { mode: 'explicit', code: 'en' })
})

test('all 21 UI locale files include the new v1.8.5 keys', () => {
  const localesDir = path.join(srcRoot, 'i18n/locales')
  const files = fs.readdirSync(localesDir).filter(f => f.endsWith('.json')).sort()
  assert.equal(files.length, 21)
  const required = [
    '显示画面标题',
    'studio.launcher.output_language_pill',
    'studio.launcher.output_language_title',
    'studio.launcher.output_language_hint',
    'studio.launcher.output_language_source',
    'studio.launcher.output_language_platform_zh',
    'studio.launcher.output_language_mixed',
  ]
  for (const file of files) {
    const data = JSON.parse(fs.readFileSync(path.join(localesDir, file), 'utf8'))
    for (const key of required) {
      assert.equal(typeof data[key], 'string', `${file} missing ${key}`)
      assert.ok(data[key].trim().length > 0, `${file} empty ${key}`)
    }
  }
})
