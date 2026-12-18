const test = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const { loadTs } = require('./load-ts.cjs')

const SHARE_DIR = path.join(__dirname, '..', 'src', 'features', 'share')

test('shareApi pure helpers produce deterministic monochrome outputs', () => {
  const mod = loadTs(path.join(SHARE_DIR, 'shareApi.ts'), {
    '../../utils/apiConfig': { apiConfigManager: { getBaseUrl: () => 'http://127.0.0.1:8000/api/v1' } },
    '../../services/apiToken': { apiTokenHeaders: () => ({}) },
  })

  // formatTimecode
  assert.equal(mod.formatTimecode(0), '00:00')
  assert.equal(mod.formatTimecode(65), '01:05')
  assert.equal(mod.formatTimecode(3661), '01:01:01')
  assert.equal(mod.formatTimecode(-5), '00:00')
  assert.equal(mod.formatTimecode(Number.NaN), '00:00')

  // buildCommentToolNote
  const zhNote = mod.buildCommentToolNote('zh')
  assert.match(zhNote, /AutoClip/)
  assert.match(zhNote, /开源/)
  const enNote = mod.buildCommentToolNote('en')
  assert.match(enNote, /AutoClip/)
  assert.match(enNote, /open-source/i)

  // buildFallbackMicroQrSvg
  const qr = mod.buildFallbackMicroQrSvg('autoclip://style/clean_editorial')
  assert.match(qr, /^<svg\b/)
  assert.match(qr, /#141413/)
  assert.doesNotMatch(qr, /linearGradient|rainbow|#ff00/i)

  // buildMonochromeWaveformBars
  const barsA = mod.buildMonochromeWaveformBars('clip-1', 40)
  const barsB = mod.buildMonochromeWaveformBars('clip-1', 40)
  assert.equal(barsA.length, 40)
  assert.deepEqual(barsA, barsB)
  for (const h of barsA) {
    assert.ok(h >= 0.15 && h <= 1.0, `bar height ${h} out of range`)
  }

  // encodeWrappedFallbackUrl + buildLocalFallbackWrapped
  const wrapped = mod.buildLocalFallbackWrapped(12, 4, [
    { id: 'clean_editorial', name: 'Clean Editorial', count: 5 },
  ])
  assert.equal(wrapped.total_clips, 12)
  assert.equal(wrapped.total_projects, 4)
  assert.equal(wrapped.heatmap_90d.length, 90)
  assert.ok(wrapped.saved_hours > 0)
  const shareUrl = mod.encodeWrappedFallbackUrl({
    y: wrapped.year,
    c: wrapped.total_clips,
    p: wrapped.total_projects,
    h: wrapped.saved_hours,
    s: ['clean_editorial'],
  })
  assert.ok(shareUrl.includes('autoclip'))
})

test('parseShareDeepLink parses valid style/wrapped links and rejects unsafe IDs', () => {
  const mod = loadTs(path.join(SHARE_DIR, 'deepLinkShareWatch.ts'), {
    '../../i18n': { t: (k) => k },
    '../../ui': { acToast: { success: () => {}, error: () => {} } },
    '../studio/templateMemory': { writeRememberedTemplate: () => {} },
    './shareApi': { ensureStyleTemplate: async () => ({ id: 'ok', name: 'OK' }) },
  })

  assert.deepEqual({ ...mod.parseShareDeepLink('autoclip://style/editorial_v1') }, {
    kind: 'style',
    templateId: 'editorial_v1',
  })
  assert.deepEqual({ ...mod.parseShareDeepLink('autoclip://style/minimal-doc?ref=clip_card') }, {
    kind: 'style',
    templateId: 'minimal-doc',
  })
  assert.deepEqual({ ...mod.parseShareDeepLink('autoclip://wrapped') }, {
    kind: 'wrapped',
  })
  assert.deepEqual({ ...mod.parseShareDeepLink('https://autoclip.app/?deeplink_style=clean_editorial') }, {
    kind: 'style',
    templateId: 'clean_editorial',
  })
  assert.deepEqual({ ...mod.parseShareDeepLink('https://autoclip.app/#/?deeplink_wrapped=1') }, {
    kind: 'wrapped',
  })

  // Unsafe / malformed links must return null
  assert.equal(mod.parseShareDeepLink('autoclip://style/../etc/passwd'), null)
  assert.equal(mod.parseShareDeepLink('autoclip://style/<script>alert(1)</script>'), null)
  assert.equal(mod.parseShareDeepLink('https://example.com/unrelated'), null)
  assert.equal(mod.parseShareDeepLink(''), null)
})

test('V4 quiet-luxury CSS enforces monochrome palette without rainbow gradients', () => {
  const css = fs.readFileSync(path.join(SHARE_DIR, 'quietLuxuryShare.css'), 'utf-8')
  assert.match(css, /\.ac-dialog\.v4-share-dialog/)
  assert.match(css, /#FAF9F6/i)
  assert.match(css, /#141413/i)
  assert.doesNotMatch(css, /linear-gradient|conic-gradient|radial-gradient/i)
})

test('all 21 locale files define every share.v4.* key used in frontend/src', () => {
  const srcRoot = path.join(__dirname, '..', 'src')
  const usedKeys = new Set()
  const walk = (dir) => {
    for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
      const full = path.join(dir, entry.name)
      if (entry.isDirectory()) walk(full)
      else if (/\.(ts|tsx)$/.test(entry.name)) {
        const text = fs.readFileSync(full, 'utf-8')
        for (const m of text.matchAll(/share\.v4\.[a-z0-9_]+/g)) {
          usedKeys.add(m[0])
        }
      }
    }
  }
  walk(srcRoot)
  assert.ok(usedKeys.size >= 50, `Expected >= 50 share.v4 keys, found ${usedKeys.size}`)

  const localesDir = path.join(srcRoot, 'i18n', 'locales')
  const localeFiles = fs.readdirSync(localesDir).filter((f) => f.endsWith('.json'))
  assert.equal(localeFiles.length, 21)

  for (const file of localeFiles) {
    const dict = JSON.parse(fs.readFileSync(path.join(localesDir, file), 'utf-8'))
    for (const key of usedKeys) {
      assert.ok(
        typeof dict[key] === 'string' && dict[key].length > 0,
        `Missing or empty key "${key}" in ${file}`,
      )
    }
  }
})
