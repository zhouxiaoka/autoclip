const { test } = require('node:test')
const assert = require('node:assert/strict')
const path = require('node:path')
const React = require('react'), { act } = React, h = React.createElement
const { loadTs } = require('./load-ts.cjs')
const studio = path.resolve(__dirname, '../src/features/studio')
const ok = () => ({ analysis_mode: 'auto', ready: true, batch_import_receipts: true, checks: Object.fromEntries(['analysis','transcription','visual','ffmpeg'].map(key => [key, { ok: true, code: 'configured', repair: 'none' }])) })
const emptyQueue = desired => ({ desired_state: desired || 'paused', last_error: '', updated_at: '2026-12-06T00:00:00Z', batches: [], counts: {} })
async function fixture(options = {}) {
  const { Window } = await import('happy-dom'), window = new Window({ url: 'http://localhost/' })
  const originals = {}, calls = [], routes = [], events = []
  const native = { available: !!options.native, picked: options.nativePicked || [], linked: [], discarded: [], registered: [] }
  let report = { ...ok(), persistent_batch_import: !!options.persistent }, requested = 0
  let durable = options.remoteQueue || emptyQueue()
  const queueCalls = { read: 0, create: [], upload: [], subtitle: [], patch: [], control: [], retry: [], remove: [], clear: 0 }
  const globals = { crypto: options.crypto || require('node:crypto').webcrypto, window, document: window.document, navigator: window.navigator, HTMLElement: window.HTMLElement, localStorage: window.localStorage, File: window.File, FormData: window.FormData, URL: window.URL, IS_REACT_ACT_ENVIRONMENT: true }
  for (const [key, value] of Object.entries(globals)) { originals[key] = Object.getOwnPropertyDescriptor(globalThis, key); Object.defineProperty(globalThis, key, { value, writable: true, configurable: true }) }
  const create = window.document.createElement.bind(window.document)
  window.URL.createObjectURL = () => 'blob:isolated'; window.URL.revokeObjectURL = () => {}
  window.document.createElement = (tag, ...args) => {
    const node = create(tag, ...args)
    if (tag === 'video') Object.defineProperty(node, 'src', { set() { Object.defineProperty(node, 'duration', { value: options.duration ?? 60 }); queueMicrotask(() => node.onloadedmetadata?.()) } })
    return node
  }
  const Btn = ({ children, onClick, disabled, loading }) => h('button', { onClick, disabled: !!(disabled || loading) }, children)
  const mocks = {
    __globals: { ...globals, setInterval, clearInterval, setTimeout, clearTimeout, Promise },
    'react-i18next': { useTranslation() {} }, '../../i18n': { t: key => key, getLocale: () => 'en' },
    'react-router-dom': { useNavigate: () => route => routes.push(route) }, antd: { Select: () => null },
    '../../ui': { Btn, Segmented: ({ options, onChange }) => h('div', null, options.map(o => h('button', { key: o.value, onClick: () => onChange(o.value) }, o.label))), Dialog: () => null, StatusDot: () => null },
    './api': { errorText: error => error?.response?.data?.detail?.message || String(error), studioApi: {
      readiness: async () => { requested++; return options.readiness ? options.readiness(report, requested) : report }, readinessProbe: async () => report,
      import: async body => { calls.push(body); if (options.upload) return options.upload(body, calls.length); return { project_id: 'p-' + calls.length } },
      get: async () => ({ generation: { status: 'rendering' } }),
      importQueue: async () => {
        queueCalls.read++
        if (!options.persistent || options.queueReadFailure) throw new Error('durable queue unavailable')
        return durable
      },
      createImportQueueBatch: async body => {
        if (options.createBatch) await options.createBatch(body, queueCalls.create.length + 1)
        queueCalls.create.push(body)
        const batch = { id: 'b1', name: body.name, options: body.options, created_at: '2026-12-06T00:00:00Z',
          items: body.items.map(item => ({ ...item, batch_id: 'b1', status: 'needs_source', issue: '', project_id: null,
            has_managed_source: false, has_subtitle: false, created_at: '2026-12-06T00:00:00Z', updated_at: '2026-12-06T00:00:00Z' })) }
        durable = { ...emptyQueue(body.start_immediately ? 'running' : 'paused'), batches: [batch] }
        return batch
      },
      uploadImportQueueSource: async (id, file, subtitle, progress) => {
        if (options.queueUpload) await options.queueUpload(id, file, queueCalls.upload.length + 1)
        queueCalls.upload.push({ id, file, subtitle }); progress?.(1)
        const batch = durable.batches[0]
        batch.items = batch.items.map(item => item.id === id ? { ...item, status: 'ready', has_managed_source: true } : item)
        return { item: batch.items.find(item => item.id === id) }
      },
      uploadImportQueueSubtitle: async (id, file) => {
        queueCalls.subtitle.push({ id, file })
        const batch = durable.batches[0]
        batch.items = batch.items.map(item => item.id === id ? {
          ...item,
          status: 'ready',
          has_subtitle: true,
          subtitle_origin: 'attached',
        } : item)
        return { item: batch.items.find(item => item.id === id) }
      },
      patchImportQueueItem: async (id, body) => {
        if (options.patchQueue) await options.patchQueue(id, body, queueCalls.patch.length + 1)
        queueCalls.patch.push({ id, body })
        durable = { ...durable, batches: durable.batches.map(batch => ({ ...batch,
          items: batch.items.map(item => item.id === id ? { ...item, ...body } : item) })) }
        return { item: { id, ...body } }
      },
      controlImportQueue: async action => {
        queueCalls.control.push(action)
        if (options.controlQueue) await options.controlQueue(action, queueCalls.control.length)
        if (action === 'recover') durable = { ...durable, coordinator: 'running' }
        else durable.desired_state = action === 'start' ? 'running' : 'paused'
        return durable
      },
      retryImportQueueItem: async id => { queueCalls.retry.push(id); return { item: { id, status: 'ready' } } },
      deleteImportQueueItem: async id => { queueCalls.remove.push(id); return { deleted: id } },
      clearImportQueueTerminal: async () => { queueCalls.clear++; return { deleted: 1 } },
    }, errorCode: () => '' },
    '../../services/api': { speechApi: {} },
    '../../analytics/studio': { trackQuickOutputPlatforms() {}, trackAsrReadiness() {}, trackOneClickStarted() {}, trackOneClickUndone() {}, trackAutoChoiceOverridden() {}, trackImportPreviewShown() {} },
    '../../analytics/experience': { trackExperience() {} }, '../../analytics/workflow': { telemetryId: () => 't-test-aaaaaaaa' },
    '../../analytics/flags': { useFlag: () => false, flagEnabled: key => key === 'import_drop_zone', flagValue: () => 'autostart', flagAssigned: () => false, featureSnapshot: () => ({}) },
    './platformMemory': { hasSuccessHistory: () => !options.first, readRememberedPlatforms: () => null, resolvePlatforms: () => ({ platforms: options.platforms || ['douyin'], source: 'user' }), takeReuseImport: () => null, samePlatforms: () => true, writeRememberedPlatforms() {} },
    './PlatformPicker': { default: ({ value, disabled }) => h('div', { 'data-disabled': disabled }, value.join(',')) },
    './TemplatePicker': { default: () => null, templateImportFields: () => ({}) },
    './ImportPreferences': { default: () => null }, './importPreferencesStore': { readImportPreferences: () => null },
    './LiveReplayPicker': { default: () => null }, './ImportSetupCard': { default: () => null }, './StyleProbeLine': { default: () => null },
    './TranscriptionGatePrompt': { default: () => null }, '../settings/OutputCaptionsSetting': { OutputCaptionsSwitch: () => null }, '../settings/OutputBrandingSetting': { OutputBrandingSwitch: () => null },
    './transcriptionRecovery': { isRecoveryCode: () => false }, './useTranscriptionRecovery': { useTranscriptionRecovery: () => [{ phase: 'idle' }, { open() {}, close() {}, install() {}, retry() {}, state: { phase: 'idle' } }] },
    './nativeImport': {
      nativeDesktopAvailable: () => native.available,
      pickNativeImportFiles: async () => native.picked,
      linkNativeImportItem: async (queueItemId, selectionId, linkOptions) => {
        native.linked.push({ queueItemId, selectionId, options: linkOptions })
        return { ok: true }
      },
      discardNativeImportSelections: async ids => { native.discarded.push(...ids) },
      listenNativeFileDrop: async () => () => {},
    },
    './studio.css': {}, './quick-output.css': {},
  }
  const batch = loadTs(path.join(studio, 'BatchVideoImport.tsx'), mocks)
  mocks['./BatchVideoImport'] = batch
  const Parent = loadTs(path.join(studio, 'CreativeImport.tsx'), mocks).default
  const host = document.createElement('div'); document.body.append(host)
  const root = require('react-dom/client').createRoot(host)
  const render = () => root.render(h(Parent, { onImported: async () => { events.push('refresh') } }))
  await act(async () => render()); await flush()
  return { host, calls, routes, events, native, queue: batch.batchSession, queueCalls, durable: () => durable,
    setReport: value => { report = value }, probes: () => requested,
    file: (name, data = name, type = 'video/mp4') => new window.File([data], name, { type }),
    pick: async files => { const input = host.querySelector('input[aria-label="视频文件"]'); assert.equal(input.multiple, true); Object.defineProperty(input, 'files', { configurable: true, value: files }); await act(async () => input.dispatchEvent(new window.Event('change', { bubbles: true }))); await flush() },
    drop: async files => { const zone = host.querySelector('.ac-dropzone'); const event = new window.Event('drop', { bubbles: true, cancelable: true }); Object.defineProperty(event, 'dataTransfer', { value: { files, getData: () => '' } }); await act(async () => zone.dispatchEvent(event)); await flush() },
    remount: async () => { await act(async () => root.render(null)); await act(async () => render()); await flush() },
    close: async () => { await act(async () => root.unmount()); host.remove(); window.happyDOM.abort(); window.close(); for (const [key, descriptor] of Object.entries(originals)) { if (descriptor) Object.defineProperty(globalThis, key, descriptor); else delete globalThis[key] } },
  }
}
async function flush() { await act(async () => { await new Promise(resolve => setTimeout(resolve, 0)) }) }
function deferred() {
  let resolve, reject
  const promise = new Promise((res, rej) => { resolve = res; reject = rej })
  return { promise, resolve, reject }
}
function button(host, label) { return [...host.querySelectorAll('button')].find(node => node.textContent === label) }
async function click(node) { assert.ok(node); await act(async () => node.click()); await flush() }
async function consent(view) { const box = view.host.querySelector('input[type="checkbox"]'); assert.ok(box); await click(box) }

test('multi-file picker opens a pending queue without autostart or sharing the old SRT', async () => {
  const view = await fixture()
  try {
    await view.pick([view.file('a.mp4', 'AAA'), view.file('b.mp4', 'BBB')])
    assert.equal(view.host.querySelector('#batch-import-title').textContent, 'batchImport.title')
    assert.equal(view.host.querySelectorAll('[data-batch-id]').length, 2)
    assert.equal(view.calls.length, 0); assert.equal(view.queue.items.every(item => item.subtitle === null), true)
    await consent(view); await click(button(view.host, 'batchImport.start'))
    assert.deepEqual(view.calls.map(body => body.get('video').name), ['a.mp4','b.mp4'])
    assert.deepEqual(await Promise.all(view.calls.map(body => body.get('video').text())), ['AAA','BBB'])
    assert.ok(view.calls.every(body => body.get('auto_start') === 'true' && body.get('subtitle') === null))
    assert.ok(view.queue.items.every(item => item.status === 'submitted'))
    assert.equal(view.routes.length, 0, 'first successful import must not unmount the rest of the queue')
    assert.ok(!view.host.textContent.includes('batchImport.production.completed'))
  } finally { await view.close() }
})

test('one production instruction applies to every queued video', async () => {
  const view = await fixture()
  try {
    await view.pick([view.file('a.mp4'), view.file('b.mp4')])
    const input = view.host.querySelector('textarea[aria-label="制作要求"]')
    assert.ok(input)
    await act(async () => {
      Object.getOwnPropertyDescriptor(window.HTMLTextAreaElement.prototype, 'value').set.call(input, '保留完整观点')
      input.dispatchEvent(new window.Event('input', { bubbles: true }))
    })
    await flush(); await consent(view); await click(button(view.host, 'batchImport.start'))
    assert.equal(view.calls.length, 2)
    assert.ok(view.calls.every(body => body.get('instruction') === '保留完整观点'))
  } finally { await view.close() }
})

test('drop keeps each invalid item visible and valid files survive', async () => {
  const view = await fixture()
  try {
    await view.drop([view.file('a.mp4'),view.file('empty.mp4',''),view.file('notes.txt','note','text/plain'),view.file('b.webm','B','video/webm')])
    assert.equal(view.queue.items.length, 4)
    assert.deepEqual(Array.from(view.queue.items, item => item.status), ['waiting','invalid','invalid','waiting'])
    await consent(view); await click(button(view.host, 'batchImport.start'))
    assert.deepEqual(view.calls.map(body => body.get('video').name), ['a.mp4','b.webm'])
  } finally { await view.close() }
})

test('rapid start is serial and cancelling waiting files does not cancel the accepted project', async () => {
  let release
  const gate = new Promise(resolve => { release = resolve })
  const view = await fixture({ upload: async (body, n) => { if (n === 1) await gate; return { project_id: 'p-' + n } } })
  try {
    await view.pick([view.file('a.mp4'),view.file('b.mp4'),view.file('c.mp4')]); await consent(view)
    const start = button(view.host,'batchImport.start'); await act(async () => { start.click(); start.click() }); await flush()
    assert.equal(view.calls.length, 1)
    await click(button(view.host.querySelectorAll('[data-batch-id]')[1], 'batchImport.cancelItem'))
    release(); await flush(); await flush()
    assert.deepEqual(view.calls.map(body => body.get('video').name), ['a.mp4','c.mp4'])
    assert.deepEqual(Array.from(view.queue.items, item => item.status), ['submitted','cancelled','submitted'])
  } finally { release(); await view.close() }
})

test('lost response stops and is never retried; remaining files require another explicit start', async () => {
  const view = await fixture({ upload: async (body, n) => { if (n === 1) throw new Error('PRIVATE RESPONSE'); return { project_id: 'p-' + n } } })
  try {
    await view.pick([view.file('a.mp4'),view.file('b.mp4')]); await consent(view); await click(button(view.host,'batchImport.start'))
    assert.deepEqual(Array.from(view.queue.items, item => item.status), ['unknown','waiting']); assert.equal(view.calls.length,1)
    assert.ok(!view.host.textContent.includes('PRIVATE RESPONSE'))
    await click(button(view.host,'batchImport.start'))
    assert.deepEqual(view.calls.map(body => body.get('video').name), ['a.mp4','b.mp4'])
    assert.equal(view.queue.items[0].status,'unknown')
  } finally { await view.close() }
})

test('per-item SRT covers only that file, and repairing readiness resumes without replaying accepted files', async () => {
  const view = await fixture()
  try {
    await view.pick([view.file('a.mp4'),view.file('b.mp4')]); const report=ok(); report.checks.transcription.ok=false; view.setReport(report)
    const input=view.host.querySelector('input[accept=".srt"]'); Object.defineProperty(input,'files',{ configurable:true,value:[view.file('a.srt','one subtitle','text/plain')] })
    await act(async () => input.dispatchEvent(new window.Event('change',{bubbles:true}))); await consent(view); await click(button(view.host,'batchImport.start'))
    assert.equal(view.calls.length,1); assert.equal(view.calls[0].get('subtitle').name,'a.srt'); assert.equal(view.queue.items[1].status,'blocked')
    view.setReport(ok()); await click(button(view.host,'batchImport.start'))
    assert.equal(view.calls.length,2); assert.equal(view.calls[1].get('video').name,'b.mp4'); assert.equal(view.calls[1].get('subtitle'),null)
    assert.ok(view.probes()>=4)
  } finally { await view.close() }
})

test('long or unknown first source requires its own explicit window choice', async () => {
  const view=await fixture({first:true,duration:4000})
  try {
    await view.pick([view.file('a.mp4'),view.file('b.mp4')]); await consent(view); await click(button(view.host,'batchImport.start'))
    assert.equal(view.calls.length,0); assert.equal(view.queue.items[0].status,'blocked')
    await act(async () => { view.queue.change(view.queue.items[0].id,{window:'first'}); view.queue.change(view.queue.items[1].id,{window:'full'}) })
    await click(button(view.host,'batchImport.start'))
    assert.equal(view.calls[0].get('source_window_end'),'1800'); assert.equal(view.calls[1].get('source_window_end'),null)
  } finally {await view.close()}
})

test('route round trip retains files, pauses in-flight completion and needs explicit resume', async () => {
  let release; const gate=new Promise(resolve=>{release=resolve})
  const view=await fixture({upload:async (body,n)=>{if(n===1) await gate;return {project_id:'p-'+n}}})
  try {
    await view.pick([view.file('a.mp4'),view.file('b.mp4')]);await consent(view)
    await act(async()=>button(view.host,'batchImport.start').click());await flush()
    await view.remount();release();await flush();await flush()
    assert.equal(view.calls.length,1);assert.equal(view.queue.items[1].status,'waiting')
    assert.equal(view.host.querySelectorAll('[data-batch-id]').length,2)
    await consent(view);await click(button(view.host,'batchImport.start'));assert.equal(view.calls.length,2)
    assert.equal(localStorage.length,0, 'no file names, media or paths are stored in browser storage')
  } finally {release();await view.close()}
})

test('HTTP rejection and lost receipts remain distinct without replaying either initial upload', async () => {
  const view = await fixture({ upload: async (body, n) => { if (n === 1) throw { response: { status: 422 } }; return {} } })
  try {
    await view.pick([view.file('a.mp4'),view.file('b.mp4')]);await consent(view);await click(button(view.host,'batchImport.start'))
    assert.equal(view.queue.items[0].status,'failed');assert.equal(view.calls.length,1)
    await click(button(view.host,'batchImport.start'));assert.equal(view.queue.items[1].status,'unknown')
    assert.deepEqual(view.calls.map(body=>body.get('video').name),['a.mp4','b.mp4'])
  } finally {await view.close()}
})

test('pausing during readiness verification does not start an upload afterwards', async () => {
  let release; const gate=new Promise(resolve=>{release=resolve})
  const view=await fixture({readiness:async (report,n)=>{if(n===2)await gate;return report}})
  try {
    await view.pick([view.file('a.mp4'),view.file('b.mp4')]);await consent(view)
    await act(async()=>button(view.host,'batchImport.start').click());await flush()
    assert.equal(view.queue.running,true);await click(button(view.host,'batchImport.pause'))
    release();await flush();await flush();assert.equal(view.calls.length,0)
    assert.equal(view.queue.items[0].status,'waiting');assert.equal(view.queue.items[1].status,'waiting')
  } finally {release();await view.close()}
})

test('YouTube landscape is confirmed explicitly and known short-only files are not uploaded', async () => {
  const view=await fixture({platforms:['youtube_long'],duration:90})
  try {
    await view.pick([view.file('a.mp4'),view.file('b.mp4')]);await consent(view);await click(button(view.host,'batchImport.start'))
    assert.equal(view.calls.length,0);assert.ok(view.host.textContent.includes('batchImport.longConfirm'))
    await click(view.host.querySelectorAll('input[type="checkbox"]')[1]);await click(button(view.host,'batchImport.start'))
    assert.equal(view.calls.length,0);assert.equal(view.queue.items[0].status,'blocked')
  } finally {await view.close()}
})


test('invalid project receipts stop after one upload and never replay that file', async () => {
  for (const id of [{invalid:true},42,true,[], ' ', 'bad id', '../settings', 'https://example.invalid/project']) {
    const view=await fixture({upload:async(body,n)=>({project_id:n===1?id:'p-2'})})
    try {
      await view.pick([view.file('a.mp4'),view.file('b.mp4')]);await consent(view);await click(button(view.host,'batchImport.start'))
      assert.equal(view.calls.length,1);assert.equal(view.queue.items[0].status,'unknown');assert.equal(view.queue.items[1].status,'waiting')
      await click(button(view.host,'batchImport.start'));assert.deepEqual(view.calls.map(body=>body.get('video').name),['a.mp4','b.mp4'])
    } finally {await view.close()}
  }
})


test('one stable operation token per initial body; pending server receipt pauses without replay', async () => {
  const view=await fixture({upload:async (_body,n) => { if(n===1)throw {response:{status:409,data:{detail:{import_state:'unknown'}}}};return {project_id:'p-2'} }})
  try {
    await view.pick([view.file('a.mp4'),view.file('b.mp4')]);await consent(view);await click(button(view.host,'batchImport.start'))
    assert.equal(view.calls.length,1);assert.equal(view.queue.items[0].status,'unknown');assert.equal(view.queue.items[1].status,'waiting')
    const first=view.calls[0].get('import_operation_id');assert.ok(first);assert.notEqual(first,view.calls[0].get('flow_id'))
    await click(button(view.host,'batchImport.start'));assert.deepEqual(view.calls.map(body=>body.get('video').name),['a.mp4','b.mp4'])
    assert.notEqual(first,view.calls[1].get('import_operation_id'));assert.equal(view.queue.items[0].status,'unknown')
  } finally {await view.close()}
})


test('old or malformed backend capabilities block before any upload', async () => {
  for (const value of [undefined,false,'true',null]) {
    const view=await fixture({readiness:r=>({...r,batch_import_receipts:value})})
    try {await view.pick([view.file('a.mp4'),view.file('b.mp4')]);await consent(view);await click(button(view.host,'batchImport.start'))
      assert.equal(view.calls.length,0);assert.equal(view.queue.items[0].status,'blocked');assert.equal(view.queue.items[0].issue,'batchImport.backendUpgradeRequired')
    } finally {await view.close()}
  }
})


test('secure getRandomValues supports environments without randomUUID', async () => {
  const native=require('node:crypto').webcrypto
  const view=await fixture({crypto:{getRandomValues:native.getRandomValues.bind(native)}})
  try {await view.pick([view.file('a.mp4'),view.file('b.mp4')]);await consent(view);await click(button(view.host,'batchImport.start'))
    assert.equal(view.calls.length,2);assert.ok(view.queue.items.every(item=>item.status==='submitted'))
    assert.notEqual(view.calls[0].get('import_operation_id'),view.calls[1].get('import_operation_id'))
  } finally {await view.close()}
})


test('missing all secure random APIs blocks before POST rather than becoming unknown', async () => {
  const view=await fixture({crypto:{}})
  try {await view.pick([view.file('a.mp4'),view.file('b.mp4')]);await consent(view);await click(button(view.host,'batchImport.start'))
    assert.equal(view.calls.length,0);assert.equal(view.queue.items[0].status,'blocked');assert.equal(view.queue.items[0].issue,'batchImport.secureRandomUnavailable')
  } finally {await view.close()}
})


test('desktop durable queue persists all metadata before serially saving managed sources', async () => {
  const view = await fixture({ persistent: true, duration: 4000 })
  try {
    await view.pick([view.file('a.mp4', 'AAA'), view.file('b.mp4', 'BBB')])
    await consent(view)
    await click(button(view.host, 'batchImport.start'))
    assert.equal(view.queueCalls.create.length, 1)
    assert.equal(view.queueCalls.create[0].start_immediately, true)
    assert.equal(view.queueCalls.create[0].items.map(item => item.name).join(','), 'a.mp4,b.mp4')
    assert.equal(view.queueCalls.create[0].items.every(item => item.source_window === 'full'), true)
    assert.equal(view.queueCalls.upload.map(call => call.file.name).join(','), 'a.mp4,b.mp4')
    assert.equal(view.calls.length, 0, 'the desktop queue must not use the old one-shot import route')
    assert.equal(view.durable().desired_state, 'running')
    assert.ok(view.durable().batches[0].items.every(item => item.status === 'ready' && item.has_managed_source))
    assert.equal(localStorage.length, 0)
    await click(button(view.host, 'batchImport.closeQueue'))
    await flush()
    assert.ok(view.host.textContent.includes('batchImport.persistentSummary'))
  } finally { await view.close() }
})

test('desktop native candidates use opaque selections without copying video bytes', async () => {
  const view = await fixture({
    persistent: true,
    native: true,
    nativePicked: [{
      selection_id: 'selection-中文-1',
      name: '直播 回放.FLV',
      size: 4096,
      extension: 'flv',
      subtitle_name: '直播 回放.SRT',
    }],
  })
  try {
    const choose = view.host.querySelector('.ac-dropzone-file-label')
    assert.ok(choose)
    await act(async () => choose.click())
    await flush()
    assert.equal(view.queue.items.length, 1)
    assert.equal(view.queue.items[0].nativeSelectionId, 'selection-中文-1')
    assert.equal(view.queue.items[0].nativeSubtitleName, '直播 回放.SRT')
    assert.match(view.host.textContent, /batchImport\.siblingSubtitle/)

    await consent(view)
    await click(button(view.host, 'batchImport.start'))

    assert.equal(view.queueCalls.upload.length, 0)
    assert.equal(view.queueCalls.create.length, 1)
    assert.equal(view.queueCalls.create[0].items[0].size, 4096)
    assert.equal(view.native.linked.length, 1)
    assert.equal(view.native.linked[0].selectionId, 'selection-中文-1')
    assert.equal(view.native.linked[0].queueItemId, view.queueCalls.create[0].items[0].id)
    assert.equal(view.queue.items[0].status, 'submitted')
  } finally {
    await view.close()
  }
})

test('manual linked subtitle keeps the item unclaimable until its bytes are uploaded', async () => {
  const view = await fixture({
    persistent: true,
    native: true,
    nativePicked: [{
      selection_id: 'selection-manual-subtitle',
      name: '直播 回放.FLV',
      size: 4096,
      extension: 'flv',
      subtitle_name: null,
    }],
  })
  try {
    const choose = view.host.querySelector('.ac-dropzone-file-label')
    await act(async () => choose.click())
    await flush()
    const item = view.queue.items[0]
    const manual = view.file('manual.srt', '1\n00:00:00,000 --> 00:00:01,000\nsubtitles\n', 'text/plain')
    await act(async () => {
      view.queue.change(item.id, { subtitle: manual })
      view.queue.notify()
    })
    await flush()

    await consent(view)
    await click(button(view.host, 'batchImport.start'))

    assert.equal(view.native.linked.length, 1)
    assert.equal(view.native.linked[0].options.deferReady, true)
    assert.equal(view.queueCalls.subtitle.length, 1)
    assert.equal(view.queueCalls.subtitle[0].file.name, 'manual.srt')
    assert.equal(view.queueCalls.upload.length, 0)
  } finally {
    await view.close()
  }
})

test('desktop ignores the duplicate HTML5 drop when native paths own the event', () => {
  const source = require('node:fs').readFileSync(path.join(studio, 'CreativeImport.tsx'), 'utf8')
  assert.match(source, /if \(nativeDesktopAvailable\(\) && dropped\.length\) return/)
  assert.match(source, /Tauri's native event owns real file paths/)
  assert.match(source, /const extracted = parseImportUrl\(text\)[\s\S]*arm\('paste'/)
  const batch = require('node:fs').readFileSync(path.join(studio, 'BatchVideoImport.tsx'), 'utf8')
  assert.match(batch, /item\.has_source && \(item\.status === 'uploading' \|\| !item\.has_subtitle\)/)
  assert.match(batch, /\['blocked', 'ready', 'uploading'\]\.includes\(item\.status\)/)
  assert.doesNotMatch(batch, /item\.has_managed_source && !item\.has_subtitle && \['blocked', 'ready'\]/)
})


test('non-desktop readiness never probes or retries the durable queue API', async () => {
  const view = await fixture()
  try {
    await flush(); await flush()
    assert.equal(view.queueCalls.read, 0)
  } finally { await view.close() }
})


test('a persisted queue is visible after remount and missing sources can be reselected', async () => {
  const remoteQueue = {
    desired_state: 'running', last_error: '', updated_at: '2026-12-06T00:00:00Z',
    counts: { needs_source: 1, ready: 1 },
    batches: [{ id: 'batch', name: 'Long lives', options: {}, created_at: '2026-12-06T00:00:00Z', items: [
      { id: 'remote-a', batch_id: 'batch', name: 'a.mp4', status: 'ready', issue: '', project_id: null,
        duration: 3600, source_window: 'first', has_managed_source: true, has_subtitle: true, created_at: '', updated_at: '' },
      { id: 'remote-b', batch_id: 'batch', name: 'b.mp4', status: 'needs_source', issue: '', project_id: null,
        duration: 3600, source_window: 'first', has_managed_source: false, has_subtitle: false, created_at: '', updated_at: '' },
    ] }],
  }
  const view = await fixture({ persistent: true, remoteQueue })
  try {
    assert.ok(view.host.textContent.includes('batchImport.persistentSummary'))
    await click(button(view.host, 'batchImport.viewQueue'))
    assert.equal(view.host.querySelectorAll('[data-durable-id]').length, 2)
    assert.ok(view.host.textContent.includes('batchImport.durable.needs_source'))
    const input = view.host.querySelector('.batch-persistent-item input[accept*="video"]')
    Object.defineProperty(input, 'files', { configurable: true, value: [view.file('b.mp4', 'BBB')] })
    await act(async () => input.dispatchEvent(new window.Event('change', { bubbles: true })))
    await flush()
    assert.equal(view.queueCalls.upload[0].id, 'remote-b')
    assert.equal(view.queueCalls.upload[0].file.name, 'b.mp4')
  } finally { await view.close() }
})


test('an advertised persistent queue never falls back to legacy import when its state read fails', async () => {
  const view = await fixture({ persistent: true, queueReadFailure: true })
  try {
    await view.pick([view.file('a.mp4'), view.file('b.mp4')])
    await consent(view)
    await click(button(view.host, 'batchImport.start'))
    assert.equal(view.queueCalls.create.length, 0)
    assert.equal(view.queueCalls.upload.length, 0)
    assert.equal(view.calls.length, 0)
    assert.ok(view.host.textContent.includes('batchImport.persistentQueueUnavailable'))
  } finally { await view.close() }
})


test('an unavailable coordinator is recovered without resuming the paused queue', async () => {
  const remoteQueue = { ...emptyQueue('paused'), coordinator: 'unavailable' }
  const view = await fixture({ persistent: true, remoteQueue })
  try {
    await view.pick([view.file('a.mp4'), view.file('b.mp4')])
    await consent(view)
    await click(button(view.host, 'batchImport.start'))
    assert.equal(view.queueCalls.control[0], 'recover')
    assert.equal(view.queueCalls.create[0].start_immediately, true)
    assert.equal(view.queueCalls.upload.length, 2)
  } finally { await view.close() }
})


test('blocked items are revalidated and can start after readiness is repaired', async () => {
  const view = await fixture({ persistent: true })
  try {
    await view.pick([view.file('a.mp4'), view.file('b.mp4')])
    await consent(view)
    const blocked = { ...(optionsLikeReport()), checks: { ...optionsLikeReport().checks, transcription: { ok: false, code: 'whisper_not_installed', repair: 'install_whisper' } } }
    view.setReport(blocked)
    await click(button(view.host, 'batchImport.start'))
    assert.equal(view.queueCalls.create.length, 0)
    assert.equal(view.queue.items[0].status, 'blocked')
    view.setReport({ ...optionsLikeReport(), persistent_batch_import: true })
    await flush(); await flush()
    await click(button(view.host, 'batchImport.start'))
    assert.equal(view.queueCalls.create.length, 1)
    assert.equal(view.queueCalls.upload.length, 2)
  } finally { await view.close() }
})


test('pausing during a durable upload stops later uploads and pauses backend dispatch', async () => {
  let release
  const gate = new Promise(resolve => { release = resolve })
  const view = await fixture({ persistent: true, queueUpload: async (_id, _file, n) => { if (n === 1) await gate } })
  try {
    await view.pick([view.file('a.mp4'), view.file('b.mp4')])
    await consent(view)
    await act(async () => button(view.host, 'batchImport.start').click())
    await flush()
    assert.equal(view.queueCalls.upload.length, 0)
    await click(button(view.host, 'batchImport.pause'))
    assert.ok(view.queueCalls.control.includes('pause'))
    release(); await flush(); await flush()
    assert.equal(view.queueCalls.upload.length, 1)
    assert.equal(view.queue.items[1].status, 'waiting')
    assert.ok(view.durable().batches[0].items.some(item => item.status === 'needs_source'))
  } finally { release(); await view.close() }
})


test('starting again resumes the accepted batch and uploads only waiting sources', async () => {
  let release, entered
  const uploading = new Promise(resolve => { entered = resolve })
  const gate = new Promise(resolve => { release = resolve })
  const view = await fixture({ persistent: true, queueUpload: async (_id, _file, n) => {
    if (n === 1) { entered(); await gate }
  } })
  try {
    await view.pick([view.file('a.mp4'), view.file('b.mp4')])
    await consent(view)
    await act(async () => button(view.host, 'batchImport.start').click())
    await uploading
    await click(button(view.host, 'batchImport.pause'))
    release(); await flush(); await flush()
    assert.equal(view.queue.items[1].status, 'waiting')
    assert.equal(view.host.querySelector('.studio-details').closest('fieldset').disabled, true)
    assert.equal(view.host.querySelector('[data-disabled="true"]').textContent, 'douyin')
    await act(async () => view.queue.change(view.queue.items[1].id, { window: 'first' }))

    await click(button(view.host, 'batchImport.start'))
    assert.equal(view.queueCalls.create.length, 1)
    assert.deepEqual(view.queueCalls.upload.map(call => call.file.name), ['a.mp4', 'b.mp4'])
    const remoteB = view.durable().batches[0].items[1].id
    assert.equal(JSON.stringify(view.queueCalls.patch), JSON.stringify([{ id: remoteB, body: { source_window: 'first' } }]))
    assert.deepEqual(view.queueCalls.control, ['pause', 'start'])
    assert.equal(view.durable().desired_state, 'running')
    assert.equal(view.queue.items[1].status, 'submitted')
  } finally { release(); await view.close() }
})


test('a remote window edit is not overwritten by stale local state on Start', async () => {
  let release, entered
  const uploading = new Promise(resolve => { entered = resolve })
  const gate = new Promise(resolve => { release = resolve })
  const view = await fixture({ persistent: true, queueUpload: async (_id, _file, n) => {
    if (n === 1) { entered(); await gate }
  } })
  try {
    await view.pick([view.file('a.mp4'), view.file('b.mp4')])
    await consent(view)
    await act(async () => button(view.host, 'batchImport.start').click())
    await uploading
    await click(button(view.host, 'batchImport.pause'))
    release(); await flush(); await flush()

    const remoteB = view.durable().batches[0].items[1].id
    const windowSelect = view.host.querySelector(`[data-durable-id="${remoteB}"] select`)
    windowSelect.value = 'first'
    await act(async () => windowSelect.dispatchEvent(new window.Event('change', { bubbles: true })))
    await flush()
    assert.equal(view.queue.items[1].window, 'first')

    await click(button(view.host, 'batchImport.start'))
    assert.equal(view.queueCalls.patch.length, 1)
    assert.equal(view.durable().batches[0].items[1].source_window, 'first')
    assert.equal(view.queueCalls.upload.map(call => call.file.name).join(','), 'a.mp4,b.mp4')
  } finally { release(); await view.close() }
})


test('a pending remote window edit does not overwrite a newer local selection', async () => {
  let releaseUpload, enteredUpload
  const uploading = new Promise(resolve => { enteredUpload = resolve })
  const uploadGate = new Promise(resolve => { releaseUpload = resolve })
  let releasePatch, enteredPatch
  const patching = new Promise(resolve => { enteredPatch = resolve })
  const patchGate = new Promise(resolve => { releasePatch = resolve })
  const view = await fixture({ persistent: true,
    queueUpload: async (_id, _file, n) => { if (n === 1) { enteredUpload(); await uploadGate } },
    patchQueue: async () => { enteredPatch(); await patchGate } })
  try {
    await view.pick([view.file('a.mp4'), view.file('b.mp4')])
    await consent(view)
    await act(async () => button(view.host, 'batchImport.start').click())
    await uploading
    await click(button(view.host, 'batchImport.pause'))
    releaseUpload(); await flush(); await flush()

    const remoteB = view.durable().batches[0].items[1].id
    const remoteWindow = view.host.querySelector(`[data-durable-id="${remoteB}"] select`)
    remoteWindow.value = 'review'
    await act(async () => remoteWindow.dispatchEvent(new window.Event('change', { bubbles: true })))
    await patching

    const localWindow = view.host.querySelector(`[data-batch-id="${view.queue.items[1].id}"] select`)
    localWindow.value = 'first'
    await act(async () => localWindow.dispatchEvent(new window.Event('change', { bubbles: true })))
    releasePatch(); await flush(); await flush()
    assert.equal(view.queue.items[1].window, 'first')

    await click(button(view.host, 'batchImport.start'))
    assert.equal(view.durable().batches[0].items[1].source_window, 'first')
    assert.equal(view.queueCalls.upload.map(call => call.file.name).join(','), 'a.mp4,b.mp4')
  } finally { releaseUpload(); releasePatch(); await view.close() }
})


test('window edit revisions survive a panel remount', async () => {
  let releaseUpload, enteredUpload
  const uploading = new Promise(resolve => { enteredUpload = resolve })
  const uploadGate = new Promise(resolve => { releaseUpload = resolve })
  let releasePatch, enteredPatch
  const patching = new Promise(resolve => { enteredPatch = resolve })
  const patchGate = new Promise(resolve => { releasePatch = resolve })
  const view = await fixture({ persistent: true,
    queueUpload: async (_id, _file, n) => { if (n === 1) { enteredUpload(); await uploadGate } },
    patchQueue: async () => { enteredPatch(); await patchGate } })
  try {
    await view.pick([view.file('a.mp4'), view.file('b.mp4')])
    await consent(view)
    await act(async () => button(view.host, 'batchImport.start').click())
    await uploading
    await click(button(view.host, 'batchImport.pause'))
    releaseUpload(); await flush(); await flush()

    const remoteB = view.durable().batches[0].items[1].id
    const remoteWindow = view.host.querySelector(`[data-durable-id="${remoteB}"] select`)
    remoteWindow.value = 'review'
    await act(async () => remoteWindow.dispatchEvent(new window.Event('change', { bubbles: true })))
    await patching
    await view.remount()

    const localWindow = view.host.querySelector(`[data-batch-id="${view.queue.items[1].id}"] select`)
    localWindow.value = 'first'
    await act(async () => localWindow.dispatchEvent(new window.Event('change', { bubbles: true })))
    releasePatch(); await flush(); await flush()
    assert.equal(view.queue.items[1].window, 'first')

    await consent(view)
    await click(button(view.host, 'batchImport.start'))
    assert.equal(view.durable().batches[0].items[1].source_window, 'first')
  } finally { releaseUpload(); releasePatch(); await view.close() }
})


test('an older remote PATCH cannot win after remount and out-of-order responses', async () => {
  let releaseUpload, enteredUpload
  const uploading = new Promise(resolve => { enteredUpload = resolve })
  const uploadGate = new Promise(resolve => { releaseUpload = resolve })
  const pendingPatches = []
  const view = await fixture({ persistent: true,
    queueUpload: async (_id, _file, n) => { if (n === 1) { enteredUpload(); await uploadGate } },
    patchQueue: async (id, body, n) => {
      if (n > 2) return
      const gate = deferred()
      pendingPatches.push({ id, body, gate })
      await gate.promise
    } })
  try {
    await view.pick([view.file('a.mp4'), view.file('b.mp4')])
    await consent(view)
    await act(async () => button(view.host, 'batchImport.start').click())
    await uploading
    await click(button(view.host, 'batchImport.pause'))
    releaseUpload(); await flush(); await flush()

    const remoteB = view.durable().batches[0].items[1].id
    const firstWindow = view.host.querySelector(`[data-durable-id="${remoteB}"] select`)
    firstWindow.value = 'review'
    await act(async () => firstWindow.dispatchEvent(new window.Event('change', { bubbles: true })))
    await flush()
    assert.equal(pendingPatches.length, 1)

    await view.remount()
    const secondWindow = view.host.querySelector(`[data-durable-id="${remoteB}"] select`)
    secondWindow.value = 'first'
    await act(async () => secondWindow.dispatchEvent(new window.Event('change', { bubbles: true })))
    await flush()
    assert.equal(pendingPatches.length, 2)

    pendingPatches[1].gate.resolve()
    await flush(); await flush()
    assert.equal(view.queue.items[1].window, 'first')

    pendingPatches[0].gate.resolve()
    await flush(); await flush()
    assert.equal(view.queue.items[1].window, 'first')

    await consent(view)
    await click(button(view.host, 'batchImport.start'))
    assert.equal(view.durable().batches[0].items[1].source_window, 'first')
  } finally {
    for (const patch of pendingPatches) patch.gate.resolve()
    releaseUpload(); await view.close()
  }
})


test('a failed remote PATCH cannot overwrite a newer local window selection', async () => {
  let releaseUpload, enteredUpload
  const uploading = new Promise(resolve => { enteredUpload = resolve })
  const uploadGate = new Promise(resolve => { releaseUpload = resolve })
  let patchGate, enteredPatch
  const patching = new Promise(resolve => { enteredPatch = resolve })
  const view = await fixture({ persistent: true,
    queueUpload: async (_id, _file, n) => { if (n === 1) { enteredUpload(); await uploadGate } },
    patchQueue: async () => { const gate = deferred(); patchGate = gate; enteredPatch(); await gate.promise } })
  try {
    await view.pick([view.file('a.mp4'), view.file('b.mp4')])
    await consent(view)
    await act(async () => button(view.host, 'batchImport.start').click())
    await uploading
    await click(button(view.host, 'batchImport.pause'))
    releaseUpload(); await flush(); await flush()

    const remoteB = view.durable().batches[0].items[1].id
    const remoteWindow = view.host.querySelector(`[data-durable-id="${remoteB}"] select`)
    remoteWindow.value = 'review'
    await act(async () => remoteWindow.dispatchEvent(new window.Event('change', { bubbles: true })))
    await patching

    const localWindow = view.host.querySelector(`[data-batch-id="${view.queue.items[1].id}"] select`)
    localWindow.value = 'first'
    await act(async () => localWindow.dispatchEvent(new window.Event('change', { bubbles: true })))
    patchGate.reject(new Error('STALE PATCH ERROR'))
    await flush(); await flush()

    assert.equal(view.queue.items[1].window, 'first')
    assert.equal(view.host.textContent.includes('STALE PATCH ERROR'), false)
  } finally {
    patchGate?.resolve()
    releaseUpload(); await view.close()
  }
})


test('pausing while the first durable batch is being accepted cannot re-enable auto-start', async () => {
  let release, entered
  const creating = new Promise(resolve => { entered = resolve })
  const gate = new Promise(resolve => { release = resolve })
  const view = await fixture({ persistent: true, createBatch: async () => { entered(); await gate } })
  try {
    await view.pick([view.file('a.mp4'), view.file('b.mp4')])
    await consent(view)
    await act(async () => button(view.host, 'batchImport.start').click())
    await creating
    await click(button(view.host, 'batchImport.pause'))
    release(); await flush(); await flush()
    assert.equal(view.queueCalls.create.length, 1)
    assert.equal(view.queueCalls.create[0].start_immediately, true)
    assert.deepEqual(view.queueCalls.control, ['pause', 'pause'])
    assert.equal(view.queueCalls.upload.length, 0)
    assert.equal(view.durable().desired_state, 'paused')
  } finally { release(); await view.close() }
})


test('Pause pressed during accepted-batch Start is reapplied after the request', async () => {
  let releaseUpload, enteredUpload
  const uploading = new Promise(resolve => { enteredUpload = resolve })
  const uploadGate = new Promise(resolve => { releaseUpload = resolve })
  let releaseStart, enteredStart
  const starting = new Promise(resolve => { enteredStart = resolve })
  const startGate = new Promise(resolve => { releaseStart = resolve })
  const view = await fixture({ persistent: true,
    queueUpload: async (_id, _file, n) => { if (n === 1) { enteredUpload(); await uploadGate } },
    controlQueue: async action => { if (action === 'start') { enteredStart(); await startGate } } })
  try {
    await view.pick([view.file('a.mp4'), view.file('b.mp4')])
    await consent(view)
    await act(async () => button(view.host, 'batchImport.start').click())
    await uploading
    await click(button(view.host, 'batchImport.pause'))
    releaseUpload(); await flush(); await flush()

    await act(async () => button(view.host, 'batchImport.start').click())
    await starting
    await click(button(view.host, 'batchImport.pause'))
    releaseStart(); await flush(); await flush()
    assert.deepEqual(view.queueCalls.control, ['pause', 'start', 'pause', 'pause'])
    assert.equal(view.queueCalls.upload.map(call => call.file.name).join(','), 'a.mp4')
    assert.equal(view.durable().desired_state, 'paused')
  } finally {
    releaseUpload(); releaseStart(); await view.close()
  }
})


test('legacy per-file upload stops if a readiness probe switches to the durable queue', async () => {
  const view = await fixture({ readiness: (report, probe) => probe > 2 ? { ...report, persistent_batch_import: true } : report })
  try {
    await view.pick([view.file('a.mp4'), view.file('b.mp4')])
    await consent(view)
    await click(button(view.host, 'batchImport.start'))
    assert.equal(view.probes(), 3)
    assert.equal(view.queue.running, false)
    assert.equal(view.calls.length, 0)
    assert.equal(view.queue.items[0].status, 'blocked')
    assert.equal(view.queue.items[0].issue, 'batchImport.persistentQueueUnavailable')
  } finally { await view.close() }
})


test('cancelling a waiting durable item prevents its later upload and removes its placeholder', async () => {
  let release
  const gate = new Promise(resolve => { release = resolve })
  const view = await fixture({ persistent: true, queueUpload: async (_id, _file, n) => { if (n === 1) await gate } })
  try {
    await view.pick([view.file('a.mp4'), view.file('b.mp4')])
    await consent(view)
    await act(async () => button(view.host, 'batchImport.start').click())
    await flush()
    await click(button(view.host.querySelectorAll('[data-batch-id]')[1], 'batchImport.cancelItem'))
    release(); await flush(); await flush()
    assert.equal(view.queueCalls.upload.length, 1)
    assert.equal(view.queueCalls.remove.length, 1)
  } finally { release(); await view.close() }
})


test('adding to a paused backlog never starts old work without an explicit resume', async () => {
  const remoteQueue = {
    desired_state: 'paused', last_error: '', updated_at: '', counts: { ready: 1 },
    batches: [{ id: 'old', name: 'Old batch', options: {}, created_at: '', items: [
      { id: 'old-ready', batch_id: 'old', name: 'old.mp4', status: 'ready', issue: '', project_id: null,
        duration: 60, source_window: 'full', has_managed_source: true, has_subtitle: false, created_at: '', updated_at: '' },
    ] }],
  }
  const view = await fixture({ persistent: true, remoteQueue })
  try {
    await view.pick([view.file('new.mp4', 'NEW'), view.file('new2.mp4', 'NEW2')])
    await consent(view)
    await click(button(view.host, 'batchImport.start'))
    assert.equal(view.queueCalls.create[0].start_immediately, false)
    assert.equal(view.queueCalls.upload.length, 2)
    assert.ok(view.queueCalls.control.length === 0)
    assert.ok(view.host.textContent.includes('batchImport.existingQueuePaused'))
  } finally { await view.close() }
})


function optionsLikeReport() {
  return { analysis_mode: 'auto', ready: true, batch_import_receipts: true, persistent_batch_import: true,
    checks: Object.fromEntries(['analysis', 'transcription', 'visual', 'ffmpeg'].map(key => [key, { ok: true, code: 'configured', repair: 'none' }])) }
}
