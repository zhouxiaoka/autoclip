const {test}=require('node:test')
const assert=require('node:assert/strict')
const fs=require('node:fs'),path=require('node:path')
const { loadTs } = require('./load-ts.cjs')
const read=file=>fs.readFileSync(path.join(__dirname,'..',file),'utf8').replace(/\r\n/g,'\n')
const share=read('src/features/studio/outputShare.ts')
const feedback=read('src/features/studio/OutputFeedback.tsx')
const card=read('src/features/studio/OutputVariantCard.tsx')
const kit=read('src/features/studio/PublishKit.tsx')
const download=read('src/features/studio/StudioDownloadLink.tsx')
const studio=read('src/analytics/studio.ts')
const workflow=read('src/analytics/workflow.ts')

function clipboardShare(mocks) {
  return loadTs(path.join(__dirname, '../src/features/studio/outputShare.ts'), {
    '../../i18n': { t: text => text },
    ...mocks,
  })
}

test('desktop publish copy uses the native clipboard without browser clipboard permission', async () => {
  const writes = []
  const { copyText } = clipboardShare({
    '../../utils/desktopMode': { isDesktopMode: async () => true },
    '@tauri-apps/plugin-clipboard-manager': { writeText: async text => { writes.push(text) } },
    __globals: { navigator: {}, document: { createElement: () => { throw new Error('WebView cannot copy') } } },
  })
  const caption = 'New short\n\n#剪辑'
  assert.equal(await copyText(caption), true)
  assert.deepEqual(writes, [caption])
  const permissions = JSON.parse(read('../src-tauri/capabilities/default.json')).permissions
  assert.ok(permissions.includes('clipboard-manager:allow-write-text'))
})

test('web publishing reports failed copy and removes the fallback input', async () => {
  const { Window } = await import('happy-dom')
  const window = new Window()
  try {
    window.document.execCommand = () => { throw new Error('copy denied') }
    const { copyText } = clipboardShare({
      '../../utils/desktopMode': { isDesktopMode: async () => false },
      __globals: { navigator: {}, document: window.document },
    })
    assert.equal(await copyText('short caption'), false)
    assert.equal(window.document.querySelector('textarea'), null)
  } finally {
    window.close()
  }
})

test('one copy action keeps platform post copy without adding a product credit',()=>{
 assert.match(share,/navigator\.clipboard\.writeText/)
 assert.match(kit,/copyText\(postCaption\(post\)\)/)
 assert.doesNotMatch(kit,/shareCaption|用 AutoClip 剪的|Made with AutoClip/)
 assert.doesNotMatch(card,/复制分享文案|shareCaption/)
 assert.match(kit,/onCopied\(\)/)
 assert.match(read('src/features/studio/StudioPublishPreview.tsx'),/trackOutputShare\(projectId, \{ share_target: 'copy_caption', \.\.\.analytics \}\)/)
})

test('rating is asked after a successful download at most once per project and once a week',()=>{
 assert.match(share,/RATING_INTERVAL_MS = 7 \* 86400000/)
 assert.match(share,/state\.projects\?\.includes\(projectKey\)\) return false/)
 assert.match(download,/message\.success\(t\('已保存到下载文件夹'\)\)\n\s+onSaved\?\.\(\)/)
 assert.match(card,/onSaved=\{downloaded\}/)
 assert.match(card,/if \(!shouldAskRating\(projectId\)\) \{[\s\S]*?\}\n\s+markRatingAsked\(projectId\)/)
})

test('star prompt respects 30-day cooldown and stops permanently after clicking', () => {
  const store = new Map()
  const storage = {
    getItem: k => store.get(k) ?? null,
    setItem: (k, v) => store.set(k, v),
  }
  const { shouldAskStar, markStarPrompted } = clipboardShare({})
  const t0 = 1_700_000_000_000
  assert.equal(shouldAskStar(t0, storage), true)
  markStarPrompted(false, t0, storage)
  assert.equal(shouldAskStar(t0 + 10 * 86400000, storage), false)
  assert.equal(shouldAskStar(t0 + 31 * 86400000, storage), true)
  markStarPrompted(true, t0 + 31 * 86400000, storage)
  assert.equal(shouldAskStar(t0 + 400 * 86400000, storage), false)
  assert.match(feedback, /share_target: 'github_star'/)
  assert.match(feedback, /openExternalLink\(REPO_URL\)/)
})

test('use-case invite goes to GitHub Discussions and nothing is uploaded',()=>{
 assert.match(share,/USE_CASE_URL = `\$\{REPO_URL\}\/discussions\/new\?category=use-cases`/)
 assert.match(feedback,/openExternalLink\(USE_CASE_URL\)/)
 assert.doesNotMatch(feedback,/type="file"|FormData|multipart/i)
 assert.match(feedback,/不含视频与字幕内容/)
})

test('share and rating analytics only carry allowlisted enums',()=>{
 assert.match(workflow,/share_target: \['copy_caption', 'use_case_discussion', 'copy_and_save', 'github_star', 'creator_launcher'\]/)
 assert.match(workflow,/output_rating: \['ready', 'needs_edit', 'unusable'\]/)
 assert.match(studio,/captureBusinessEvent\('studio_output_shared', safeStudioProperties\(\{ \.\.\.workflow\.context\(projectId\), \.\.\.properties \}\)\)/)
 assert.match(studio,/captureBusinessEvent\('studio_output_rated', safeStudioProperties\(\{ \.\.\.workflow\.context\(projectId\), \.\.\.properties \}\)\)/)
 assert.match(workflow,/template: \['interview_zh', 'podcast_en', 'landscape', 'none', 'editorial', 'street', 'news', 'cinema', 'classic'\]/)
 assert.match(workflow,/packaging_style: \['classic', 'boxed', 'spotlight', 'pop', 'cinematic'\]/)
})
