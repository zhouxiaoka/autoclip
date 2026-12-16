const test = require('node:test')
const assert = require('node:assert/strict')
const path = require('node:path')
const { loadTs } = require('./load-ts.cjs')

test('AUTOCLIP-FRONTEND-Z: formatDateTime safely handles non-string, invalid, and nullish values', () => {
  const drawerPath = path.join(__dirname, '..', 'src', 'features', 'publish', 'PublishDetailDrawer.tsx')
  const { formatDateTime } = loadTs(drawerPath, {
    react: { useState: () => [null, () => {}] },
    'react-i18next': { useTranslation: () => ({ t: (k) => k }) },
    '../../publish/uploadPost': { platformLabel: (p) => p },
    '../studio/api': { studioApi: {} },
    '../../utils/externalLinks': { openExternalLink: () => {} },
  })

  assert.equal(formatDateTime(null), '—')
  assert.equal(formatDateTime(undefined), '—')
  assert.equal(formatDateTime(''), '—')
  assert.match(formatDateTime('2026-12-16T09:30:00Z'), /^\d{4}-\d{2}-\d{2} \d{2}:\d{2}$/)
  assert.match(formatDateTime(1765877400000), /^\d{4}-\d{2}-\d{2} \d{2}:\d{2}$/)
  assert.equal(formatDateTime('not-a-date-string-value'), 'not-a-date-strin')
  assert.equal(formatDateTime(Number.NaN), 'NaN')
  assert.equal(formatDateTime({ bad: true }), '[object Object]')
})
