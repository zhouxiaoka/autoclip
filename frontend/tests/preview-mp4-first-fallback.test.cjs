const { test } = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const { loadTs } = require('./load-ts.cjs')

const utilsPath = path.join(__dirname, '../src/features/studio/editingStyleCatalogUtils.ts')
const pickerPath = path.join(__dirname, '../src/features/studio/EditingStylePicker.tsx')

function loadUtils() {
  return loadTs(utilsPath, {
    react: { useEffect: () => {}, useState: init => [init, () => {}] },
    '../../i18n': { t: text => text },
    './editingStyle': { isBuiltinTemplate: () => false },
    './templateCatalogClient': { resolveLocalizedCopy: (_v, _l, fb) => fb },
  })
}

function makeFakeVideo(canPlayVp9 = 'probably') {
  const attrs = {}
  return {
    src: '',
    preload: '',
    muted: false,
    dataset: {},
    loadCount: 0,
    canPlayType(type) {
      return type.includes('vp9') ? canPlayVp9 : 'probably'
    },
    getAttribute(k) {
      return attrs[k] ?? null
    },
    setAttribute(k, v) {
      attrs[k] = v
    },
    load() {
      this.loadCount += 1
    },
  }
}

test('previewUrl prefers H.264 MP4 even when Windows WebView2 advertises VP9 WebM support', () => {
  const { previewUrl } = loadUtils()
  const winWebView2 = makeFakeVideo('probably')
  const macWebKit = makeFakeVideo('')
  const urls = {
    mp4: '/api/v1/studio/templates/streamer_split/assets/preview.mp4',
    webm: '/api/v1/studio/templates/streamer_split/assets/preview.webm',
  }

  assert.equal(previewUrl(winWebView2, urls), urls.mp4)
  assert.equal(previewUrl(macWebKit, urls), urls.mp4)
  assert.equal(previewUrl(winWebView2, { mp4: '', webm: urls.webm }), urls.webm)
})

test('fallbackPreviewUrl and tryFallbackPreview switch once from MP4 to WebM without looping', () => {
  const { previewUrl, fallbackPreviewUrl, assignPreview, tryFallbackPreview } = loadUtils()
  const node = makeFakeVideo('probably')
  const urls = {
    mp4: '/api/v1/studio/templates/meme_setup/assets/preview.mp4',
    webm: '/api/v1/studio/templates/meme_setup/assets/preview.webm',
  }

  const primary = previewUrl(node, urls)
  const fallback = fallbackPreviewUrl(primary, urls)
  assert.equal(primary, urls.mp4)
  assert.equal(fallback, urls.webm)

  assignPreview(node, primary, fallback)
  assert.equal(node.src, urls.mp4)
  assert.equal(node.dataset.fallbackSrc, urls.webm)

  // First failure falls back to alternate format and triggers load()
  assert.equal(tryFallbackPreview(node), true)
  assert.equal(node.src, urls.webm)
  assert.equal(node.dataset.fallbackTried, '1')
  assert.equal(node.loadCount, 1)

  // Second failure must not loop
  assert.equal(tryFallbackPreview(node), false)
  assert.equal(node.loadCount, 1)

  // Identical or missing alternate URL returns no fallback
  assert.equal(fallbackPreviewUrl(urls.mp4, { mp4: urls.mp4, webm: urls.mp4 }), '')
  assert.equal(fallbackPreviewUrl(urls.mp4, { mp4: urls.mp4, webm: '' }), '')
})

test('classifyPreviewError separates network stalls and ignores MEDIA_ERR_ABORTED', () => {
  const { classifyPreviewError } = loadUtils()
  assert.equal(classifyPreviewError(1), null)
  assert.equal(classifyPreviewError(2), 'stalled')
  assert.equal(classifyPreviewError(3), 'decode')
  assert.equal(classifyPreviewError(4), 'unsupported')
  assert.equal(classifyPreviewError(undefined), 'decode')
})

test('EditingStylePicker wires one-shot fallback and error classification in both play().catch and onError', () => {
  const src = fs.readFileSync(pickerPath, 'utf8')
  assert.ok(src.includes('fallbackPreviewUrl(src, urls)'))
  assert.ok(src.includes('tryFallbackPreview(node)'))
  assert.ok(src.includes('classifyPreviewError(node.error?.code)'))
})
