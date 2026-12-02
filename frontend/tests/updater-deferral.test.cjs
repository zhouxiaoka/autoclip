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
