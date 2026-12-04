const test = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const ts = require('typescript')
const { runInSandbox } = require('./vm-sandbox.cjs')

function loadTs(filePath) {
  const source = fs.readFileSync(filePath, 'utf8')
  const { outputText } = ts.transpileModule(source, {
    compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2020 },
  })
  const mod = { exports: {} }
  runInSandbox(outputText, { module: mod, exports: mod.exports, require })
  return mod.exports
}

test('shouldDeferUpdatePrompt defers update interruption while projects are actively running', () => {
  const schedule = loadTs(path.join(__dirname, '../src/desktop/updateSchedule.ts'))
  assert.equal(typeof schedule.shouldDeferUpdatePrompt, 'function')
  assert.equal(schedule.shouldDeferUpdatePrompt(0), false)
  assert.equal(schedule.shouldDeferUpdatePrompt(1), true)
  assert.equal(schedule.shouldDeferUpdatePrompt(3), true)

  const promptSrc = fs.readFileSync(
    path.join(__dirname, '../src/desktop/UpdatePrompt.tsx'),
    'utf8',
  )
  assert.ok(
    promptSrc.includes('shouldDeferUpdatePrompt'),
    'UpdatePrompt must defer update prompts when projects are actively running',
  )
  assert.ok(
    promptSrc.includes('disabled={activeRuns > 0}'),
    'UpdateToast must disable one-click restart while projects are actively running',
  )
})

test('UpdatePrompt restart reads fresh running count at action time instead of stale activeRunsRef', () => {
  const promptSrc = fs.readFileSync(
    path.join(__dirname, '../src/desktop/UpdatePrompt.tsx'),
    'utf8',
  )
  const restartMatch = promptSrc.match(/const restart = useCallback\(async \(\) => \{[\s\S]*?\}, \[previewKind\]\)/)
  assert.ok(restartMatch, 'restart callback must exist in UpdatePrompt.tsx')
  const restartBody = restartMatch[0]
  assert.ok(
    restartBody.includes('useProjectStore.getState().projects') &&
      restartBody.includes('getKeepAwakeController().getSources()'),
    'restart() must compute live runningCount from store + keep-awake sources at click time',
  )
  assert.ok(
    !restartBody.includes('activeRunsRef.current'),
    'restart() must not rely on potentially stale render-time activeRunsRef.current',
  )
})
