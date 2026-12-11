const { test } = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs'), path = require('node:path'), ts = require('typescript')
const { runInSandbox } = require('./vm-sandbox.cjs')
const file = path.resolve(__dirname, '../src/features/studio/nativeDownload.ts')
function load({ desktop = true, ready = true, result = { size_bytes: 42 }, fail = false, readyResult = true } = {}) {
  const calls = [], exports = {}; let base = ready ? 'http://127.0.0.1:56101/api/v1/' : '/api/v1'
  const config = { isReady: () => ready, getBaseUrl: () => base, waitForReady: async () => { calls.push('ready'); base='http://127.0.0.1:56101/api/v1/'; return readyResult } }
  const mocks = {
    '../../utils/apiConfig': { apiConfigManager: config },
    '@tauri-apps/api/core': { invoke: async (name, args) => { calls.push({ name, ...args }); if(fail) throw Error('disk full'); return result } },
  }
  const code = ts.transpileModule(fs.readFileSync(file,'utf8'), { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2020 } }).outputText
  runInSandbox(code, { exports, require: id => { assert.ok(mocks[id],id); return mocks[id] }, window: desktop ? { __TAURI_INTERNALS__: {} } : {} })
  return { ...exports, calls }
}
test('native download waits for backend port and saves the selected immutable job only',async()=>{
 const x=load({ready:false});await x.saveStudioExport('project','a'.repeat(32))
 assert.equal(x.calls[0],'ready');assert.equal(x.calls.length,2)
 assert.equal(x.calls[1].name,'save_local_download');assert.equal(x.calls[1].url,`http://127.0.0.1:56101/api/v1/studio/project/exports/${'a'.repeat(32)}/video?download=true`)
})
test('browser runtime does not invoke native commands',async()=>{
 const x=load({desktop:false});assert.equal(x.isDesktopDownload(),false);await assert.rejects(x.saveStudioExport('p','j'));assert.equal(x.calls.length,0)
})
test('empty files and native errors do not report success; user retry may succeed',async()=>{
 for(const result of [{size_bytes:0},{},null,{size_bytes:-1}]){const x=load({result});await assert.rejects(x.saveStudioExport('p','j'),/Empty media/)}
 await assert.rejects(load({fail:true}).saveStudioExport('p','j'),/disk full/)
 await load({result:{sizeBytes:9}}).saveStudioExport('p','j')
})

function link({ desktop = true, save } = {}) {
 const calls = [], exports = {}, refs = []
 const file = path.resolve(__dirname, '../src/features/studio/StudioDownloadLink.tsx')
 const mocks = {
  react: { useRef: value => { const ref={current:value};refs.push(ref);return ref }, useState: value => [value,()=>{}] },
  'react/jsx-runtime': {
   Fragment: Symbol('Fragment'),
   jsx: (_type,props)=>props,
   jsxs: (_type,props)=>Array.isArray(props?.children) ? props.children[0] : props,
  },
  'react-i18next': { useTranslation: ()=>({t:key=>key}) },
  '../../ui/toast': { acToast: { success:()=>calls.push('success'),error:()=>calls.push('error') } },
  '../../analytics/studio': { studioDownloadRequested:()=>calls.push('intent'), observeStudioDownload:async action=>{calls.push('intent');return action()} },
  '../../desktop/sentry': {
    captureStudioException:(_err, phase, code)=>calls.push(['sentry', phase, code]),
    classifyNativeDownloadError:err=>{
      const msg = String(err instanceof Error ? err.message : err || '').toLowerCase()
      return msg.includes('disk full') ? 'disk_full' : 'unknown'
    },
  },
  '../../ui': { Icon: { ChevronDown: () => ({}) } },
  './api': { studioApi:{video:()=>'/immutable.mp4?download=true'} },
  './nativeDownload': { isDesktopDownload:()=>desktop,saveStudioExport:save|| (async()=>''), revealInFolder: async p => calls.push(['reveal', p]) },
  './overrides': { markOutputTaken() {} },
 }
 const code=ts.transpileModule(fs.readFileSync(file,'utf8'),{compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2020,jsx:ts.JsxEmit.ReactJSX}}).outputText
 runInSandbox(code,{exports,require:id=>{assert.ok(mocks[id],id);return mocks[id]}})
 return {props:exports.default({projectId:'p',jobId:'j'}),calls,refs}
}
test('browser link keeps its download navigation; desktop blocks duplicate clicks while saving',async()=>{
 const web=link({desktop:false});let prevented=0;const event={preventDefault:()=>prevented++}
 await web.props.onClick(event);assert.equal(prevented,0);assert.equal(web.props.href,'/immutable.mp4?download=true');assert.equal(web.props.download,true)
 let finish;let saves=0;const app=link({save:()=>{saves++;return new Promise(resolve=>finish=resolve)}})
 const pending=app.props.onClick(event);await app.props.onClick(event);assert.equal(saves,1);assert.equal(prevented,2);assert.deepEqual(app.calls,['intent'])
 finish();await pending;assert.deepEqual(app.calls,['intent','success'])
})
test('native failure leaves the link retryable without reporting success',async()=>{
 let attempts=0;const app=link({save:async()=>{if(++attempts===1)throw Error('disk full')}})
 await app.props.onClick({preventDefault(){}});assert.deepEqual(app.calls,['intent',['sentry','native_download','disk_full'],'error']);assert.equal(app.refs[0].current,false)
 await app.props.onClick({preventDefault(){}});assert.deepEqual(app.calls,['intent',['sentry','native_download','disk_full'],'error','intent','success'])
})

test('backend readiness timeout does not invoke a stale or relative native URL',async()=>{
 const x=load({ready:false,readyResult:false});await assert.rejects(x.saveStudioExport('p','j'),/Backend not ready/);assert.deepEqual(x.calls,['ready'])
})

test('desktop save returns local path and revealInFolder invokes reveal_in_folder',async()=>{
 const x=load({result:{sizeBytes:128,path:'/Users/demo/Downloads/clip.mp4'}})
 const saved=await x.saveStudioExport('p','j')
 assert.equal(saved,'/Users/demo/Downloads/clip.mp4')
 await x.revealInFolder(saved)
 assert.equal(x.calls[1].name,'reveal_in_folder')
 assert.equal(x.calls[1].path,'/Users/demo/Downloads/clip.mp4')
})

test('classifyNativeDownloadError maps Tauri strings to non-PII error codes and normalizes stackless rejections',()=>{
 const sentryFile = path.resolve(__dirname, '../src/desktop/sentry.ts')
 const captured = []
 let beforeSend = null
 const mocks = {
   '@sentry/react': {
     init: cfg => { beforeSend = cfg.beforeSend },
     setUser: () => {},
     withScope: fn => {
       const entry = { tags: {}, err: null }
       captured.push(entry)
       fn({ setTag: (k, v) => { entry.tags[k] = v } })
     },
     captureException: err => { captured[captured.length - 1].err = err },
   },
   '../analytics/client': { getAnonymousId: () => '01a256fc-d3bf-7a41-9a5c-cd4bb203d210', hasDistinctId: () => true },
   './telemetryConfig': { getTelemetryConfig: () => ({ sentryDsn: 'https://abc@example.ingest.sentry.io/1', release: 'autoclip-frontend@1.7.2', environment: 'production' }) },
 }
 const exportsObj = {}
 const rawSrc = fs.readFileSync(sentryFile, 'utf8').replaceAll(
   'import.meta.env',
   '({ VITE_PUBLIC_SENTRY_DSN: "https://abc@example.ingest.sentry.io/1", VITE_APP_VERSION: "1.7.2", PROD: true, DEV: false })',
 )
 const code = ts.transpileModule(rawSrc, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2020 } }).outputText
 const store = new Map()
 runInSandbox(code, {
   exports: exportsObj,
   require: id => { assert.ok(mocks[id], id); return mocks[id] },
   window: { __TAURI_INTERNALS__: {}, location: { protocol: 'tauri:', hostname: 'localhost' } },
   document: { documentElement: { lang: 'en' } },
   localStorage: { getItem: k => store.get(k) ?? null, setItem: (k, v) => store.set(k, String(v)) },
 })
 assert.equal(exportsObj.classifyNativeDownloadError('后端服务未运行'), 'backend_not_running')
 assert.equal(exportsObj.classifyNativeDownloadError('export_directory_unavailable'), 'export_dir_unavailable')
 assert.equal(exportsObj.classifyNativeDownloadError('download failed: 404 Not Found'), 'http_404')
 assert.equal(exportsObj.classifyNativeDownloadError('download failed: 500 Internal Server Error'), 'http_5xx')
 assert.equal(exportsObj.classifyNativeDownloadError('Permission denied (os error 13) /Users/secret/file.mp4'), 'permission_denied')
 assert.equal(exportsObj.classifyNativeDownloadError('No space left on device'), 'disk_full')
 assert.equal(exportsObj.classifyNativeDownloadError(new Error('Empty media response')), 'empty_media')
 assert.equal(exportsObj.classifyNativeDownloadError('some opaque error'), 'unknown')

 exportsObj.initSentry()
 assert.ok(beforeSend)
 exportsObj.captureStudioException('Permission denied (os error 13) /Users/secret/file.mp4', 'native_download')
 assert.equal(captured.length, 1)
 assert.equal(captured[0].err?.name, 'Error')
 assert.equal(typeof captured[0].err?.stack, 'string')
 assert.equal(captured[0].tags.error_code, 'permission_denied')

 const cleaned = beforeSend({
   event_id: '1'.repeat(32),
   tags: { area: 'studio', phase: 'native_download', error_code: 'permission_denied' },
   exception: { values: [{ type: 'Error', value: '/Users/secret/file.mp4' }] },
 })
 assert.equal(cleaned.tags.error_code, 'permission_denied')
 const stripped = beforeSend({
   event_id: '2'.repeat(32),
   tags: { area: 'studio', phase: 'native_download', error_code: '/Users/secret/leak' },
   exception: { values: [{ type: 'Error', value: 'leak' }] },
 })
 assert.equal(stripped.tags.error_code, undefined)
})
