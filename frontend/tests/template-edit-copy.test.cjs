const { test } = require('node:test')
const assert = require('node:assert/strict')
const path = require('node:path')
const { loadTs } = require('./load-ts.cjs')

const studio = path.join(__dirname, '../src/features/studio')
test('edit copy posts the selected source and reports unavailable documents', async () => {
  const requests = []
  const api = loadTs('templateCatalogClient.ts', {
    '../../i18n': { getLocale: () => 'en' },
    '../../utils/apiConfig': { buildApiUrl: value => value },
    './editingStyle': { HTML_TEMPLATE_CHOICES: [] },
    __globals: { fetch: async (url, options) => {
      requests.push([url, options.method])
      return requests.length === 1
        ? { ok: true, json: async () => ({ job_id: 'copy' }) }
        : { ok: false, json: async () => ({ detail: 'unsupported' }) }
    } },
  }, studio)
  assert.equal((await api.editTemplateCopy('local')).job_id, 'copy')
  assert.deepEqual(requests[0], ['/studio/templates/local/edit-copy', 'POST'])
  await assert.rejects(api.editTemplateCopy('old'), /unsupported/)
})

test('the clone dialog offers only editable sources and opens a copy without starting inference', async () => {
  const ids = []
  const updates = []
  const jsx = (type, props) => ({ type, props })
  const modal = loadTs('TemplateCloneModal.tsx', {
    react: {
      useState: initial => [initial, value => updates.push(value)],
      useEffect() {}, useRef: current => ({ current }),
    },
    'react/jsx-runtime': { jsx, jsxs: jsx, Fragment: 'fragment' },
    '../../ui': { Dialog: 'dialog' },
    '../../i18n': { t: key => key, getLocale: () => 'en' },
    '../../analytics/studio': {},
    './TemplateCloneModal.css': {},
    './templateCatalogClient': {
      resolveTemplateAssetUrl: () => null,
      resolveLocalizedCopy: name => name.en,
      useTemplateCatalog: () => ({ installed: [
        { id: 'old', name: { en: 'Old' } },
        { id: 'teal', editable: true, name: { en: 'Teal' } },
      ] }),
      editTemplateCopy: async id => { ids.push(id); return { job_id: 'editing', status: 'running' } },
    },
  }, studio).default
  const tree = modal({ open: true })
  const nodes = value => Array.isArray(value) ? value.flatMap(nodes)
    : value?.props ? [value, ...nodes(value.props.children)] : []
  const all = nodes(tree)
  assert.deepEqual(all.filter(n => n.type === 'option').map(n => n.props.value), ['teal'])
  all.find(n => n.type === 'button' && n.props.children === 'editing_style.clone.edit_copy').props.onClick()
  await new Promise(resolve => setImmediate(resolve))
  assert.deepEqual(ids, ['teal'])
  assert(updates.some(update => update?.job_id === 'editing'))
})
