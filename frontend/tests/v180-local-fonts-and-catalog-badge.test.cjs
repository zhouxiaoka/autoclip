const { test } = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const ts = require('typescript')
const { runInSandbox } = require('./vm-sandbox.cjs')

const root = path.resolve(__dirname, '..')
const src = path.join(root, 'src')

test('local Instrument Serif @font-face is bundled with OFL license and zero Google Fonts external URLs', () => {
  const indexCss = fs.readFileSync(path.join(src, 'index.css'), 'utf8')
  assert.doesNotMatch(indexCss, /fonts\.googleapis\.com|fonts\.gstatic\.com/i)
  assert.match(indexCss, /@font-face[\s\S]*font-family:\s*'Instrument Serif'[\s\S]*font-style:\s*normal[\s\S]*InstrumentSerif-Regular\.ttf/)
  assert.match(indexCss, /@font-face[\s\S]*font-family:\s*'Instrument Serif'[\s\S]*font-style:\s*italic[\s\S]*InstrumentSerif-Italic\.ttf/)
  assert.ok(fs.existsSync(path.join(src, 'assets/fonts/InstrumentSerif-Regular.ttf')))
  assert.ok(fs.existsSync(path.join(src, 'assets/fonts/InstrumentSerif-Italic.ttf')))
  assert.ok(fs.existsSync(path.join(src, 'assets/fonts/InstrumentSerif-OFL.txt')))
})

test('templateCatalogClient waits 15s for desktop cold start, retries and syncs 377 templates, and hides premature 5 badge', async () => {
  const clientPath = path.join(src, 'features/studio/templateCatalogClient.ts')
  const { outputText } = ts.transpileModule(fs.readFileSync(clientPath, 'utf8'), {
    compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2020 },
    fileName: clientPath,
  })

  let ready = false
  let waitCalls = []
  let waitResolver = null
  const fetchCalls = []
  const fiveBuiltins = ['editorial', 'street', 'news', 'cinema', 'classic'].map((id, i) => ({
    id,
    name: { zh: id, en: id },
    desc: { zh: '', en: '' },
    tags: [],
    category: 'general',
    order: i,
    version: '1.0.0',
    source: 'builtin',
    installed: true,
    removable: false,
    update_available: false,
    latest_version: '1.0.0',
    poster_url: null,
    preview_mp4_url: null,
    preview_webm_url: null,
  }))
  const synced377 = [
    ...fiveBuiltins,
    ...Array.from({ length: 372 }, (_, i) => ({
      ...fiveBuiltins[0],
      id: `cloud_tpl_${i}`,
      source: 'remote',
      installed: false,
    })),
  ]

  const fakeFetch = async (url, init) => {
    fetchCalls.push({ url, method: init?.method || 'GET' })
    if (String(url).includes('/studio/templates/sync')) {
      return { ok: true, json: async () => ({ templates: synced377 }) }
    }
    return { ok: true, json: async () => ({ templates: fiveBuiltins }) }
  }

  const exports = {}
  runInSandbox(outputText, {
    exports,
    require: (id) => {
      if (id === 'react') return require('react')
      if (id === '../../i18n') return { getLocale: () => 'zh' }
      if (id === '../../services/apiToken') return { apiTokenHeaders: () => ({}) }
      if (id === './editingStyle') return { HTML_TEMPLATE_CHOICES: ['editorial', 'street', 'news', 'cinema', 'classic'] }
      if (id === '../../utils/apiConfig') {
        return {
          buildApiUrl: p => `http://127.0.0.1:8000/api/v1${p}`,
          isApiReady: () => ready,
          waitForApiReady: (ms) => {
            waitCalls.push(ms)
            return new Promise(resolve => { waitResolver = () => { ready = true; resolve() } })
          },
        }
      }
      throw new Error(`unexpected import ${id}`)
    },
    window: { __TAURI_INTERNALS__: {} },
    fetch: fakeFetch,
    Promise,
    Set,
    setTimeout,
    clearTimeout,
  })

  // Before sync settles, shouldShowStylesNavCount hides the misleading "5" badge.
  assert.equal(exports.DEFAULT_CATALOG_API_WAIT_MS, 15000)
  assert.equal(exports.shouldShowStylesNavCount(fiveBuiltins, false), false)
  assert.equal(exports.shouldShowStylesNavCount(fiveBuiltins, true), false)
  const sixBuiltins = [...fiveBuiltins, { id: 'editorial_landscape', source: 'builtin', installed: true }]
  assert.equal(exports.shouldShowStylesNavCount(sixBuiltins, false), false)
  assert.equal(exports.shouldShowStylesNavCount(sixBuiltins, true), false)
  assert.equal(exports.shouldShowStylesNavCount(synced377, false), true)
  assert.equal(exports.shouldShowStylesNavCount(synced377, true), true)

  // Start cold-start fetch while sidecar is still booting (>1.5s).
  const pending = exports.fetchTemplateCatalog()
  assert.equal(waitCalls[0], 15000, 'desktop cold-start must wait up to 15000ms instead of 1500ms')
  assert.equal(fetchCalls.length, 0, 'must not fire /studio/templates before sidecar is ready')

  // Sidecar finishes booting -> /studio/templates returns 5 built-ins -> triggers silent sync -> 377 templates.
  waitResolver()
  await pending
  // Let the chained silent sync microtask settle.
  await new Promise(resolve => setTimeout(resolve, 20))
  assert.ok(fetchCalls.some(c => c.url.includes('/studio/templates?locale=zh')))
  assert.ok(fetchCalls.some(c => c.url.includes('/studio/templates/sync?force=true')))

  const headerSrc = fs.readFileSync(path.join(src, 'components/Header.tsx'), 'utf8')
  assert.match(headerSrc, /shouldShowStylesNavCount/)
})
