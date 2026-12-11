const { test } = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const { loadTs } = require('./load-ts.cjs')

const root = path.join(__dirname, '..')
const read = (rel) => fs.readFileSync(path.join(root, rel), 'utf8')

test('ProjectCard renders inline ProjectCardProgress instead of static view-progress dot', () => {
  const card = read('src/components/ProjectCard.tsx')
  assert.match(card, /import ProjectCardProgress from '\.\/ProjectCardProgress'/)
  assert.match(card, /<ProjectCardProgress[\s\S]*projectId=\{project\.id\}/)
  assert.match(card, /ac-project-card--running/)
  assert.match(card, /ac-project-thumb-veil/)
  assert.doesNotMatch(card, /制作中 · 查看进度/)
})

test('ProjectCardProgress polls studio workspace, uses studioRunProgress, and exposes stop control', () => {
  const src = read('src/components/ProjectCardProgress.tsx')
  assert.match(src, /studioApi\.get\(projectId/)
  assert.match(src, /studioRunProgress\(/)
  assert.match(src, /displayedProgress\(/)
  assert.match(src, /studioApi\.cancel\(projectId\)/)
  assert.match(src, /role="progressbar"/)
})

test('formatCardProgressMeta guards against overflow ETAs and handles all states cleanly', () => {
  const mod = loadTs('../../components/ProjectCardProgress.tsx', {
    react: { useEffect() {}, useRef: () => ({ current: 0 }), useState: (v) => [v, () => {}] },
    antd: { message: { info() {} } },
    'react-i18next': { useTranslation: () => ({}) },
    '../i18n': { t: (k) => k },
    '../features/studio/api': { studioApi: {} },
    '../features/studio/studioProgress': { displayedProgress: (v) => ({ view: v, floor: 0 }), studioRunProgress: () => null },
  })
  const { formatCardProgressMeta } = mod

  const plain = (v) => JSON.parse(JSON.stringify(v))

  assert.deepEqual(plain(formatCardProgressMeta(null)), { kind: 'preparing' })
  assert.deepEqual(
    plain(formatCardProgressMeta({ etaMin: 6, etaOverrun: false, elapsedMinutes: 1 })),
    { kind: 'eta', minutes: 6 },
  )
  // Overflow (>180 min) must NEVER render as an absurd ETA (e.g. 10498 min)
  assert.deepEqual(
    plain(formatCardProgressMeta({ etaMin: 10498, etaOverrun: false, elapsedMinutes: 3 })),
    { kind: 'elapsed', minutes: 3 },
  )
  assert.deepEqual(
    plain(formatCardProgressMeta({ etaMin: null, etaOverrun: true, elapsedMinutes: 12 })),
    { kind: 'overrun' },
  )
  assert.deepEqual(
    plain(formatCardProgressMeta({ etaMin: null, etaOverrun: false, elapsedMinutes: 2 })),
    { kind: 'elapsed', minutes: 2 },
  )
})
