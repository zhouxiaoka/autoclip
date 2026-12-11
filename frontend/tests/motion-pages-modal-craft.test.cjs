const { test } = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')

const root = path.join(__dirname, '..')
const read = (rel) => fs.readFileSync(path.join(root, rel), 'utf8')

test('HomePage, ProjectDetailPage, and App replace AntD Spin with SkeletonGrid and route cross-fade', () => {
  const home = read('src/pages/HomePage.tsx')
  assert.doesNotMatch(home, /<Spin\b/)
  assert.doesNotMatch(home, /message\.(error|success|warning)\(/)
  assert.match(home, /<SkeletonGrid\b/)
  assert.match(home, /acToast\./)

  const detail = read('src/pages/ProjectDetailPage.tsx')
  assert.doesNotMatch(detail, /className="spin"/)
  assert.doesNotMatch(detail, /message\.(error|success|warning)\(/)
  assert.match(detail, /<SkeletonGrid\b/)
  assert.match(detail, /acToast\./)

  const app = read('src/App.tsx')
  assert.doesNotMatch(app, /<Spin\b/)
  assert.match(app, /<SkeletonGrid\b/)
  assert.match(app, /ac-route-stage/)
})

test('AIModelSettings uses row SkeletonGrid and Shared-Axis grid <-> detail transitions', () => {
  const ai = read('src/features/settings/AIModelSettings.tsx')
  assert.match(ai, /<SkeletonGrid\s+count=\{4\}\s+variant="row"/)
  assert.match(ai, /ac-shared-axis--detail/)
  assert.match(ai, /ac-shared-axis--grid/)
})

test('UrlPreview, ImportReview, OutputVariantCard, ProjectCard, StudioEditor & StudioResults upgrade loading states', () => {
  const preview = read('src/features/studio/UrlPreview.tsx')
  assert.match(preview, /<Skeleton\b/)

  const review = read('src/features/studio/ImportReview.tsx')
  assert.match(review, /ac-import-review-running/)
  assert.match(review, /ac-import-review-bar/)

  const variant = read('src/features/studio/OutputVariantCard.tsx')
  assert.doesNotMatch(variant, /<span className="play">▷<\/span>/)
  assert.match(variant, /ac-variant-skel-wrap/)
  assert.match(variant, /<video className="studio-variant-video"/)

  const motionCss = read('src/styles/motion-pages.css')
  assert.match(motionCss, /\.studio-variant-video\s*\{\s*animation:\s*ac-variant-crossfade/)

  const card = read('src/components/ProjectCard.tsx')
  assert.doesNotMatch(card, /message\.warning\(/)
  assert.match(card, /acToast\.warning\(/)
  assert.match(card, /ac-project-thumb-shimmer/)

  const editor = read('src/features/studio/StudioEditor.tsx')
  assert.match(editor, /\{loading \? \(/)
  assert.match(editor, /studio-wb-banner--float/)

  const results = read('src/features/studio/StudioResults.tsx')
  assert.match(results, /ac-results-mist/)
})

test('Studio modals migrate from AntD Modal to self-built Dialog with step transitions', () => {
  const inspector = read('src/features/studio/editor/EditorInspector.tsx')
  assert.doesNotMatch(inspector, /<Modal\b/)
  assert.doesNotMatch(inspector, /message\.(success|error)\(/)
  assert.match(inspector, /<Dialog\b/)
  assert.match(inspector, /acToast\./)

  const clone = read('src/features/studio/TemplateCloneModal.tsx')
  assert.doesNotMatch(clone, /<Modal\b/)
  assert.match(clone, /<Dialog\b/)
  assert.match(clone, /ac-clone-step-stage/)
})
