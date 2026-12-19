const test = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')

const src = path.join(__dirname, '..', 'src')

test('ZeroKeyTrialBar and CompletionScreeningModal wire 15s demo trial & setup CTA', () => {
  const barSrc = fs.readFileSync(path.join(src, 'features/home/ZeroKeyTrialBar.tsx'), 'utf8')
  const modalSrc = fs.readFileSync(path.join(src, 'features/share/CompletionScreeningModal.tsx'), 'utf8')
  const homeSrc = fs.readFileSync(path.join(src, 'pages/HomePage.tsx'), 'utf8')
  const studioTs = fs.readFileSync(path.join(src, 'analytics/studio.ts'), 'utf8')

  assert.match(homeSrc, /<ZeroKeyTrialBar/)
  assert.match(barSrc, /studioApi\.startTrialClip/)
  assert.match(barSrc, /<CompletionScreeningModal/)
  assert.match(barSrc, /isTrialClip/)
  assert.match(modalSrc, /trial-screening-convert-bar/)
  assert.match(modalSrc, /trial_clip\.screening_convert_prompt/)
  assert.match(modalSrc, /trial_clip\.screening_convert_cta/)
  assert.match(studioTs, /export function trackStudioTrialClipStarted/)
  assert.match(studioTs, /export function trackStudioTrialClipCompleted/)
  assert.match(studioTs, /export function trackStudioTrialClipSetupClicked/)
})

test('ZeroKeyTrialBar CSS enforces quiet-luxury monochrome palette', () => {
  const css = fs.readFileSync(path.join(src, 'features/home/ZeroKeyTrialBar.css'), 'utf8')
  assert.match(css, /#faf9f6/i)
  assert.match(css, /#141413/i)
  assert.doesNotMatch(css, /linear-gradient|conic-gradient|radial-gradient|text-transform:\s*uppercase/i)
})

test('All 21 UI locales define all 7 trial_clip.* keys with intact placeholders', () => {
  const localesDir = path.join(src, 'i18n/locales')
  const files = fs.readdirSync(localesDir).filter(f => f.endsWith('.json'))
  assert.equal(files.length, 21)
  const requiredKeys = [
    'trial_clip.home_prompt',
    'trial_clip.cta_with_style',
    'trial_clip.rendering_progress',
    'trial_clip.screening_headline',
    'trial_clip.screening_convert_prompt',
    'trial_clip.screening_convert_cta',
    'trial_clip.failed',
    'trial_clip.timeout',
  ]
  for (const file of files) {
    const dict = JSON.parse(fs.readFileSync(path.join(localesDir, file), 'utf8'))
    for (const key of requiredKeys) {
      assert.ok(typeof dict[key] === 'string' && dict[key].trim().length > 0, `${file} missing ${key}`)
    }
    assert.match(dict['trial_clip.cta_with_style'], /\{\{style\}\}/)
    assert.match(dict['trial_clip.rendering_progress'], /\{\{percent\}\}/)
    assert.match(dict['trial_clip.screening_headline'], /\{\{seconds\}\}/)
  }
})
