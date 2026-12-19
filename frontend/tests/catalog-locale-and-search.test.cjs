const test = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const { loadTs } = require('./load-ts.cjs')

const src = path.join(__dirname, '..', 'src')

test('fetchTemplateCatalog invalidates cache when UI locale switches', async () => {
  let currentLocale = 'zh'
  const requestedLocales = []

  const mod = loadTs(path.join(src, 'features/studio/templateCatalogClient.ts'), {
    '../../i18n': { getLocale: () => currentLocale },
    '../../utils/apiConfig': {
      buildApiUrl: (p) => `http://127.0.0.1:8000/api/v1${p}`,
      isApiReady: () => true,
      waitForApiReady: async () => {},
    },
    './editingStyle': { HTML_TEMPLATE_CHOICES: ['editorial'] },
    __globals: {
      fetch: async (url) => {
        const parsed = new URL(url)
        requestedLocales.push(parsed.searchParams.get('locale'))
        return {
          ok: true,
          status: 200,
          json: async () => ({
            templates: [
              {
                id: 'editorial',
                name: { zh: '社论', en: 'Editorial' },
                desc: { zh: '中文', en: 'English' },
                tags: [],
                category: 'knowledge',
                order: 10,
                version: '1.0.0',
                source: 'remote',
                installed: true,
                removable: false,
                update_available: false,
                latest_version: '1.0.0',
                poster_url: null,
                preview_mp4_url: null,
                preview_webm_url: null,
              },
            ],
          }),
        }
      },
    },
  })

  mod.resetTemplateCatalogForTests()
  await mod.fetchTemplateCatalog()
  await mod.fetchTemplateCatalog()
  assert.deepEqual(requestedLocales, ['zh'])

  // Switch UI locale -> must re-fetch with new locale
  currentLocale = 'en'
  await mod.fetchTemplateCatalog()
  await mod.fetchTemplateCatalog()
  assert.deepEqual(requestedLocales, ['zh', 'en'])
})

test('StylesLibraryPage pre-indexes searchBlob once per items/locale change', () => {
  const pageSrc = fs.readFileSync(path.join(src, 'pages/StylesLibraryPage.tsx'), 'utf8')
  assert.match(pageSrc, /function buildSearchBlob\(/)
  assert.match(pageSrc, /const searchIndex = useMemo\(/)
  assert.match(pageSrc, /searchIndex\.get\(item\.id\)/)
})
