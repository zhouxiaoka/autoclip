const { test } = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const ts = require('typescript')
const { runInSandbox } = require('./vm-sandbox.cjs')
const { loadTs } = require('./load-ts.cjs')

const SOURCE = path.resolve(__dirname, '../src/features/studio/nativeImport.ts')

function loadNative({ tauri = true, invoke, listen } = {}) {
  const source = fs.readFileSync(SOURCE, 'utf8')
  const output = ts.transpileModule(source, {
    compilerOptions: {
      module: ts.ModuleKind.CommonJS,
      target: ts.ScriptTarget.ES2020,
      esModuleInterop: true,
    },
    fileName: SOURCE,
  }).outputText
  const calls = []
  const listeners = []
  let unlistenCalls = 0
  const window = tauri ? { __TAURI_INTERNALS__: {}, devicePixelRatio: 2 } : {}
  const invokeImpl = invoke || (async (command, args) => {
    calls.push({ command, args })
    return []
  })
  const eventListen = listen || (async (name, handler) => {
    assert.equal(name, 'native-import-drop')
    listeners.push(handler)
    return () => { unlistenCalls += 1 }
  })
  const exports = {}
  runInSandbox(output, {
    exports,
    module: { exports },
    window,
    ArrayBuffer,
    Uint8Array,
    Math,
    Promise,
    console,
    require: id => {
      if (id === '@tauri-apps/api/core') return { invoke: invokeImpl }
      if (id === '@tauri-apps/api/event') return { listen: eventListen }
      throw new Error(`Unexpected dependency: ${id}`)
    },
  })
  return {
    ...exports,
    calls,
    listeners,
    unlisten: () => unlistenCalls,
  }
}

test('native picker sends the opaque desktop command only when Tauri is present', async () => {
  const native = loadNative({
    invoke: async (command, args) => {
      native.calls.push({ command, args })
      return [{ selection_id: 'opaque-1', name: '中文 视频.FLV', size: 12, extension: 'flv' }]
    },
  })
  const picked = await native.pickNativeImportFiles()
  assert.equal(picked[0].selection_id, 'opaque-1')
  assert.equal(native.calls.length, 1)
  assert.equal(native.calls[0].command, 'pick_native_import_files')
  assert.equal(native.calls[0].args, undefined)

  const web = loadNative({ tauri: false })
  assert.equal((await web.pickNativeImportFiles()).length, 0)
  assert.equal(web.calls.length, 0)
})

test('native drop consumes Rust-issued metadata and unlisten performs cleanup', async () => {
  const native = loadNative()
  const events = []
  const stop = await native.listenNativeFileDrop(event => events.push(event))
  assert.equal(native.listeners.length, 1)
  const emit = payload => native.listeners[0]({ payload })
  emit({ type: 'enter', candidates: [], subtitles: [] })
  emit({
    type: 'drop',
    candidates: [{ selection_id: 'opaque-video', name: 'a.FLV', size: 10, extension: 'flv' }],
    subtitles: [],
  })
  emit({ type: 'leave' })
  stop()
  assert.equal(events.length, 3)
  assert.equal(events[0].type, 'enter')
  assert.equal(events[1].type, 'drop')
  assert.equal(events[1].candidates[0].selection_id, 'opaque-video')
  assert.equal('paths' in events[1], false)
  assert.equal(events[2].type, 'leave')
  assert.equal(native.unlisten(), 1)
})

test('web fallback does not install native listeners or invoke desktop commands', async () => {
  const native = loadNative({ tauri: false })
  const stop = await native.listenNativeFileDrop(() => {
    throw new Error('must not receive web events')
  })
  stop()
  assert.equal(native.listeners.length, 0)
  assert.equal(native.unlisten(), 0)
  assert.equal(native.nativeDesktopAvailable(), false)
  await native.discardNativeImportSelections(['opaque-1'])
  assert.equal(native.calls.length, 0)
})

test('native link failure exposes no private path in visible error text', async () => {
  const privatePath = 'C:\\Users\\alice\\私人目录\\video.flv'
  const native = loadNative({
    invoke: async () => {
      // The Rust command reduces a private backend body to this stable status-only error.
      const privateBody = `{"detail":{"message":"${privatePath}"}}`
      assert.ok(privateBody.includes(privatePath))
      throw new Error('source_link_failed:422')
    },
  })
  const { errorText } = loadTs(path.resolve(__dirname, '../src/features/studio/errorText.ts'))
  let visible = ''
  try {
    await native.linkNativeImportItem('queue-item', 'opaque-selection')
  } catch (error) {
    visible = errorText(error)
  }

  assert.equal(visible, 'source_link_failed:422')
  assert.doesNotMatch(visible, /[A-Za-z]:\\/)
  assert.ok(!visible.includes(privatePath))
})

test('stale dropped subtitle is discarded after a manual subtitle selection', () => {
  const native = loadNative()
  const videoA = { name: 'a.mp4' }
  const videoB = { name: 'b.mp4' }
  const inspection = { video: videoA, subtitleGeneration: 0 }

  assert.equal(native.nativeDropInspectionStillCurrent(inspection, videoA, 0), true)
  assert.equal(native.nativeDropInspectionStillCurrent(inspection, videoA, 1), false)
  assert.equal(native.nativeDropInspectionStillCurrent(inspection, videoB, 0), false)
  assert.equal(native.nativeDropInspectionStillCurrent(undefined, videoA, 0), false)
})

test('desktop HTML5 drop yields to the native path-owned event', () => {
  const source = fs.readFileSync(path.resolve(__dirname, '../src/features/studio/CreativeImport.tsx'), 'utf8')
  assert.match(source, /Tauri's native event owns real file paths/)
  assert.match(source, /if \(nativeDesktopAvailable\(\) && dropped\.length\) return/)
  assert.match(source, /const extracted = parseImportUrl\(text\)[\s\S]*if \(extracted\) arm\('paste'/)
  assert.match(source, /const subtitles = event\.subtitles \|\| \[\]/)
  assert.match(source, /fileRef\.current = file/)
  assert.match(source, /const selectedVideo = fileRef\.current/)
  assert.match(source, /const selectedGeneration = subtitleGenerationRef\.current/)
  assert.match(source, /subtitleReadTicketRef\.current !== ticket[\s\S]*fileRef\.current !== selectedVideo[\s\S]*subtitleGenerationRef\.current !== selectedGeneration/)
  assert.match(source, /event\.type === 'inspect_start'/)
  assert.match(source, /nativeDropInspections\.current\.set\(event\.inspection_id, \{[\s\S]*video: fileRef\.current,[\s\S]*subtitleGeneration: subtitleGenerationRef\.current/)
  assert.match(source, /nativeDropInspectionStillCurrent\([\s\S]*inspection,[\s\S]*fileRef\.current,[\s\S]*subtitleGenerationRef\.current/)
  assert.doesNotMatch(source, /registerNativeDropPaths|registerNativeSubtitlePath/)
  assert.doesNotMatch(source, /event\.paths/)
})
