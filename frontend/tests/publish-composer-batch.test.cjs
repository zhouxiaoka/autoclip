const test = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const { loadTs } = require('./load-ts.cjs')

const root = path.resolve(__dirname, '..')
const src = (...parts) => path.join(root, 'src', ...parts)

test('validatePublishDraft enforces Fail-Closed private allowlist and scheduling windows', () => {
  const { validatePublishDraft, FALLBACK_CAPABILITIES } = loadTs(src('publish/publishCapabilities.ts'), {})
  const nowMs = Date.parse('2026-12-13T10:00:00Z')

  // Private + X/Instagram -> blocked with exact platform list
  const resPrivate = validatePublishDraft({
    platforms: ['youtube', 'x', 'instagram'],
    visibility: 'private',
    when: 'now',
    capabilities: FALLBACK_CAPABILITIES,
    nowMs,
  })
  assert.equal(resPrivate.ok, false)
  assert.deepEqual(Array.from(resPrivate.privacyBlockedPlatforms), ['x', 'instagram'])

  // Private + YouTube/TikTok/Bilibili -> allowed (TikTok Zernio requires consent)
  const resAllowed = validatePublishDraft({
    platforms: ['youtube', 'bilibili'],
    visibility: 'private',
    when: 'now',
    capabilities: FALLBACK_CAPABILITIES,
    nowMs,
  })
  assert.equal(resAllowed.ok, true)
  assert.deepEqual(Array.from(resAllowed.privacyBlockedPlatforms), [])

  // Bilibili schedule < 2h -> scheduleTooSoonPlatforms
  const resSoon = validatePublishDraft({
    platforms: ['bilibili'],
    visibility: 'private',
    when: 'later',
    scheduledAt: '2026-12-13T10:30:00Z',
    capabilities: FALLBACK_CAPABILITIES,
    nowMs,
  })
  assert.equal(resSoon.ok, false)
  assert.equal(resSoon.scheduleTooSoonPlatforms.length, 1)
  assert.equal(resSoon.scheduleTooSoonPlatforms[0].platform, 'bilibili')

  // Zernio schedule > 7d -> scheduleTooFarPlatforms
  const resFar = validatePublishDraft({
    platforms: ['youtube'],
    visibility: 'public',
    when: 'later',
    scheduledAt: '2026-12-25T10:00:00Z',
    zernioPlatforms: ['youtube'],
    capabilities: FALLBACK_CAPABILITIES,
    nowMs,
  })
  assert.equal(resFar.ok, false)
  assert.equal(resFar.scheduleTooFarPlatforms.length, 1)
  assert.equal(resFar.scheduleTooFarPlatforms[0].platform, 'youtube')

  // Direct Bluesky schedule -> scheduleUnsupportedPlatforms
  const resBsky = validatePublishDraft({
    platforms: ['bluesky'],
    visibility: 'public',
    when: 'later',
    scheduledAt: '2026-12-14T10:00:00Z',
    bskyConfigured: true,
    capabilities: FALLBACK_CAPABILITIES,
    nowMs,
  })
  assert.equal(resBsky.ok, false)
  assert.deepEqual(Array.from(resBsky.scheduleUnsupportedPlatforms), ['bluesky'])

  // Zernio TikTok without consent -> missingTiktokConsent
  const resConsent = validatePublishDraft({
    platforms: ['tiktok'],
    visibility: 'private',
    when: 'now',
    zernioPlatforms: ['tiktok'],
    tiktokConsent: false,
    capabilities: FALLBACK_CAPABILITIES,
    nowMs,
  })
  assert.equal(resConsent.ok, false)
  assert.equal(resConsent.needsTiktokConsent, true)
  assert.equal(resConsent.missingTiktokConsent, true)
})

test('StudioPublishPreview, PublishClipPage, and StudioResults wire unified 55/45 composer and BatchScheduleDrawer', () => {
  const previewSrc = fs.readFileSync(src('features/studio/StudioPublishPreview.tsx'), 'utf8')
  const clipPageSrc = fs.readFileSync(src('pages/PublishClipPage.tsx'), 'utf8')
  const resultsSrc = fs.readFileSync(src('features/studio/StudioResults.tsx'), 'utf8')
  const batchSrc = fs.readFileSync(src('features/publish/BatchScheduleDrawer.tsx'), 'utf8')

  assert.ok(previewSrc.includes('studio-publish-grid--split'))
  assert.ok(previewSrc.includes('studio-composer-left-card'))
  assert.ok(previewSrc.includes('studio-publish-panel--sticky'))
  assert.ok(previewSrc.includes('publish.composer.page_title'))
  assert.ok(previewSrc.includes('publish.composer.reuse_rendered_hint'))
  assert.ok(previewSrc.includes('handleDomesticLaunch'))

  assert.ok(clipPageSrc.includes('validatePublishDraft'))
  assert.ok(clipPageSrc.includes('publish.composer.remove_unsupported'))
  assert.ok(clipPageSrc.includes('publish.composer.switch_public'))
  assert.ok(clipPageSrc.includes('connectors.removePlatforms'))
  assert.ok(clipPageSrc.includes('studio-composer-domestic-grid'))

  assert.ok(resultsSrc.includes('BatchScheduleDrawer'))
  assert.ok(resultsSrc.includes('publish.batch.open_btn'))

  assert.ok(batchSrc.includes('publishRecordsApi.batchSchedule'))
  assert.ok(batchSrc.includes('publishRecordsApi.batchScheduleStatus'))
})

test('all 21 locales define publish.composer.* and publish.batch.* keys with valid placeholders', () => {
  const localesDir = src('i18n/locales')
  const files = fs.readdirSync(localesDir).filter((f) => f.endsWith('.json'))
  assert.equal(files.length, 21)
  for (const file of files) {
    const data = JSON.parse(fs.readFileSync(path.join(localesDir, file), 'utf8'))
    assert.ok(data['publish.composer.view_calendar'], `${file} missing view_calendar`)
    assert.ok(data['publish.composer.private_blocked']?.includes('{{platforms}}'), `${file} private_blocked placeholder`)
    assert.ok(data['publish.batch.subtitle']?.includes('{{count}}'), `${file} batch subtitle placeholder`)
    assert.ok(data['publish.batch.progress']?.includes('{{done}}') && data['publish.batch.progress']?.includes('{{total}}'), `${file} batch progress placeholders`)
  }
})
