const {test}=require('node:test')
const assert=require('node:assert/strict')
const fs=require('node:fs'),path=require('node:path')
const api=fs.readFileSync(path.join(__dirname,'../src/features/studio/api.ts'),'utf8')
const results=fs.readFileSync(path.join(__dirname,'../src/features/studio/StudioResults.tsx'),'utf8')
const card=fs.readFileSync(path.join(__dirname,'../src/features/studio/OutputVariantCard.tsx'),'utf8')
const React = require('react')
const { renderToStaticMarkup } = require('react-dom/server')
const { loadTs } = require('./load-ts.cjs')

test('completed variants render the immutable output video directly',()=>{
 assert.match(card,/const baseJobId = trackedRepairedJob \? trackedRepairedJob\.job_id : variant\.render_job_id/)
 assert.match(card,/const activeJobId = showingEnhanced \? \(autoMotion\?\.enhanced_job_id \|\| baseJobId\) : baseJobId/)
 assert.match(card,/studioApi\.video\(projectId, activeJobId\)/)
 assert.match(card,/<video className="studio-variant-video"/)
})

test('completed videos with a confirmed outro show a visible shortcut to the outro setting', () => {
  const h = React.createElement
  const empty = () => null
  const { default: Card } = loadTs(path.join(__dirname, '../src/features/studio/OutputVariantCard.tsx'), {
    'react-router-dom': { useNavigate: () => empty, Link: ({ to, children }) => h('a', { href: to }, children) },
    '../../i18n': { t: key => key },
    '../../ui': { Btn: empty, Icon: { ThumbsDown: empty }, fmtDuration: String },
    '../../analytics/flags': { useFlag: () => true },
    '../../analytics/studio': {},
    './StudioDownloadLink': { default: empty },
    './OutputFeedback': { default: empty },
    './types': {},
    './api': { studioApi: { video: () => '/video.mp4' }, exportPoster: empty },
    './outputVariantPublish': { outputAnalytics: () => ({}) },
    './outputShare': {},
    './platformLabel': { platformLabel: String },
    './platformRegistry': { LANDSCAPE_STRATEGY_IDS: new Set(), PORTRAIT_STRATEGY_IDS: new Set() },
    './packagingLabel': {},
    './quick-output.css': {},
    './subtitleState': {},
    './failureAction': {},
  })
  const render = (outroApplied, status = 'completed') => renderToStaticMarkup(h(Card, {
    projectId: 'project',
    variant: { strategy_id: 'youtube_shorts', status, branding: { outro_enabled: true }, render_job_id: 'job' },
    job: { status, brand_outro: true, result: { duration: 30, outro_applied: outroApplied } },
  }))

  assert.match(render(true), /<p[^>]*>包含 Made with AutoClip 片尾.*<a href="\/settings\?section=outro">设置<\/a><\/p>/)
  assert.doesNotMatch(render(false), /section=outro/)
  assert.doesNotMatch(render(undefined), /section=outro/)
  assert.doesNotMatch(render(true, 'rendering'), /section=outro/)
})

test('result page retries a failed output and has no append-platform entry',()=>{
 assert.match(api,/`\/studio\/\$\{pid\}\/retry`, \{ scope: 'variant', variant_id: variantId/)
 assert.doesNotMatch(api,/appendPlatforms/)
 assert.doesNotMatch(results,/追加平台版本/)
 assert.doesNotMatch(results,/appendPlatforms/)
 assert.match(results,/studioApi\.retryOutputVariant\(project\.id, variant\.id\)/)
 assert.doesNotMatch(results,/studioApi\.import\(/)
 assert.match(card,/重试这条/)
})

test('completed variants publish their own file and only bilibili variants go straight to B站',()=>{
 const helper=fs.readFileSync(path.join(__dirname,'../src/features/studio/outputVariantPublish.ts'),'utf8')
 const page=fs.readFileSync(path.join(__dirname,'../src/pages/PublishClipPage.tsx'),'utf8')
 const exec=fs.readFileSync(path.join(__dirname,'../src/features/publish/usePublishExecution.ts'),'utf8')
 assert.match(card,/studioPublishPreviewPath\(projectId, activeJob\?\.draft_id \|\| draft\?\.id \|\| variant\.draft_id, activeJobId, variant\.id\)/)
 assert.match(helper,/new URLSearchParams\(\{ variant: variant.id, strategy: variant.strategy_id \}\)/)
 assert.match(helper,/strategy'\) === 'bilibili' \? id : undefined/)
 assert.match(page,/const variantTarget = outputVariantPublishTarget\(search\)/)
 assert.match(page,/usePublishExecution\(\{[\s\S]*variantTarget,/)
 assert.match(exec,/output_variant_id: variantTarget\.uploadPost/)
 assert.match(exec,/output_variant_id: variantTarget\.bilibili/)
})
