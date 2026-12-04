const { test } = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')

const read = rel => fs.readFileSync(path.join(__dirname, '..', rel), 'utf8')

test('#838: speechApi, LocalModelPrepare, and SpeechRecognitionConfig wire Whisper install/download cancel', () => {
  const api = read('src/services/api.ts')
  assert.match(api, /cancelInstall:\s*\(\)\s*=>|cancelInstall:\s*\(\):/)
  assert.match(api, /\/whisper\/cancel-install/)
  assert.match(api, /cancelDownload:/)
  assert.match(api, /\/whisper-models\/.*\/cancel-download/)

  const prepare = read('src/features/settings/LocalModelPrepare.tsx')
  assert.match(prepare, /onCancel\?:/)
  assert.match(prepare, /onClick=\{onCancel\}/)

  const cfg = read('src/components/SpeechRecognitionConfig.tsx')
  assert.match(cfg, /handleCancel/)
  assert.match(cfg, /speechApi\.cancelInstall/)
  assert.match(cfg, /speechApi\.cancelDownload/)
  assert.match(cfg, /onCancel=/)
})

test('#838: StudioResults exposes a stop button wired to studioApi.cancel while processing', () => {
  const studioApi = read('src/features/studio/api.ts')
  assert.match(studioApi, /cancel:\s*\(pid:\s*string\)/)
  assert.match(studioApi, /\/studio\/\$\{pid\}\/cancel/)

  const results = read('src/features/studio/StudioResults.tsx')
  assert.match(results, /studioApi\.cancel\(project\.id\)/)
  assert.match(results, /t\('停止制作'\)/)
})
