const test = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')

const src = path.join(__dirname, '..', 'src')

test('Scheme A own-video local preview wires FirstRunSetup, CreativeImport, and Screening Room cleanly', () => {
  const setupSrc = fs.readFileSync(path.join(src, 'features/settings/FirstRunSetup.tsx'), 'utf8')
  const importSrc = fs.readFileSync(path.join(src, 'features/studio/CreativeImport.tsx'), 'utf8')
  const hostSrc = fs.readFileSync(path.join(src, 'features/home/LocalVideoPreviewHost.tsx'), 'utf8')
  const modalSrc = fs.readFileSync(path.join(src, 'features/share/CompletionScreeningModal.tsx'), 'utf8')
  const homeSrc = fs.readFileSync(path.join(src, 'pages/HomePage.tsx'), 'utf8')
  const studioTs = fs.readFileSync(path.join(src, 'analytics/studio.ts'), 'utf8')

  assert.match(setupSrc, /setup-try-local-preview-btn/)
  assert.match(setupSrc, /local_preview\.setup_modal_cta/)
  assert.match(setupSrc, /v4-setup-foot-stack/)
  assert.match(setupSrc, /v4-setup-foot-cta/)
  assert.match(setupSrc, /v4-setup-preview-row/)
  assert.match(importSrc, /import-blocked-preview-card/)
  assert.match(importSrc, /local_preview\.blocked_card_cta/)
  assert.match(hostSrc, /studioApi\.startLocalPreview/)
  assert.match(modalSrc, /local-preview-no-subtitle-note/)
  assert.match(modalSrc, /local-preview-convert-bar/)
  assert.match(modalSrc, /videoWidth > e\.currentTarget\.videoHeight/)
  assert.match(modalSrc, /v4-optical-frame__video--landscape/)
  assert.match(homeSrc, /useLocalVideoPreview/)
  assert.doesNotMatch(homeSrc, /ZeroKeyTrialBar/)
  assert.match(studioTs, /export function trackStudioLocalPreviewStarted/)
  assert.match(studioTs, /export function trackStudioLocalPreviewCompleted/)
  assert.match(studioTs, /export function trackStudioLocalPreviewSetupClicked/)
})

test('studioApi.startLocalPreview sends multipart/form-data headers to avoid shared JSON default 422', () => {
  const apiSrc = fs.readFileSync(path.join(src, 'features/studio/api.ts'), 'utf8')
  const startIdx = apiSrc.indexOf('startLocalPreview:')
  assert.ok(startIdx > 0, 'startLocalPreview method must exist')
  const block = apiSrc.slice(startIdx)
  assert.match(block, /new FormData\(\)/)
  assert.match(block, /body\.append\('file'/)
  assert.match(block, /headers:\s*\{\s*'Content-Type':\s*'multipart\/form-data'\s*\}/)
})

test('LocalVideoPreview CSS enforces quiet-luxury monochrome palette and non-wrapping primary CTA', () => {
  const css = fs.readFileSync(path.join(src, 'features/home/LocalVideoPreview.css'), 'utf8')
  assert.match(css, /#faf9f6/i)
  assert.match(css, /#141413/i)
  assert.match(css, /\.v4-setup-foot-cta\s*\{[^}]*white-space:\s*nowrap/s)
  assert.match(css, /\.v4-setup-foot-cta\s*\{[^}]*flex-shrink:\s*0/s)
  assert.doesNotMatch(css, /linear-gradient|conic-gradient|radial-gradient|text-transform:\s*uppercase/i)
})

test('All 21 UI locales define all 12 local_preview.* keys with intact placeholders', () => {
  const localesDir = path.join(src, 'i18n/locales')
  const files = fs.readdirSync(localesDir).filter(f => f.endsWith('.json'))
  assert.equal(files.length, 21)
  const requiredKeys = [
    'local_preview.setup_modal_cta',
    'local_preview.blocked_card_prompt',
    'local_preview.blocked_card_cta',
    'local_preview.setup_key_secondary',
    'local_preview.rendering_progress',
    'local_preview.retry_pick_video',
    'local_preview.screening_headline',
    'local_preview.no_subtitle_note',
    'local_preview.screening_convert_prompt',
    'local_preview.screening_convert_cta',
    'local_preview.failed',
    'local_preview.timeout',
  ]
  for (const file of files) {
    const dict = JSON.parse(fs.readFileSync(path.join(localesDir, file), 'utf8'))
    for (const key of requiredKeys) {
      assert.ok(typeof dict[key] === 'string' && dict[key].trim().length > 0, `${file} missing ${key}`)
    }
    assert.match(dict['local_preview.blocked_card_cta'], /\{\{style\}\}/)
    assert.match(dict['local_preview.rendering_progress'], /\{\{percent\}\}/)
    assert.match(dict['local_preview.screening_headline'], /\{\{seconds\}\}/)
  }
})
